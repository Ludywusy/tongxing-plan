"""并发竞争、成员权限、旧版本、外部导出和复检失效专项。"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient

from algorithm.planner_service import PlanningUnavailable
from backend.main import create_app
from backend.rules_adapter import load_candidate_pool
from test_change_contract import CASES
from test_plan_changes import ChangeCase


class ChangeGuards(ChangeCase):
    def race(self, jobs):
        # 不同应用实例、连接与事务，共用同一文件。无论调度顺序，最多一台写入。
        gate = Barrier(len(jobs), timeout=10)
        clients = [self.enterContext(TestClient(create_app(self.db))) for _ in jobs]

        def send(task, client):
            gate.wait()
            return self.change(*task, client=client)

        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            results = list(pool.map(send, jobs, clients))
        self.assertEqual(sorted(r.status_code for r in results), [200] + [409] * (len(jobs) - 1))
        return next(r.json() for r in results if r.status_code == 200), {
            r.json()["error"]["code"] for r in results if r.status_code == 409
        }

    def test_concurrent_previews_then_concurrent_approvals(self):
        self.execute()
        first, errors = self.race([("preview", CASES["feasible"]["request"])] * 4)
        self.assertEqual(errors, {"CHANGE_PENDING"})
        self.assertEqual(first["preview"], self.snapshot()["pending_change"])
        self.assertEqual(self.counts(), (1, 4, 1, 1))
        ok, errors = self.race([("apply", self.decision(first["preview"]))] * 4)
        self.assertEqual(errors, {"STALE_PLAN_VERSION"})
        self.assertEqual(ok["applied_plan"]["version"], "v2")
        self.assertEqual(self.counts(), (2, 4, 1, 1))
        self.assertEqual(len(self.snapshot()["change_history"]), 1)

    def test_cancel_races_apply(self):
        active = self.execute()
        decision = self.decision(self.preview())
        result, errors = self.race([("apply", decision), ("cancel", decision)])
        after = self.snapshot()
        applied = "applied_plan" in result
        self.assertEqual(errors, {"STALE_PLAN_VERSION" if applied else "PREVIEW_INACTIVE"})
        self.assertEqual(after["active_plan"]["version"], "v2" if applied else "v1")
        self.assertEqual(after["change_history"][0]["status"], "applied" if applied else "cancelled")
        self.assertEqual(self.counts(), (2 if applied else 1, 4, 1, 1))
        self.assertIsNone(after["pending_change"])
        if not applied:
            self.assertEqual(after["active_plan"], active)

    def test_only_organizer_and_only_after_start(self):
        self.execute(start=False)
        body = CASES["feasible"]["request"]
        self.error(self.change("preview", body), 409, "INVALID_PHASE")
        self.ok(self.request("POST", "/start", json=self.plan))
        decision = self.decision(self.preview())
        original = self.snapshot()
        for action, content in [("preview", body), ("apply", decision), ("cancel", decision)]:
            self.error(self.client.post(self.path + "/changes/" + action, json=content), 401, "MEMBER_TOKEN_INVALID")
            for member in range(1, 4):
                self.error(self.change(action, content, member), 403, "FORBIDDEN")
            self.error(self.change(action, dict(content, actor_id="m01")), 422, "INVALID_INPUT")
            self.error(self.change(action, dict(content, base_version="v9")), 409, "STALE_PLAN_VERSION")
        self.error(self.change("preview", body), 409, "CHANGE_PENDING")
        self.error(self.change("apply", dict(decision, preview_id="other")), 409, "PREVIEW_INACTIVE")
        self.error(self.request("POST", "/reopen", json={"candidate_batch_id": self.batch}), 409, "INVALID_PHASE")
        self.error(self.select(self.batch, self.plan["candidate_id"], "v1"), 409, "INVALID_PHASE")
        self.assertEqual(self.ok(self.request("POST", "/start", json=self.plan)), original)
        confirm = self.ok(self.request("POST", "/confirmations", 1, json=self.plan))
        self.assertEqual(confirm["phase"], "change_pending")
        self.assertFalse(confirm["accepted_new"])
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.counts(), (1, 4, 1, 1))

    def test_preview_cannot_cross_rooms(self):
        self.execute()
        first = self.decision(self.preview())
        old_path, old_members = self.path, self.members
        self.open_room("2026-12-05", "separate")
        self.execute()
        second = self.decision(self.preview())
        self.error(self.change("apply", first), 409, "PREVIEW_INACTIVE")
        self.assertEqual(self.snapshot()["pending_change"]["preview_id"], second["preview_id"])
        self.path = old_path
        self.error(self.change("cancel", first), 403, "FORBIDDEN")
        self.members = old_members
        self.error(self.change("apply", second), 409, "PREVIEW_INACTIVE")
        self.ok(self.change("apply", first))
        self.assertEqual(self.counts(), (3, 8, 2, 2))

    def test_invalid_types_time_and_forged_replacement_never_create_preview(self):
        self.execute()
        event = CASES["delay"]["request"]["event"]
        for invalid in [
            dict(event, window={"start": event["window"]["end"], "end": event["window"]["start"]}),
            dict(event, source=dict(event["source"], retrieved_at="2026-12-05T12:00:00")),
            dict(event, source=dict(event["source"], type="real")),
            dict(event, source=dict(event["source"], note=" ")),
            dict(event, delay_minutes=False), dict(event, type="unknown"), dict(event, segment_id=""),
            dict(event, event_id="x" * 129), dict(event, can_apply=True), dict(event, rule_result={}),
        ]:
            self.error(self.change("preview", {"base_version": "v1", "event": invalid}), 422, "INVALID_INPUT")
        self.assertEqual(self.counts(), (1, 4, 1, 0))

    def test_pending_and_stale_exports_and_restart(self):
        self.execute()
        decision = self.decision(self.preview())
        before = self.snapshot()
        for kind in ("calendar", "notification"):
            draft = self.ok(self.request("POST", "/exports/preview", 2, json=dict(self.plan, kind=kind)))
            self.assertIn("水车博览园", draft["title"])
            self.assertNotIn("图书馆", draft["title"])
            self.assertNotIn("content", draft)
        self.assertEqual(self.snapshot(), before)
        old = dict(self.plan, kind=kind, preview_id=draft["preview_id"], confirmed=True)
        applied = self.ok(self.change("apply", decision))["applied_plan"]
        self.error(self.request("POST", "/exports/confirm", 2, json=old), 409, "STALE_PLAN_VERSION")
        self.error(self.request("POST", "/exports/confirm", 2, json={**old, **applied}), 409, "EXPORT_PREVIEW_MISMATCH")
        self.error(self.request("POST", "/confirmations", 3, json=applied), 409, "INVALID_PHASE")
        self.error(self.request("POST", "/start", json=self.plan), 409, "STALE_PLAN_VERSION")
        current = self.snapshot()
        with TestClient(create_app(self.db)) as restored:
            for kind in ("calendar", "notification"):
                fields = dict(applied, kind=kind)
                draft = self.ok(self.request("POST", "/exports/preview", 2, restored, json=fields))
                payload = dict(fields, preview_id=draft["preview_id"], confirmed=True)
                self.error(self.request("POST", "/exports/confirm", 1, restored, json=payload),
                           409, "EXPORT_PREVIEW_MISMATCH")
                self.error(self.request("POST", "/exports/confirm", 2, restored, json=dict(payload, confirmed=False)),
                           422, "INVALID_INPUT")
                content = self.ok(self.request("POST", "/exports/confirm", 2, restored, json=payload))["content"]
                self.assertIn("图书馆", content)
                self.assertIn("v2", content)
                self.assertNotIn("水车博览园", content)
                self.assertNotIn(self.members[2]["member_token"], content)
                if kind == "calendar":
                    self.assertIn("DTEND:20261205T081200Z", content)
            self.assertEqual(self.snapshot(client=restored), current)

    def test_new_facts_invalidate_approval_without_writing_plan(self):
        active = self.execute()
        decision = self.decision(self.preview())
        changed = replace(load_candidate_pool(), digest="new-data-digest")
        with patch("backend.storage.load_candidate_pool", return_value=changed):
            self.error(self.change("apply", decision), 409, "PREVIEW_INACTIVE")
            denied = self.preview()
            self.assertEqual(denied["reason_code"], "DATA_UNAVAILABLE")
            self.assertFalse(denied["can_apply"])
        state = self.snapshot()
        self.assertIsNone(state["pending_change"])
        self.assertEqual(state["active_plan"], active)
        self.assertEqual(state["change_history"][-1]["status"], "invalidated")
        self.assertEqual(self.counts(), (1, 4, 1, 1))
        self.assertTrue(self.preview()["can_apply"])

    def test_missing_data_does_not_prevent_cancellation(self):
        self.execute()
        decision = self.decision(self.preview())
        with patch("backend.storage.load_candidate_pool", side_effect=PlanningUnavailable()):
            self.ok(self.change("cancel", decision))
            self.assertEqual(self.preview()["reason_code"], "DATA_UNAVAILABLE")
        self.assertEqual(self.counts(), (1, 4, 1, 1))

    def test_no_reverse_edge_fallback(self):
        self.execute()
        pool = load_candidate_pool()
        travel = pool.package["travel_times"]
        travel["segments"] = [row for row in travel["segments"] if row["id"] != "t10a"]
        self.assertIn("t10b", {row["id"] for row in travel["segments"]})
        with patch("backend.storage.load_candidate_pool", return_value=pool):
            denied = self.preview()
        self.assertEqual(denied["reason_code"], "NO_ALTERNATIVE")
        self.assertFalse(denied["can_apply"])
        self.assertEqual(self.counts(), (1, 4, 1, 0))

    def test_indoor_taboo_blocks_new_stop(self):
        self.execute(first={"taboo_tags": ["indoor"]})
        denied = self.preview()
        self.assertEqual(denied["reason_code"], "TABOO_CONFLICT")
        self.assertIsNone(denied["replacement"])
        self.assertEqual(self.counts(), (1, 4, 1, 0))

    def test_missing_price_tight_opening_and_invalid_direction(self):
        self.execute()
        for problem, code in (("price", "DATA_UNAVAILABLE"), ("cutoff", "OUTSIDE_OPENING"),
                              ("time", "NO_COVERAGE")):
            pool = load_candidate_pool()
            library = next(item for item in pool.package["poi"]["pois"] if item["id"] == "poi-library-east")
            if problem == "price":
                library["admission"].update(status="unknown", amount_cents=None)
                library["demonstration"]["reserve_cents"] = None
            elif problem == "cutoff":
                library["demonstration"]["opening"]["admission_cutoff"] = "13:56"
            else:
                link = next(s for s in pool.package["travel_times"]["segments"] if s["id"] == "t10a")
                link["demonstration"]["valid_until"] = "2026-12-05T15:09:00+08:00"
            with patch("backend.storage.load_candidate_pool", return_value=pool):
                denied = self.preview()
            self.assertEqual(denied["reason_code"], code)
            self.assertFalse(denied["can_apply"])
        self.assertEqual(self.counts(), (1, 4, 1, 0))

    def test_missing_legacy_route_keeps_old_execution_readable(self):
        self.execute()
        with closing(sqlite3.connect(self.db)) as db, db:
            candidates = json.loads(db.execute("SELECT candidates FROM candidate_batches").fetchone()[0])
            for candidate in candidates:
                candidate.pop("route", None)
            db.execute("UPDATE candidate_batches SET candidates = ?", (json.dumps(candidates),))
        before = self.snapshot()
        self.assertIsNone(before["active_plan"]["route"])
        self.assertEqual(self.preview()["reason_code"], "DATA_UNAVAILABLE")
        self.assertEqual(self.snapshot(), before)

    def test_delay_can_be_absorbed_by_wait_and_does_not_move_the_bridge(self):
        self.execute()
        self.ok(self.change("apply", self.decision(self.preview())))
        active = self.snapshot()["active_plan"]
        for delay, expected_wait, delta in ((4, 3, 0), (7, 0, 0), (10, 0, 3)):
            body = deepcopy(CASES["delay"]["request"])
            body["base_version"] = "v2"
            body["event"].update(segment_id="t10a", delay_minutes=delay)
            draft = self.ok(self.change("preview", body))["preview"]
            new = draft["replacement"]
            self.assertEqual(new["delta_minutes"], delta)
            timeline = new["route"]["timeline"]
            self.assertEqual(sum(r["duration_minutes"] for r in timeline if r["kind"] == "wait"), expected_wait)
            if not delta:
                self.assertEqual(new["nodes"][-2:], active["nodes"][-2:])
            self.assertEqual(new["nodes"][:2], active["nodes"][:2])
            self.ok(self.change("cancel", self.decision(draft)))
        self.assertEqual(self.snapshot()["active_plan"], active)

    def test_only_replacement_violates_original_budget(self):
        self.execute("closure", first={"budget_cap": 1999})
        denied = self.preview("closure")
        self.assertFalse(denied["can_apply"])
        self.assertEqual(denied["reason_code"], "R-BUD-01")
        self.assertIsNone(denied["replacement"])
        self.assertEqual(self.counts(), (1, 4, 1, 0))

    def test_exact_budget_allowed_and_new_events_use_current_timeline(self):
        self.execute("closure", first={"budget_cap": 2000})
        new = self.ok(self.change("apply", self.decision(self.preview("closure"))))["applied_plan"]
        self.assertEqual(new["version"], "v2")
        body = deepcopy(CASES["closure"]["request"])
        body["base_version"] = "v2"
        duplicate = self.ok(self.change("preview", body))["preview"]
        self.assertEqual(duplicate["reason_code"], "ALREADY_APPLIED")
        rain = dict(CASES["feasible"]["request"], base_version="v2")
        # 不能将同一时段曾经闭馆的东区图书馆重新引入行程。
        self.assertEqual(self.ok(self.change("preview", rain))["preview"]["reason_code"], "PLACE_CLOSED")
        self.assertEqual(self.counts(), (2, 4, 1, 1))

    def test_multiple_approvals_have_distinct_versions_and_one_start(self):
        self.execute("delay")
        original = self.preview("delay")
        self.ok(self.change("apply", self.decision(original)))
        body = deepcopy(CASES["delay"]["request"])
        body["base_version"] = "v2"
        body["event"].update(event_id="E04-second", delay_minutes=5)
        second = self.ok(self.change("preview", body))["preview"]
        self.assertEqual(second["affected_node_ids"], [original["replacement"]["node"]["node_id"]])
        self.ok(self.change("apply", self.decision(second)))
        state = self.snapshot(3)
        self.assertEqual(state["active_plan"]["window"]["end"][11:16], "16:36")
        self.assertEqual(state["active_plan"]["version"], "v3")
        self.assertEqual(state["change_history"][1]["previous_confirmation"]["mode"], "organizer_change")
        self.assertEqual(self.counts(), (3, 4, 1, 2))
        with TestClient(create_app(self.db)) as other:
            self.assertEqual(self.snapshot(3, other), state)

    def test_recheck_tampered_preview_and_rollback_write_failure(self):
        active = self.execute()
        decision = self.decision(self.preview())
        with closing(sqlite3.connect(self.db)) as db, db:
            draft = json.loads(db.execute("SELECT preview FROM plan_changes").fetchone()[0])
            draft["replacement"]["team_cost"] = 1
            db.execute("UPDATE plan_changes SET preview = ?", (json.dumps(draft),))
        self.error(self.change("apply", decision), 409, "PREVIEW_INACTIVE")
        self.assertEqual(self.snapshot()["active_plan"], active)
        fresh = self.decision(self.preview())
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""CREATE TRIGGER reject_finish BEFORE UPDATE ON plan_changes
                          BEGIN SELECT RAISE(ABORT, 'simulated storage failure'); END""")
        failure = self.change("apply", fresh)
        self.error(failure, 503, "STORAGE_UNAVAILABLE")
        self.assertNotIn("simulated storage failure", failure.text)
        self.assertEqual(failure.headers["Retry-After"], "1")
        self.assertEqual(self.snapshot()["pending_change"]["preview_id"], fresh["preview_id"])
        self.assertEqual(self.counts(), (1, 4, 1, 2))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DROP TRIGGER reject_finish")
        self.ok(self.change("apply", fresh))
        self.assertEqual(self.counts(), (2, 4, 1, 2))
