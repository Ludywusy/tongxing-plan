"""B/C 共用的模拟输入。由现有规划器复算起点，不硬编码候选顺序。"""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from pydantic import ValidationError

from algorithm.planner_service import generate_candidates
from backend.models import ActivePlan, ChangeDecision, ChangeHistory, ChangeRequest, ErrorResponse, PreviewResult
from backend.routes import freeze_route
from backend.rules_adapter import load_candidate_pool

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
DATA = json.loads((FIXTURES / "week6-change-cases.json").read_text(encoding="utf8"))
CASES = DATA["cases"]


def inputs(group):
    forms = json.loads((FIXTURES / DATA["forms"]).read_text(encoding="utf8"))
    for member, interest in zip(forms["members"], DATA["interests"][group], strict=True):
        member["interest_tags"] = [interest]
    return forms


class ChangeContractTests(unittest.TestCase):
    def test_shared_responses_match_api_and_contain_no_live_identifiers(self):
        text = (FIXTURES / "week6-change-previews.json").read_text(encoding="utf8")
        examples = json.loads(text)
        self.assertNotRegex(text, r"member_token|invite_code|token_hash|[rbp]-[0-9a-f]{32}|Bearer ")
        before = ActivePlan.model_validate(examples["before"]["active_plan"])
        yes = PreviewResult.model_validate(examples["feasible"]["body"])
        no = PreviewResult.model_validate(examples["infeasible"]["body"])
        self.assertEqual(yes.preview.base_version, before.version)
        self.assertEqual(yes.preview.candidate_id, before.candidate_id)
        self.assertEqual(yes.preview.unchanged_node_ids, [n["node_id"] for n in before.nodes[-2:]])
        self.assertIsNone(no.preview.preview_id)
        self.assertFalse(no.preview.can_apply)
        self.assertEqual(examples["inactive"]["body"]["error"], CASES["inactive"]["expected"]["error"])
        decisions = [ChangeHistory.model_validate(entry) for entry in examples["after"]["change_history"]]
        self.assertEqual([(h.status, h.result_version) for h in decisions], [("cancelled", "v1"), ("applied", "v2")])
        self.assertEqual(decisions[0].preview_id, yes.preview.preview_id)

    def test_rehearsals_use_real_published_routes(self):
        pool = load_candidate_pool()
        for group, interests in DATA["interests"].items():
            forms = inputs(group)
            self.assertEqual(len(interests), 4)
            rows, _ = generate_candidates(pool, forms["trip_date"], forms["timezone"], forms["members"])
            routes = {c["candidate_id"]: freeze_route(c, pool) for c in rows
                      if c["rule_result"]["status"] == "feasible"}
            for case in CASES.values():
                if case.get("input") != group:
                    continue
                event = ChangeRequest.model_validate(case["request"]).event
                timeline = routes[case["candidate_id"]]["timeline"]
                if event.type == "delay":
                    self.assertEqual(timeline[2]["segment_id"], event.segment_id)
                    self.assertEqual(timeline[-1]["end"][11:16], "16:21")
                elif event.type == "closure":
                    self.assertEqual(timeline[1]["place_id"], event.place_id)
                    self.assertEqual(timeline[-1]["end"][11:16], "16:05")
                else:
                    self.assertEqual(timeline[1]["place_id"], "poi-waterwheel")
                    self.assertEqual(timeline[-1]["end"][11:16], "16:12")

    def test_legacy_rain_and_cancel_replay_examples(self):
        rain = CASES["feasible"]["request"]
        standard = {"base_version": "v1", "event": rain["rain_event"]}
        self.assertEqual(ChangeRequest.model_validate(rain).model_dump(), standard)
        inactive = CASES["inactive"]
        decision = ChangeDecision.model_validate(inactive["request"])
        error = ErrorResponse(error=inactive["expected"]["error"]).error
        self.assertEqual(error.code, "PREVIEW_INACTIVE")
        self.assertEqual(error.details["preview_id"], decision.preview_id)
        self.assertEqual(error.details["current"]["version"], decision.base_version)

    def test_reject_ambiguous_and_client_computed_inputs(self):
        rain = CASES["feasible"]["request"]
        delay = CASES["delay"]["request"]
        for item in (dict(rain, event=rain["rain_event"]), dict(rain, rain_event=delay["event"]),
                     dict(delay, can_apply=True), dict(delay, actor_id="m01"), dict(delay, replacement={}),
                     dict(delay, base_version="v0")):
            with self.assertRaises(ValidationError):
                ChangeRequest.model_validate(item)
        for minutes in [0, -1, 24 * 60 + 1, True, "10", 1.5]:
            bad = deepcopy(delay)
            bad["event"]["delay_minutes"] = minutes
            with self.assertRaises(ValidationError):
                ChangeRequest.model_validate(bad)
        with self.assertRaises(ValidationError):
            ChangeDecision(preview_id="p1", base_version="v1", rule_result={"status": "feasible"})
