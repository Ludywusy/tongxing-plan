"""真实四身份创建、锁定、执行，再走行程变更 API。使用隔离的临时 SQLite。"""

import sqlite3
from contextlib import closing
from copy import deepcopy
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from test_change_contract import CASES, inputs
from test_room_decisions import RoomTestCase


class ChangeCase(RoomTestCase):
    def execute(self, name="feasible", first=None, start=True):
        case = CASES[name]
        for i, record in enumerate(inputs(case["input"])["members"]):
            form = {k: v for k, v in record.items() if k not in ("member_id", "display_name")}
            if i == 0 and first:
                form.update(first)
            self.ok(self.request("PUT", "/preferences/me", i, json=form))
        batch = self.ok(self.publish())["candidate_batch"]["candidate_batch_id"]
        target = case["candidate_id"]
        for i in range(4):
            self.ok(self.vote(i, batch, target))
        self.plan = self.ok(self.select(batch, target))["selected_plan"]
        self.batch = batch
        for i in range(4):
            self.ok(self.request("POST", "/confirmations", i, json=self.plan))
        if start:
            return self.ok(self.request("POST", "/start", json=self.plan))["active_plan"]

    def change(self, action, body, member=0, client=None):
        return self.request("POST", "/changes/" + action, member, client, json=body)

    def preview(self, name="feasible", **overrides):
        body = deepcopy(CASES[name]["request"])
        body.get("event", body.get("rain_event")).update(overrides)
        return self.ok(self.change("preview", body))["preview"]

    @staticmethod
    def decision(preview):
        return {key: preview[key] for key in ("preview_id", "base_version")}

    def counts(self):
        with closing(sqlite3.connect(self.db)) as db:
            return tuple(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                         for table in ("plans", "confirmations", "trip_starts", "plan_changes"))


