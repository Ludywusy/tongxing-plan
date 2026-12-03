import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.rules_adapter import generate_candidates
from test_rooms_api import BASE, ROOM, member_headers


class RoomDecisionTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.db = Path(directory) / "rooms.sqlite3"
        self.client = self.enterContext(TestClient(create_app(self.db)))
        self.open_room("2026-12-05", "demo")

    def open_room(self, trip_date, key):
        self.trip_date = trip_date
        organizer = self.client.post(
            BASE, json={**ROOM, "trip_date": trip_date}, headers={"Idempotency-Key": f"{key}-create"}
        )
        self.members = [self.ok(organizer, 201)]
        for index in range(2, 5):
            self.members.append(self.ok(self.client.post(
                BASE + "/join",
                json={"invite_code": self.members[0]["invite_code"], "display_name": f"member-{index}"},
                headers={"Idempotency-Key": f"{key}-join-{index}"},
            ), 201))
        self.path = f"{BASE}/{self.members[0]['room_id']}"

    def ok(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def error(self, response, status, code):
        error = self.ok(response, status)["error"]
        self.assertEqual(error["code"], code)
        return error

    def form(self, cap=8000, **extra):
        return {
            "available_windows": [{"start": f"{self.trip_date}T13:30:00+08:00",
                                   "end": f"{self.trip_date}T17:00:00+08:00"}],
            "budget_cap": cap,
            "budget_basis": {"includes_transport": True, "scope": "per_person"},
            "allowed_transport": ["metro", "walk", "bus", "taxi", "bicycle"],
            "taboo_tags": [],
            **extra,
        }

    def request(self, method, route, member=0, client=None, **kwargs):
        return (client or self.client).request(
            method, self.path + route, headers=member_headers(self.members[member]), **kwargs
        )

    def snapshot(self, member=0, client=None):
        return self.ok(self.request("GET", "", member, client))

    def submit_all(self, first=None):
        for member in range(4):
            self.ok(self.request(
                "PUT", "/preferences/me", member, json=first if member == 0 and first is not None else self.form()
            ))

    def publish(self, *, member=0, inputs=None):
        if inputs is None:
            state = self.snapshot(member)
            inputs = {key: state[key] for key in ("collection_round", "preference_revision")}
        return self.request("POST", "/candidates/publish", member, json=inputs)

    def vote(self, member, batch_id, candidate_id):
        return self.request("PUT", "/votes/me", member, json={
            "candidate_batch_id": batch_id, "candidate_id": candidate_id,
        })

    def select(self, batch_id, candidate_id, version=None, member=0):
        return self.request("POST", "/selection", member, json={
            "candidate_batch_id": batch_id, "candidate_id": candidate_id, "expected_plan_version": version,
        })

    def test_vote_selection_confirmation_history_and_restart(self):
        self.submit_all(first=self.form(interest_tags=["museum", "private-note"]))
        state = self.ok(self.publish())
        batch_id = state["candidate_batch"]["candidate_batch_id"]
        self.assertEqual(state["candidate_batch"]["dataset_version"], "lzu-poi-1.0.0")
        self.assertEqual(state["candidate_batch"]["feasible_count"], 3)
        self.assertTrue(all(candidate["source"]["is_mock"] for candidate in state["candidates"]))
        self.assertNotIn("private-note", str(state["candidates"]))
        self.assertEqual(self.ok(self.publish())["candidate_batch"], state["candidate_batch"])
        self.error(self.select(batch_id, "r01"), 409, "VOTES_PENDING")
        self.error(self.select(batch_id, "r01", member=1), 403, "FORBIDDEN")

        for member, choice in enumerate(("r01", "r01", "r02", "r02")):
            vote = self.ok(self.vote(member, batch_id, choice))["voting"]
            self.assertEqual(vote["voted_count"], member + 1)
            self.assertEqual(vote["my_candidate_id"], choice)
        self.assertEqual(vote["recommended_candidate_id"], "r02")
        self.assertEqual(self.ok(self.vote(2, batch_id, "r02"))["voting"]["counts"]["r02"], 2)
        self.assertEqual(self.ok(self.vote(2, batch_id, "r01"))["voting"]["counts"]["r01"], 3)
        self.assertEqual(self.snapshot(0)["voting"]["my_candidate_id"], "r01")
        self.assertEqual(self.snapshot(3)["voting"]["my_candidate_id"], "r02")

        plan = self.ok(self.select(batch_id, "r02"))
        self.assertEqual(plan["selected_plan"], {"candidate_id": "r02", "version": "v1"})
        self.assertEqual(plan["confirmation_progress"]["confirmed_member_ids"], [])
        self.assertEqual(self.ok(self.select(batch_id, "r02")), plan)
        self.assertEqual(self.ok(self.vote(3, batch_id, "r02"))["voting"]["status"], "frozen")
        self.error(self.vote(3, batch_id, "r01"), 409, "INVALID_PHASE")
        for member in range(4):
            confirmation = self.ok(self.request("POST", "/confirmations", member, json=plan["selected_plan"]))
            self.assertEqual(len(confirmation["confirmation_progress"]["confirmed_member_ids"]), member + 1)
            self.assertEqual(confirmation["locked_plan"], plan["selected_plan"] if member == 3 else None)
        self.assertFalse(self.ok(self.request("POST", "/confirmations", 3, json=plan["selected_plan"]))["accepted_new"])

        with TestClient(create_app(self.db)) as restarted:
            for member in range(4):
                after = self.snapshot(member, restarted)
                self.assertEqual(after["locked_plan"], plan["selected_plan"])
                self.assertEqual(after["voting"]["voted_count"], 4)
        changed = self.ok(self.select(batch_id, "r01", version="v1"))
        self.assertEqual(changed["selected_plan"]["version"], "v2")
        self.assertIsNone(changed["locked_plan"])
        self.assertEqual(changed["confirmation_progress"]["confirmed_member_ids"], [])
        self.error(self.request("POST", "/confirmations", json=plan["selected_plan"]), 409, "STALE_PLAN_VERSION")
        self.error(self.select(batch_id, "r02", version="v1"), 409, "STALE_PLAN_VERSION")

        reopen = self.ok(self.request("POST", "/reopen", json={"candidate_batch_id": batch_id}))
        self.assertEqual((reopen["collection_round"], reopen["preference_revision"]), (2, 4))
        self.assertIsNone(reopen["candidate_batch"])
        self.assertEqual(reopen, self.ok(self.request("POST", "/reopen", json={"candidate_batch_id": batch_id})))
        self.error(self.publish(inputs={"collection_round": 1, "preference_revision": 4}), 409, "STALE_PLANNING_INPUT")
        self.error(self.vote(0, batch_id, "r02"), 409, "STALE_CANDIDATE_BATCH")
        fresh_id = self.ok(self.publish())["candidate_batch"]["candidate_batch_id"]
        self.assertNotEqual(fresh_id, batch_id)
        self.error(self.request("POST", "/reopen", json={"candidate_batch_id": batch_id}), 409, "STALE_CANDIDATE_BATCH")
        for member in range(4):
            self.ok(self.vote(member, fresh_id, "r01"))
        self.assertEqual(self.ok(self.select(fresh_id, "r01"))["selected_plan"]["version"], "v3")
        with closing(sqlite3.connect(self.db)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM confirmations WHERE plan_number = 1").fetchone()[0], 4)

    def test_planning_uses_live_forms_and_rejects_uncleared_constraints(self):
        self.error(self.publish(), 409, "MEMBERS_PENDING")
        self.error(self.publish(member=1), 403, "FORBIDDEN")
        self.submit_all(first=self.form(450))
        retry = self.ok(self.request("PUT", "/preferences/me", json=self.form(450, interest_tags=[])))
        self.assertEqual(retry["preference_revision"], 4)
        self.error(self.request("PUT", "/preferences/me", json=self.form(-1)), 422, "INVALID_INPUT")
        state = self.ok(self.publish())
        self.assertEqual(state["candidate_batch"]["feasible_count"], 1)
        self.assertEqual(state["preference_revision"], 4)
        batch_id = state["candidate_batch"]["candidate_batch_id"]
        self.assertEqual(state["voting"]["counts"], {"r02": 0})
        error = self.error(self.vote(0, batch_id, "r03"), 409, "CANDIDATE_NOT_FEASIBLE")
        reason = error["details"]["rule_result"]["reasons"][0]
        self.assertEqual((reason["member_ids"], reason["actual"], reason["threshold"]), (["m01"], 1501, 450))
        self.error(self.vote(0, batch_id, "r99"), 404, "CANDIDATE_NOT_FOUND")

    def test_generation_completing_after_preferences_change_cannot_publish(self):
        self.submit_all()
        started, release = Event(), Event()

        def delayed(*args):
            started.set()
            if not release.wait(5):
                raise RuntimeError("test did not release candidate generation")
            return generate_candidates(*args)

        inputs = {"collection_round": 1, "preference_revision": 4}
        with patch("backend.storage.generate_candidates", side_effect=delayed):
            with ThreadPoolExecutor(max_workers=1) as worker:
                result = worker.submit(self.publish, inputs=inputs)
                try:
                    self.assertTrue(started.wait(5))
                    self.ok(self.request("PUT", "/preferences/me", 1, json=self.form(500)))
                finally:
                    release.set()
                failure = self.error(result.result(timeout=8), 409, "STALE_PLANNING_INPUT")
        self.assertEqual(failure["details"]["current"], {"collection_round": 1, "preference_revision": 5})
        self.assertIsNone(self.snapshot()["candidate_batch"])

    def test_week_two_database_migrates_without_changing_existing_credentials(self):
        self.ok(self.request("PUT", "/preferences/me", json=self.form()))
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute("ALTER TABLE rooms DROP COLUMN collection_round")
            connection.execute("ALTER TABLE rooms DROP COLUMN preference_revision")
        with TestClient(create_app(self.db)) as upgraded:
            state = self.snapshot(client=upgraded)
            self.assertEqual((state["collection_round"], state["preference_revision"]), (1, 0))
            self.assertEqual(state["submission_progress"]["submitted_count"], 1)
            same = self.ok(self.request("PUT", "/preferences/me", client=upgraded, json=self.form()))
            self.assertEqual(same["preference_revision"], 0)
            edited = self.ok(self.request("PUT", "/preferences/me", client=upgraded, json=self.form(7900)))
            self.assertEqual(edited["preference_revision"], 1)

    def test_empty_batch_reports_the_demo_date_and_can_reopen(self):
        self.open_room("2026-12-06", "other")
        self.submit_all()
        state = self.ok(self.publish())
        self.assertEqual(state["candidates"], [])
        self.assertEqual(state["voting"]["status"], "unavailable")
        self.assertEqual(state["voting"]["counts"], {})
        self.assertIn("2026-12-05", state["candidate_batch"]["summary_message"])
        response = self.request("POST", "/reopen", json={"candidate_batch_id": state["candidate_batch"]["candidate_batch_id"]})
        self.assertEqual(self.ok(response)["phase"], "collecting")

    def test_concurrent_last_confirmations_lock_the_same_version(self):
        self.submit_all()
        batch_id = self.ok(self.publish())["candidate_batch"]["candidate_batch_id"]
        for member in range(4):
            self.ok(self.vote(member, batch_id, "r02"))
        plan = self.ok(self.select(batch_id, "r02"))["selected_plan"]
        for member in (0, 1):
            self.ok(self.request("POST", "/confirmations", member, json=plan))
        with ThreadPoolExecutor(max_workers=2) as worker:
            requests = [worker.submit(self.request, "POST", "/confirmations", member, json=plan) for member in (2, 3)]
            replies = [self.ok(request.result(timeout=8)) for request in requests]
        self.assertEqual(sum(reply["locked_plan"] == plan for reply in replies), 1)
        self.assertTrue(all(reply["accepted_new"] for reply in replies))
        self.assertEqual(self.snapshot(1)["locked_plan"], plan)
