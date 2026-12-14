import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.models import RouteRequest
from backend.routes import RouteProvider, offline_segment
from backend.rules_adapter import load_candidate_pool
from test_room_decisions import RoomTestCase

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
DEMO = json.loads((FIXTURES / "week5-route-demo.json").read_text(encoding="utf-8"))
FORMS = json.loads((FIXTURES / "week5-room-input.json").read_text(encoding="utf-8"))
LOOKUP = "/routes/lookup"
QUERY = {"from_id": DEMO["origin_id"], "to_id": "poi-lanzhou-museum", "mode": "metro",
         "departure": DEMO["valid_from"], "dataset_version": DEMO["data_version"]}
QUOTE = {
    **{k: v for k, v in QUERY.items() if k != "departure"}, "segment_id": "integration-test",
    "duration_minutes": 15, "amount_cents": 300, "basis": "per_person", "source_id": "test-provider",
    "validity": {"start": DEMO["valid_from"], "end": DEMO["return_by"]},
    "updated_at": "2026-12-05T12:30:00+08:00", "is_mock": True,
}


class RouteTests(RoomTestCase):
    def setUp(self):
        super().setUp()
        self.provider = RouteProvider()
        self.provider.mode = "offline"
        self.client = self.enterContext(TestClient(create_app(self.db, routes=self.provider)))

    def lookup(self, **changes):
        return self.ok(self.request("POST", LOOKUP, 2, json={**QUERY, **changes}))

    def test_happy_path_has_only_provider_fields_and_is_read_only(self):
        before = self.snapshot()
        self.provider.mode, self.provider.url = "online", "https://example.invalid/route"
        self.provider.key = "provider-only"
        with patch("httpx.post", return_value=httpx.Response(
                200, request=httpx.Request("POST", self.provider.url), json=QUOTE)) as post:
            response = self.lookup()
        self.assertEqual(response["mode"], "online")
        self.assertEqual(post.call_args.kwargs["json"], QUERY)
        self.assertEqual(post.call_args.kwargs["headers"], {"Authorization": "Bearer provider-only"})
        self.assertEqual(response["segment"]["source"]["updated_at"], QUOTE["updated_at"])
        self.assertTrue(response["segment"]["source"]["is_mock"])
        self.assertNotIn("provider-only", str(response))
        self.assertEqual(response["segment"]["end"], "2026-12-05T13:45:00+08:00")
        self.assertEqual(self.snapshot(), before)

    def test_simulation_is_not_a_factual_price(self):
        response = self.lookup()
        self.assertEqual(response["mode"], "offline_simulated")
        s = response["segment"]
        self.assertEqual([s["segment_id"], s["duration_minutes"], s["amount_cents"]], ["t04a", 18, 200])
        self.assertEqual(s["source"]["source_ids"], ["demo-model", "metro"])
        self.assertIsNone(s["actual_duration_minutes"])
        self.assertIsNone(s["actual_cost_cents"])
        self.assertIsNone(s["source"]["updated_at"])
        self.assertIsNotNone(s["source"]["retrieved_at"])
        self.assertEqual(self.lookup(from_id=QUERY["to_id"], to_id=QUERY["from_id"])["segment"]["segment_id"], "t04b")

    def test_no_coverage_and_boundaries(self):
        self.provider.mode = "timeout"
        self.assertEqual(self.lookup(departure="2026-12-05T08:42:00Z")["segment"]["end"], DEMO["return_by"])
        for change in ({"mode": "bus"}, {"to_id": "unknown"}, {"departure": "2026-12-05T16:42:01+08:00"},
                       {"departure": "2026-12-05T13:29:59+08:00"}):
            result = self.lookup(**change)
            self.assertEqual((result["status"], result["reason"]), ("unavailable", "no_coverage"))
            self.assertEqual(result["upstream_reason"], "timeout")
            self.assertIsNone(result["segment"])
        self.assertEqual(self.lookup(dataset_version="stale")["reason"], "dataset_mismatch")
        self.assertEqual(self.lookup(departure="2026-12-14T13:30:00+08:00")["reason"], "room_date_mismatch")

    def test_fallback_for_upstream_errors_and_untrustworthy_quotes(self):
        self.provider.mode = "online"
        expired = dict(QUOTE, validity={"start": "2026-12-04T12:00:00+08:00", "end": DEMO["valid_from"]})
        for payload, reason in [(httpx.ReadTimeout("slow"), "timeout"), (None, "no_route"),
                                (expired, "outside_coverage"), (dict(QUOTE, mode="bus"), "outside_coverage"),
                                (dict(QUOTE, from_id="wrong"), "outside_coverage"),
                                (dict(QUOTE, dataset_version="other"), "outside_coverage"),
                                (dict(QUOTE, amount_cents=None), "invalid_quote"),
                                (dict(QUOTE, duration_minutes=None), "invalid_quote")]:
            with self.subTest(reason=reason), patch.object(self.provider, "fetch", side_effect=[payload]):
                response = self.lookup()
                self.assertEqual((response["mode"], response["reason"]), ("offline_fallback", reason))
                self.assertEqual(response["segment"]["segment_id"], "t04a")

    def test_missing_offline_values_stay_unknown(self):
        for key in ("fare_cents", "minutes"):
            pool = load_candidate_pool()
            segment = next(s for s in pool.package["travel_times"]["segments"] if s["id"] == "t04a")
            segment["demonstration"][key] = None
            self.assertIsNone(offline_segment(RouteRequest(**QUERY), pool))

    def test_group_fare_rounding(self):
        s = self.lookup(from_id="poi-gansu-museum", to_id="poi-jiandu", mode="taxi")["segment"]
        self.assertEqual(s["cost_per_member"], DEMO["shared_cost_regression"]["allocated_cents"])
        self.assertEqual(sum(s["cost_per_member"].values()), s["amount_cents"])

    def test_member_only_and_no_public_controls(self):
        with patch.object(self.provider, "fetch") as fetch:
            self.provider.mode = "online"
            self.error(self.client.post(self.path + LOOKUP, json=QUERY), 401, "MEMBER_TOKEN_INVALID")
            old_path = self.path
            self.open_room("2026-12-05", "unrelated")
            self.path = old_path
            self.error(self.request("POST", LOOKUP, json=QUERY), 403, "FORBIDDEN")
            for changes in ({"mode": "not-a-mode"}, {"departure": "2026-12-05T13:30"},
                            {"url": "override"}, {"force_timeout": True}):
                self.error(self.request("POST", LOOKUP, json=dict(QUERY, **changes)), 422, "INVALID_INPUT")
            fetch.assert_not_called()

    def test_published_route_matches_fixture_and_survives_source_loss(self):
        for i, member in enumerate(FORMS["members"]):
            form = {k: v for k, v in member.items() if k not in ("member_id", "display_name")}
            self.ok(self.request("PUT", "/preferences/me", i, json=form))
        snapshot = self.ok(self.publish())
        route = next(c["route"] for c in snapshot["candidates"] if c["candidate_id"] == "w2-66b4c876")
        self.assertEqual(route["node_order"], DEMO["map"]["node_order"])
        self.assertEqual(route["duration_minutes"], 171)
        self.assertEqual(route["team_cost"], 1600)
        self.assertEqual(route["timeline"][-1]["end"], DEMO["expected"]["returned_at"])
        for step, expected in zip(route["timeline"], DEMO["timeline"], strict=True):
            self.assertEqual(step.get("segment_id") or step["place_id"], expected["id"])
            self.assertEqual(step["duration_minutes"], expected["minutes"])
            self.assertEqual(step["amount_cents"], expected["amount_cents"])
            self.assertEqual(step["source"]["source_ids"], expected["source_ids"])
        before = deepcopy(snapshot["candidates"])
        with patch("backend.storage.load_candidate_pool", side_effect=AssertionError("must not refresh")):
            with TestClient(create_app(self.db)) as restored:
                self.assertEqual(self.snapshot(1, restored)["candidates"], before)