class LocalChangeTests(ChangeCase):
    def test_rain_cancel_apply_and_replay(self):
        active = self.execute()
        original = self.snapshot()
        preview = self.preview()
        expected = CASES["feasible"]["expected"]
        for key in ("affected_node_ids", "dependent_node_ids", "unchanged_node_ids", "can_apply"):
            self.assertEqual(preview[key], expected[key])
        self.assertEqual(preview["event"], preview["rain_event"])
        self.assertEqual(preview["rule_result"]["status"], "feasible")
        self.assertEqual(preview["changed_node_ids"], [n["node_id"] for n in active["nodes"][:3]])
        proposed = preview["replacement"]
        self.assertEqual(proposed["nodes"][-2:], active["nodes"][-2:])
        rows = proposed["route"]["timeline"]
        self.assertEqual(rows[-2:], active["route"]["timeline"][-2:])
        self.assertEqual([r["segment_id"] for r in rows if r["kind"] == "transit"], expected["segment_ids"])
        self.assertEqual(rows[3]["kind"], "wait")
        self.assertEqual(rows[3]["duration_minutes"], expected["wait_minutes"])
        self.assertEqual(rows[3]["place_id"], "poi-zhongshan")
        self.assertEqual(rows[3]["start"][11:16], "15:10")
        self.assertEqual(rows[3]["end"][11:16], "15:17")
        self.assertEqual(proposed["added_node_ids"], [rows[3]["node_id"]])
        self.assertEqual(proposed["window"]["end"], expected["return_at"])
        self.assertEqual(proposed["route"]["duration_minutes"], 162)
        self.assertEqual(proposed["team_cost"], expected["team_cost"])
        self.assertEqual(set(proposed["cost_per_member"].values()), {1000})
        self.assertEqual(set(proposed["delta_per_member"].values()), {-1000})
        self.assertEqual((proposed["delta_team_cost"], proposed["delta_minutes"]), (-4000, 0))
        self.assertEqual([r["amount_cents"] for r in rows], [0, 0, 200, 0, 500, 300])
        self.assertEqual(self.counts(), (1, 4, 1, 1))
        for i in range(4):
            state = self.snapshot(i)
            self.assertEqual(state["phase"], "change_pending")
            self.assertEqual(state["active_plan"], active)
            self.assertEqual(state["pending_change"], preview)
            self.assertEqual(state["confirmation_progress"], original["confirmation_progress"])
        first = self.decision(preview)
        self.assertEqual(self.ok(self.change("cancel", first))["retained_plan"], self.plan)
        self.assertEqual(self.snapshot()["active_plan"], active)
        error = self.error(self.change("apply", first), 409, "PREVIEW_INACTIVE")
        expected_error = deepcopy(CASES["inactive"]["expected"]["error"])
        expected_error["details"]["preview_id"] = first["preview_id"]
        self.assertEqual(error, expected_error)
        second = self.decision(self.preview())
        self.assertNotEqual(first, second)
        self.error(self.change("cancel", first), 409, "PREVIEW_INACTIVE")
        result = self.ok(self.change("apply", second))
        new = dict(self.plan, version="v2")
        self.assertEqual(result["applied_plan"], new)
        self.assertEqual(result["replaced_node_ids"], preview["changed_node_ids"])
        self.assertEqual(result["replacement_node_ids"], [r["node_id"] for r in rows[:4]])
        self.assertEqual(self.counts(), (2, 4, 1, 2))
        for i in range(4):
            state = self.snapshot(i)
            self.assertEqual(state["phase"], "executing")
            self.assertIsNone(state["pending_change"])
            self.assertEqual(state["candidates"], original["candidates"])
            self.assertEqual(state["selected_plan"], new)
            self.assertEqual(state["locked_plan"], new)
            self.assertEqual(state["confirmation_progress"], {
                "mode": "organizer_change", "confirmed_member_ids": [], "required_count": 0,
            })
            self.assertEqual(state["active_plan"]["started_at"], active["started_at"])
            self.assertEqual(state["active_plan"]["candidate_id"], self.plan["candidate_id"])
            for k in ("display_name", "nodes", "route", "team_cost", "cost_per_member", "window"):
                self.assertEqual(state["active_plan"][k], proposed[k])
            history = state["change_history"]
            self.assertEqual([h["status"] for h in history], ["cancelled", "applied"])
            self.assertEqual(history[1]["previous_confirmation"], original["confirmation_progress"])
            self.assertEqual(history[1]["decided_by"], "m01")
            self.assertEqual((history[1]["base_version"], history[1]["result_version"]), ("v1", "v2"))
        self.error(self.change("apply", second), 409, "STALE_PLAN_VERSION")
        self.error(self.change("cancel", second), 409, "STALE_PLAN_VERSION")
        self.assertEqual(self.counts(), (2, 4, 1, 2))

    def test_delay_and_return_boundary(self):
        active = self.execute("delay")
        for minutes, end in [(10, "16:31"), (39, "17:00")]:
            draft = self.preview("delay", delay_minutes=minutes)
            self.assertTrue(draft["can_apply"])
            plan = draft["replacement"]
            self.assertEqual(plan["window"]["end"][11:16], end)
            self.assertEqual(plan["team_cost"], 1600)
            self.assertEqual(plan["nodes"][:2], active["nodes"][:2])
            self.assertEqual(plan["route"]["timeline"][2]["delay_minutes"], minutes)
            self.assertEqual(plan["route"]["duration_minutes"], 171 + minutes)
            self.assertEqual(plan["delta_minutes"], minutes)
            self.ok(self.change("cancel", self.decision(draft)))
        before = self.snapshot()
        no = self.preview("infeasible")
        self.assertEqual(no["reason_code"], "RETURN_AFTER_WINDOW")
        self.assertIn("17:01", no["reason"])
        self.assertEqual(no["rule_result"]["status"], "infeasible")
        self.assertIsNone(no["preview_id"])
        self.assertIsNone(no["replacement"])
        self.assertFalse(no["can_apply"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.counts(), (1, 4, 1, 2))

    def test_closure_selects_a_different_place_and_rechecks_cost(self):
        active = self.execute("closure")
        self.assertFalse(self.preview("closure", place_id="poi-unknown")["can_apply"])
        proposal = self.preview("closure")
        self.assertEqual(proposal["affected_node_ids"], [active["nodes"][1]["node_id"]])
        self.assertEqual(proposal["replacement"]["node"]["place_id"], "poi-waterwheel")
        self.ok(self.change("apply", self.decision(proposal)))
        new = self.snapshot(2)["active_plan"]
        self.assertNotIn("poi-library-east", new["route"]["node_order"])
        self.assertEqual(new["team_cost"], 8000)
        self.assertEqual(new["window"]["end"][11:16], "16:12")

    def test_no_overlap_and_no_rewriting_started_segments(self):
        active = self.execute()
        boundary = self.preview("boundary")
        self.assertEqual(boundary["reason_code"], "NO_IMPACT")
        self.assertEqual(boundary["affected_node_ids"], [])
        late = self.preview(source={"type": "simulated", "note": "已经出发",
                                    "retrieved_at": "2026-12-05T13:31:00+08:00"})
        self.assertEqual(late["reason_code"], "ALREADY_STARTED")
        for draft in (boundary, late):
            self.assertFalse(draft["can_apply"])
            self.assertIsNone(draft["preview_id"])
            self.assertIsNone(draft["replacement"])
            self.assertEqual(draft["unchanged_node_ids"], [n["node_id"] for n in active["nodes"]])
        self.assertEqual(self.snapshot()["active_plan"], active)
        self.assertEqual(self.counts(), (1, 4, 1, 0))

    def test_reload_pending_cancelled_and_applied_without_repricing(self):
        self.execute()
        for step in ("pending", "cancelled", "applied"):
            if step == "pending":
                decision = self.decision(self.preview())
            elif step == "cancelled":
                self.ok(self.change("cancel", decision))
            else:
                self.ok(self.change("apply", self.decision(self.preview())))
            before = [self.snapshot(i) for i in range(4)]
            with patch("backend.storage.load_candidate_pool", side_effect=AssertionError("no repricing")):
                with TestClient(create_app(self.db)) as other:
                    for i, expected in enumerate(before):
                        self.assertEqual(self.snapshot(i, other), expected)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(db.execute("SELECT DISTINCT plan_number FROM confirmations").fetchall(), [(1,)])
            self.assertEqual(db.execute("SELECT plan_number FROM trip_starts").fetchall(), [(1,)])
