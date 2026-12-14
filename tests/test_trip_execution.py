import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from test_room_decisions import RoomTestCase
from test_route_lookup import FORMS


class LockedRoomCase(RoomTestCase):
    def setUp(self):
        super().setUp()
        for i, member in enumerate(FORMS["members"]):
            form = {k: v for k, v in member.items() if k not in ("member_id", "display_name")}
            self.ok(self.request("PUT", "/preferences/me", i, json=form))
        self.published = self.ok(self.publish())
        self.batch = self.published["candidate_batch"]["candidate_batch_id"]
        self.target = "w2-66b4c876"
        self.other = next(c["candidate_id"] for c in self.published["candidates"]
                          if c["candidate_id"] != self.target)
        for i in range(4):
            self.ok(self.vote(i, self.batch, self.target))
        self.plan = self.ok(self.select(self.batch, self.target))["selected_plan"]

    def lock(self, plan=None):
        for i in range(4):
            self.ok(self.request("POST", "/confirmations", i, json=plan or self.plan))

    def start(self, plan=None, member=0, client=None):
        return self.request("POST", "/start", member, client, json=plan or self.plan)

    def counts(self):
        with closing(sqlite3.connect(self.db)) as db:
            return tuple(db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                         for name in ("plans", "confirmations", "trip_starts"))


class TripExecutionTests(LockedRoomCase):
    def test_permissions_confirmation_gate_and_input(self):
        self.error(self.client.post(self.path + "/start", json=self.plan), 401, "MEMBER_TOKEN_INVALID")
        self.error(self.start(member=1), 403, "FORBIDDEN")
        self.error(self.start(dict(self.plan, actor_id="m01")), 422, "INVALID_INPUT")
        for i in range(3):
            self.ok(self.request("POST", "/confirmations", i, json=self.plan))
        error = self.error(self.start(), 409, "CONFIRMATIONS_PENDING")
        self.assertEqual(error["details"]["confirmed_member_ids"], ["m01", "m02", "m03"])
        self.assertEqual(self.counts(), (1, 3, 0))
        self.assertIsNone(self.snapshot()["active_plan"])
        self.lock()
        self.error(self.start(member=3), 403, "FORBIDDEN")
        self.error(self.start(dict(self.plan, candidate_id=self.other)), 409, "STALE_PLAN_VERSION")
        self.assertEqual(self.counts(), (1, 4, 0))

    def test_reselection_needs_separate_lock(self):
        self.lock()
        current = self.ok(self.select(self.batch, self.other, version="v1"))["selected_plan"]
        self.error(self.start(), 409, "STALE_PLAN_VERSION")
        self.error(self.start(current), 409, "CONFIRMATIONS_PENDING")
        self.lock(current)
        self.assertEqual(self.ok(self.start(current))["active_plan"]["version"], "v2")
        self.error(self.start(), 409, "STALE_PLAN_VERSION")
        self.assertEqual(self.counts(), (2, 8, 1))

    def test_atomic_start_and_restart_with_independent_members(self):
        self.lock()
        with ThreadPoolExecutor(max_workers=4) as workers:
            replies = list(workers.map(lambda _: self.ok(self.start()), range(4)))
        self.assertTrue(all(reply == replies[0] for reply in replies))
        state = replies[0]
        active = state["active_plan"]
        self.assertEqual(state["phase"], "executing")
        self.assertEqual(active["started_by"], "m01")
        self.assertIsNotNone(datetime.fromisoformat(active["started_at"]).utcoffset())
        self.assertEqual(active["candidate_batch_id"], self.batch)
        self.assertEqual(active["dataset_version"], "lzu-poi-1.0.0")
        candidate = next(c for c in state["candidates"] if c["candidate_id"] == self.target)
        for key in ("candidate_id", "window", "cost_per_member", "team_cost", "nodes", "route", "source"):
            self.assertEqual(active[key], candidate[key])
        with patch("backend.storage.load_candidate_pool", side_effect=AssertionError("must not re-plan")):
            with TestClient(create_app(self.db)) as restored:
                for member in range(4):
                    self.assertEqual(self.snapshot(member, restored)["active_plan"], active)
                self.assertEqual(self.ok(self.start(client=restored)), state)
        self.assertEqual(self.counts(), (1, 4, 1))

    def test_no_mutation_after_start(self):
        self.lock()
        state = self.ok(self.start())
        self.error(self.start(member=2), 403, "FORBIDDEN")
        self.error(self.select(self.batch, self.other, version="v1"), 409, "INVALID_PHASE")
        self.error(self.select(self.batch, self.target, version="v1"), 409, "INVALID_PHASE")
        self.error(self.request("POST", "/reopen", json={"candidate_batch_id": self.batch}), 409, "INVALID_PHASE")
        self.error(self.vote(2, self.batch, self.other), 409, "INVALID_PHASE")
        self.error(self.request("PUT", "/preferences/me", json=self.form()), 409, "INVALID_PHASE")
        self.assertFalse(self.ok(self.request("POST", "/confirmations", 1, json=self.plan))["accepted_new"])
        self.assertEqual(self.snapshot(), state)
        self.assertEqual(self.counts(), (1, 4, 1))

    def test_start_racing_reselection_has_single_winner(self):
        self.lock()
        with ThreadPoolExecutor(max_workers=2) as workers:
            start = workers.submit(self.start)
            change = workers.submit(self.select, self.batch, self.other, "v1")
            first, second = start.result(timeout=10), change.result(timeout=10)
        self.assertCountEqual([first.status_code, second.status_code], [200, 409])
        snap = self.snapshot()
        if first.status_code == 200:
            self.error(second, 409, "INVALID_PHASE")
            self.assertEqual(snap["active_plan"]["version"], "v1")
            self.assertEqual(self.counts(), (1, 4, 1))
        else:
            self.error(first, 409, "STALE_PLAN_VERSION")
            self.assertEqual(snap["selected_plan"]["version"], "v2")
            self.assertIsNone(snap["active_plan"])
            self.assertEqual(self.counts(), (2, 4, 0))

    def test_pre_upgrade_room_uses_original_nodes_without_repricing(self):
        self.lock()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DROP TABLE trip_starts")
            old = self.published["candidates"]
            for candidate in old:
                candidate.pop("route", None)
                for node in candidate["nodes"]:
                    for key in ("from_id", "to_id", "place_id"):
                        node.pop(key, None)
            db.execute("UPDATE candidate_batches SET candidates = ?", (json.dumps(old),))
        with TestClient(create_app(self.db)) as upgraded:
            active = self.ok(self.start(client=upgraded))["active_plan"]
            self.assertIsNone(active["route"])
            self.assertEqual(active["nodes"], next(c["nodes"] for c in old if c["candidate_id"] == self.target))
            self.assertEqual(active["team_cost"], 1600)
