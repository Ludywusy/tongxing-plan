import asyncio
import json
import re
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from backend.extraction import DRAFT_SCHEMA, RESPONSE, RESPONSE_SCHEMA
from backend.extraction_provider import ExtractionProvider, SAMPLES
from backend.main import create_app
from backend.models import PreferencesRequest
from core.transport_codes import LABELS_ZH
from test_rooms_api import BASE, ROOM, member_headers

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = json.loads((ROOT / "fixtures/week4-benchmark-input.json").read_text(encoding="utf-8"))
CASES = json.loads(SAMPLES.read_text(encoding="utf-8"))["cases"]
FORM = "/preferences/me"
EXTRACT = FORM + "/extract"


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        self.db = Path(self.enterContext(TemporaryDirectory())) / "test.sqlite3"
        self.provider = ExtractionProvider()
        self.provider.mode = "mock"
        self.provider.model = None
        self.app = create_app(self.db, extractor=self.provider)
        self.client = self.enterContext(TestClient(self.app))
        self.room = self.create("first")
        self.path = BASE + "/" + self.room["room_id"]
        self.headers = member_headers(self.room)

    def create(self, key):
        response = self.client.post(BASE, json={**ROOM, "trip_date": BENCHMARK["trip_date"]},
                                    headers={"Idempotency-Key": key})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def snapshot(self):
        return self.app.state.room_store.get_snapshot(self.room["room_id"], self.room["member_token"])

    def extract(self, text, headers=None, status=200):
        response = self.client.post(self.path + EXTRACT, json={"text": text},
                                    headers=self.headers if headers is None else headers)
        self.assertEqual(response.status_code, status, response.text)
        if status == 200:
            RESPONSE.validate(response.json())
        return response.json()

    def test_all_mock_samples_are_read_only(self):
        Draft202012Validator.check_schema(DRAFT_SCHEMA)
        Draft202012Validator.check_schema(RESPONSE_SCHEMA)
        before = self.snapshot()
        ids = set()
        for case in CASES:
            with self.subTest(case=case["case_id"]):
                result = self.extract("  " + case["source_text"] + "  ")
                ids.add(result["request_id"])
                self.assertEqual(result["context"], {
                    "room_id": self.room["room_id"], "member_id": "m01", "collection_round": 1,
                    "trip_date": "2026-12-05", "timezone": "Asia/Shanghai",
                })
                self.assertEqual(result["extraction"]["mode"], "mock")
                self.assertIsNone(result["extraction"]["model_version"])
                self.assertEqual(result["status"] == "ready", case["case_id"] in ("C01", "C07"))
                self.assertEqual(result["draft"], {key: field["value"] for key, field in result["fields"].items()
                                                   if field["state"] == "resolved"})
                expected = {(issue["field"], issue["code"]) for issue in case["draft"]["issues"]}
                self.assertLessEqual(expected, {(i["field"], i["code"]) for i in result["issues"]})
                self.assertTrue(all(not i["evidence"] or i["evidence"] in case["source_text"]
                                    for i in result["issues"]))
                if result["status"] == "ready":
                    PreferencesRequest.model_validate(result["draft"])
                    self.assertEqual(result["draft"]["budget_cap"], 8000)
                    self.assertEqual(result["draft"]["taboo_tags"], [])
        self.assertEqual(len(ids), len(CASES))
        self.assertEqual(self.snapshot(), before)

    def test_identity_length_and_unknown_body_fields_checked_before_provider(self):
        other = self.create("other")
        with patch.object(self.provider, "extract") as invoke:
            for headers, status, code in [({}, 401, "MEMBER_TOKEN_INVALID"),
                                          (member_headers(other), 403, "FORBIDDEN")]:
                self.assertEqual(self.extract("文字", headers, status)["error"]["code"], code)
            for payload in ({}, {"text": "  "}, {"text": "字" * 2001}, {"text": False},
                            {"text": "本人", "member_id": "m01"}, {"text": "重试", "collection_round": 1}):
                response = self.client.post(self.path + EXTRACT, json=payload, headers=self.headers)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["error"]["code"], "INVALID_INPUT")
            invoke.assert_not_awaited()

    def test_documented_examples_and_response_schema(self):
        contract = (ROOT / "docs/api-contract.md").read_text(encoding="utf-8")
        section = contract.split("### 2.11 ", 1)[1].split("**边界示例", 1)[0]
        examples = [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", section, re.S)]
        self.assertEqual(len(examples), 4)
        for request, expected in zip(examples[::2], examples[1::2]):
            RESPONSE.validate(expected)
            result = self.extract(request["text"])
            for key in ("extraction", "fields", "draft", "issues", "status", "schema_version"):
                self.assertEqual(result[key], expected[key])
        ready = examples[1]
        ready["fields"]["budget_cap"]["value"] = "80"
        self.assertFalse(RESPONSE.is_valid(ready))
        partial = examples[-1]
        partial["issues"][0]["field"] = "/fields/available_windows/value/-1/end"
        self.assertFalse(RESPONSE.is_valid(partial))
        partial["issues"][0]["field"] = "/fields/budget_cap"
        partial["issues"][0]["code"] = "UNSUPPORTED_CODE"
        self.assertFalse(RESPONSE.is_valid(partial))

    def test_unconfigured_and_unscripted_extraction_never_fabricates_a_result(self):
        before = self.snapshot()
        self.assertEqual(self.extract("字" * 2000, status=503)["error"]["details"]["reason"],
                         "provider_unavailable")
        self.provider.mode = "model"
        self.provider.url = ""
        with patch("httpx.AsyncClient.post") as invoke:
            result = self.extract(CASES[0]["source_text"], status=503)
            self.assertEqual(result["error"]["details"]["reason"], "provider_unavailable")
            invoke.assert_not_awaited()
        self.assertEqual(self.snapshot(), before)

    def test_room_date_checked_in_shanghai_and_unknown_values_blocked(self):
        raw = deepcopy(CASES[-1]["draft"])
        fields = raw["fields"]
        fields["available_windows"]["value"] = [
            {"start": "2026-12-04T20:30:00Z", "end": "2026-12-05T17:00:00Z"},
        ]
        fields["taboo_tags"]["value"] = ["unmapped-place"]
        fields["budget_basis"]["value"]["includes_transport"] = False
        fields["allowed_transport"]["value"] = ["helicopter"]
        original = deepcopy(raw)
        with patch.object(self.provider, "extract", return_value=raw):
            result = self.extract("凌晨四点半到次日凌晨一点，预算不含往返交通")
        self.assertEqual(raw, original)
        self.assertEqual({(i["field"], i["code"]) for i in result["issues"]}, {
            ("/fields/available_windows/value/0/end", "DATE_CONFLICT"),
            ("/fields/budget_cap", "BUDGET_SCOPE_UNCLEAR"),
            ("/fields/allowed_transport", "TRANSPORT_UNKNOWN"),
            ("/fields/taboo_tags", "TAG_UNKNOWN"),
        })
        self.assertTrue(set(result["draft"]).isdisjoint(DRAFT_SCHEMA["properties"]["fields"]["required"]))

    def test_missing_budget_and_scope_are_separate_questions_only_when_both_missing(self):
        draft = deepcopy(CASES[0]["draft"])
        draft["fields"]["budget_cap"] = {"state": "missing", "value": None, "raw_text": None}
        before = self.snapshot()
        for missing_basis in (False, True):
            want = {("/fields/budget_cap", "FIELD_MISSING")}
            if missing_basis:
                draft["fields"]["budget_basis"] = {"state": "missing", "value": None, "raw_text": None}
                want.add(("/fields/budget_basis", "FIELD_MISSING"))
            with self.subTest(missing_basis=missing_basis), patch.object(self.provider, "extract", return_value=draft):
                result = self.extract(CASES[0]["source_text"])
                RESPONSE.validate(result)
                self.assertEqual(result["status"], "needs_clarification")
                self.assertNotIn("budget_cap", result["draft"])
                self.assertEqual("budget_basis" in result["draft"], not missing_basis)
                self.assertEqual({(i["field"], i["code"]) for i in result["issues"]}, want)
        self.assertEqual(self.snapshot(), before)

    def test_unconfirmed_budget_transport_and_taboo(self):
        result = self.extract(CASES[1]["source_text"])
        self.assertEqual(result["fields"]["taboo_tags"], {"state": "missing"})
        self.assertEqual(result["fields"]["allowed_transport"], {"state": "ambiguous"})
        self.assertNotIn("budget_cap", result["draft"])
        self.assertNotIn("budget_basis", result["draft"])
        question = next(i for i in result["issues"] if i["code"] == "TRANSPORT_VAGUE")
        self.assertEqual(question["options"], ["metro", "bus", "taxi", "walk", "bicycle"])
        before = self.snapshot()
        response = self.client.put(self.path + FORM, json=result["draft"], headers=self.headers)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.snapshot(), before)

    def test_incorrectly_resolved_fields_are_checked_again(self):
        draft = deepcopy(CASES[-1]["draft"])
        fields = draft["fields"]
        fields["budget_basis"]["value"]["scope"] = "per_group"
        fields["allowed_transport"].update(value=["bus", "metro"], raw_text="公交地铁都行")
        fields["taboo_tags"]["raw_text"] = "凭空捏造的回答"
        fields["available_windows"]["value"].append({
            "start": "2026-12-05T13:00:00+08:00", "end": "2026-12-05T05:00:00Z",
        })
        with patch.object(self.provider, "extract", return_value=draft):
            result = self.extract("全组80元，公交地铁都行")
        self.assertEqual(result["fields"]["taboo_tags"]["state"], "missing")
        self.assertEqual(result["fields"]["available_windows"]["state"], "conflict")
        self.assertTrue(set(result["draft"]).isdisjoint(
            {"available_windows", "budget_basis", "budget_cap", "allowed_transport", "taboo_tags"}))
        self.assertEqual({(i["field"], i["code"]) for i in result["issues"]}, {
            ("/fields/available_windows/value/1/end", "TIME_REVERSED"),
            ("/fields/budget_cap", "BUDGET_SCOPE_UNCLEAR"),
            ("/fields/allowed_transport", "TRANSPORT_VAGUE"), ("/fields/taboo_tags", "TABOO_MISSING"),
        })
        self.assertNotIn("凭空捏造", str(result))

    def test_explicit_lists_agree_with_evidence_and_stay_read_only(self):
        before = self.snapshot()
        for phrase, value, expected in [
            ("只接受公交和地铁", ["bus", "metro"], ["bus", "metro"]),
            ("自行车和步行都可以", ["bicycle", "walk"], ["bicycle", "walk"]),
            ("我只接受公交、步行和地铁，这三种均可。", ["metro", "walk", "bus"], ["metro", "walk", "bus"]),
            ("bike 或者步行都可以", ["bike", "walk"], ["bicycle", "walk"]),
            ("公交和地铁都行", ["metro", "bus"], ["metro", "bus"]),
        ]:
            draft = deepcopy(CASES[0]["draft"])
            draft["fields"]["allowed_transport"].update(value=value, raw_text=phrase)
            with self.subTest(phrase=phrase), patch.object(self.provider, "extract", return_value=draft):
                result = self.extract(phrase + "。没有禁忌。")
                self.assertEqual(result["status"], "ready")
                self.assertEqual(result["draft"]["allowed_transport"], expected)
                self.assertEqual(result["issues"], [])
        self.assertEqual(self.snapshot(), before)

    def test_vague_or_inconsistent_lists_never_expand_transport(self):
        modes = ["bus", "metro"]
        for phrase, state, value, code in [
            ("公交地铁都行", "resolved", modes, "TRANSPORT_VAGUE"),
            ("交通都可以", "resolved", modes, "TRANSPORT_VAGUE"),
            ("随便坐什么都可以", "resolved", modes, "TRANSPORT_VAGUE"),
            ("公交和地铁都可以", "ambiguous", modes, "TRANSPORT_VAGUE"),
            ("公交和地铁都可以", "conflict", modes, "TRANSPORT_VAGUE"),
            ("公交和地铁都可以", "resolved", modes + ["taxi"], "TRANSPORT_VAGUE"),
            ("公交和地铁都可以", "resolved", ["metro"], "TRANSPORT_VAGUE"),
            ("公交和地铁，这三种都可以", "resolved", modes, "TRANSPORT_VAGUE"),
            ("公交和地铁都可以，但我不能坐地铁", "resolved", modes, "TRANSPORT_VAGUE"),
            ("除了公交和地铁都可以", "resolved", modes, "TRANSPORT_VAGUE"),
            ("公交和飞毯都可以", "resolved", ["bus", "flying"], "TRANSPORT_UNKNOWN"),
        ]:
            draft = deepcopy(CASES[0]["draft"])
            draft["fields"]["allowed_transport"].update(state=state, value=value, raw_text=phrase)
            with self.subTest(phrase=phrase, state=state, value=value), \
                    patch.object(self.provider, "extract", return_value=draft):
                result = self.extract(phrase + "。没有禁忌。")
                self.assertNotIn("allowed_transport", result["draft"])
                self.assertEqual([(i["field"], i["code"]) for i in result["issues"]],
                                 [("/fields/allowed_transport", code)])

    def test_transport_list_formatting_keeps_explicit_consent(self):
        before = self.snapshot()
        for phrase in ("我这次步行与打车均可", "步行和打车这2种都可以。", "步行与打车均可，",
                       "本次只接受步行、打车，这两种均可", "步行与打车均可"):
            raw = deepcopy(CASES[0]["draft"])
            raw["fields"]["allowed_transport"].update(raw_text=phrase, value=["taxi", "walk"])
            text = "预算不超过80元，" + phrase.rstrip("，") + "，没有禁忌。"
            with self.subTest(phrase=phrase), patch.object(self.provider, "extract", return_value=raw):
                result = self.extract(text)
                self.assertEqual(result["status"], "ready")
                self.assertEqual(result["draft"]["allowed_transport"], ["taxi", "walk"])
        self.assertEqual(self.snapshot(), before)

    def test_transport_requires_matching_evidence_in_members_text(self):
        before = self.snapshot()
        for text, evidence in [
            ("明天下午出门", None),
            ("我 想先看看", " "),
            ("交通随便", "步行与打车均可"),
            ("只接受步行", "只接受步行"),
            ("我不接受步行与打车均可", "步行与打车均可"),
            ("步行与打车均可，但我不能打车", "步行与打车均可"),
            ("我这次步行与打车均可，别打车", "我这次步行与打车均可"),
            ("步行与打车均可但现在只接受步行", "步行与打车均可"),
            ("只接受步行、打车和地铁", "只接受步行、打车"),
            ("步行与打车均可。不过打车不行。", "步行与打车均可"),
            ("步行与打车都不接受", "步行与打车都不接受"),
            ("除步行与打车以外都可以", "步行与打车"),
            ("步行与打车这3种均可", "步行与打车这3种均可"),
            ("除了步行与打车都行", "步行与打车都行"),
            ("步行打车均可", "步行打车均可"),
            ("步行打车均可", "步行打车"),
            ("步行与打车这3种均可", "步行与打车"),
        ]:
            raw = deepcopy(CASES[0]["draft"])
            raw["fields"]["allowed_transport"].update(raw_text=evidence, value=["walk", "taxi"])
            raw["source_text"] = "步行与打车均可，没有禁忌。"
            original = deepcopy(raw)
            with self.subTest(text=text), patch.object(self.provider, "extract", return_value=raw):
                result = self.extract(text + "。没有禁忌。")
                self.assertEqual(result["status"], "needs_clarification")
                self.assertNotIn("allowed_transport", result["draft"])
                self.assertEqual([i["code"] for i in result["issues"]], ["TRANSPORT_VAGUE"])
                self.assertEqual(result["fields"]["allowed_transport"], {"state": "ambiguous"})
                self.assertEqual(raw, original)
                if not evidence or evidence not in text:
                    self.assertIsNone(result["issues"][0]["evidence"])
        self.assertEqual(self.snapshot(), before)

    def test_other_transport_exclusion_does_not_block_allowed_mode(self):
        for text, evidence, modes in [
            ("不能打车，不过可坐地铁，预算不超过80元", "可坐地铁", ["metro"]),
            ("我不能打车但可以乘地铁", "可以乘地铁", ["metro"]),
            ("地铁和公交均可但预算不能超过80元", "地铁和公交均可", ["metro", "bus"]),
            ("只接受公交，地铁这2种均可", "只接受公交，地铁这2种均可", ["metro", "bus"]),
        ]:
            raw = deepcopy(CASES[0]["draft"])
            raw["fields"]["allowed_transport"].update(raw_text=evidence, value=modes)
            with self.subTest(text=text), patch.object(self.provider, "extract", return_value=raw):
                result = self.extract(text + "，没有禁忌。")
                self.assertEqual(result["status"], "ready")
                self.assertEqual(result["draft"]["allowed_transport"], modes)

    def test_mode_word_alone_does_not_override_context(self):
        for text, evidence, code in [
            ("我不会骑车", "骑车", "bicycle"),
            ("我不喜欢坐地铁", "地铁", "metro"),
            ("打车不太方便", "打车", "taxi"),
            ("下午去步行街，交通随便", "步行", "walk"),
            ("下午去business中心", "bus", "bus"),
        ]:
            raw = deepcopy(CASES[0]["draft"])
            raw["fields"]["allowed_transport"].update(raw_text=evidence, value=[code])
            with self.subTest(text=text), patch.object(self.provider, "extract", return_value=raw):
                result = self.extract(text + "，没有禁忌。")
                self.assertNotIn("allowed_transport", result["draft"])
                self.assertEqual([i["code"] for i in result["issues"]], ["TRANSPORT_VAGUE"])

    def test_taboo_unknown_missing_and_explicit_none_use_different_paths(self):
        for phrase, state, value, expected in [
            (None, "missing", None, "TABOO_MISSING"),
            ("不去云端乐场", "ambiguous", None, "TAG_UNKNOWN"),
            ("不去云端乐场", "ambiguous", ["unmapped"], "TAG_UNKNOWN"),
            ("不去云端乐场", "resolved", ["unmapped"], "TAG_UNKNOWN"),
            ("没有禁忌", "resolved", [], None),
            ("不去画廊", "resolved", ["gallery"], None),
        ]:
            draft = deepcopy(CASES[0]["draft"])
            draft["fields"]["taboo_tags"].update(state=state, value=value, raw_text=phrase)
            # 即使模型的追问不一致，服务也依据字段重算，不能信任问题话术。
            draft["issues"] = [{"field": "/fields/taboo_tags", "code": "TABOO_MISSING",
                                "question": "untrusted-question"}]
            with self.subTest(state=state, value=value), patch.object(self.provider, "extract", return_value=draft):
                result = self.extract("这次可坐地铁或公交。" + (phrase or ""))
                self.assertNotIn("untrusted-question", str(result))
                if expected:
                    self.assertNotIn("taboo_tags", result["draft"])
                    self.assertEqual([(i["field"], i["code"], i["evidence"]) for i in result["issues"]],
                                     [("/fields/taboo_tags", expected, phrase)])
                else:
                    self.assertEqual(result["draft"]["taboo_tags"], value)
                    self.assertEqual(result["issues"], [])

    def test_model_request_and_aliases(self):
        self.provider.mode = "model"
        self.provider.model = "unit-test-model"
        self.provider.url = "https://example.invalid/v1/chat/completions"
        self.provider.api_key = "test-secret"
        draft = deepcopy(CASES[-1]["draft"])
        draft["fields"] = {k: draft["fields"][k] for k in DRAFT_SCHEMA["properties"]["fields"]["required"]}
        draft["fields"]["allowed_transport"].update(value=["bike", "bicycle"], raw_text="骑车")
        text = "我骑车，无禁忌"
        response = httpx.Response(200, request=httpx.Request("POST", self.provider.url),
                                  json={"choices": [{"message": {"content": json.dumps(draft)}}]})
        with patch("httpx.AsyncClient.post", return_value=response) as post:
            with self.assertLogs("backend.extraction", level="INFO") as logged:
                result = self.extract(text)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["draft"]["allowed_transport"], ["bicycle"])
        self.assertEqual(result["extraction"]["model_version"], "unit-test-model")
        payload = post.await_args.kwargs["json"]
        prompt = payload["messages"][0]["content"]
        self.assertEqual(result["extraction"]["prompt_version"], "preference-extract-v3")
        self.assertIn('"bike": "bicycle"', prompt)
        self.assertIn("TAG_UNKNOWN", prompt)
        self.assertIn("TABOO_MISSING", prompt)
        self.assertEqual(json.loads(payload["messages"][1]["content"]), {
            "text": text, "trip_date": "2026-12-05", "timezone": "Asia/Shanghai",
        })
        self.assertNotIn(self.room["member_token"], str(payload))
        self.assertNotIn(text, str(logged.output))
        self.assertNotIn("test-secret", str(logged.output))
        self.assertIn(result["request_id"], str(logged.output))

    def test_provider_failure_preserves_previously_saved_form(self):
        complete = self.extract(CASES[-1]["source_text"])["draft"]
        self.assertEqual(self.client.put(self.path + FORM, headers=self.headers, json=complete).status_code, 200)
        before = self.snapshot()
        self.provider.mode = "model"
        self.provider.model = "stub"
        self.provider.url = "https://example.invalid/chat"
        request = httpx.Request("POST", self.provider.url)
        bad = deepcopy(CASES[-1]["draft"])
        bad["fields"]["budget_cap"]["value"] = "80"
        for upstream, reason in [
            (httpx.ReadTimeout("private"), "timeout"),
            (httpx.ConnectError("private"), "provider_unavailable"),
            (httpx.Response(401, request=request, json={"error": "private"}), "provider_unavailable"),
            (httpx.Response(402, request=request, json={"error": "private"}), "provider_unavailable"),
            (httpx.Response(429, request=request), "rate_limited"),
            (httpx.Response(500, request=request), "provider_unavailable"),
            (httpx.Response(200, request=request, content=b"private"), "invalid_output"),
            (httpx.Response(200, request=request, json={"choices": [
                {"message": {"content": json.dumps(bad)}}]}), "invalid_output"),
        ]:
            with self.subTest(reason=reason), patch("httpx.AsyncClient.post", side_effect=[upstream]):
                result = self.extract("私密输入", status=503)
                self.assertEqual(result["error"]["code"], "EXTRACTION_UNAVAILABLE")
                self.assertEqual(result["error"]["details"]["reason"], reason)
                self.assertNotIn("http_status", result["error"]["details"])
                self.assertNotIn("upstream_category", result["error"]["details"])
                self.assertNotIn("private", str(result))
                self.assertNotIn("私密输入", str(result))
        self.provider.timeout = 0.01

        async def delayed(*args, **kwargs):
            await asyncio.sleep(1)

        with patch("httpx.AsyncClient.post", side_effect=delayed):
            self.assertEqual(self.extract("超时", status=503)["error"]["details"]["reason"], "timeout")
        self.assertEqual(before, self.snapshot())
        retry = self.client.put(self.path + FORM, headers=self.headers, json=complete)
        self.assertEqual(retry.json()["preference_revision"], 1)

    def submit_benchmark(self):
        members = [self.room]
        for index, member in enumerate(BENCHMARK["members"]):
            if index:
                joined = self.client.post(BASE + "/join", headers={"Idempotency-Key": f"join-{index}"},
                                          json={"invite_code": self.room["invite_code"],
                                                "display_name": member["display_name"]})
                self.assertEqual(joined.status_code, 201)
                members.append(joined.json())
            form = {key: member[key] for key in PreferencesRequest.model_fields}
            raw = {"schema_version": "1.0", "issues": [], "fields": {
                key: {"state": "resolved", "value": value} for key, value in form.items()
            }}
            raw["fields"]["taboo_tags"]["raw_text"] = "无禁忌"
            transport = "只接受" + "、".join(LABELS_ZH[code] for code in form["allowed_transport"])
            raw["fields"]["allowed_transport"]["raw_text"] = transport
            headers = member_headers(members[index])
            with patch.object(self.provider, "extract", return_value=raw):
                result = self.extract(transport + "，无禁忌", headers)
            self.assertEqual(result["draft"], form)
            self.assertEqual(self.snapshot()["preference_revision"], index)
            for body in [result["draft"], form]:
                saved = self.client.put(self.path + FORM, headers=headers, json=body)
                self.assertEqual(saved.json()["preference_revision"], index + 1)
        return members

    def publish(self):
        response = self.client.post(self.path + "/candidates/publish", headers=self.headers,
                                    json={"collection_round": self.snapshot()["collection_round"], "preference_revision": 4})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_four_confirmed_forms_publish_and_lock_after_restart(self):
        members = self.submit_benchmark()
        room = self.publish()
        batch_id = room["candidate_batch"]["candidate_batch_id"]
        candidates = room["candidates"]
        self.assertEqual([c["candidate_id"] for c in candidates], ["w2-93d032f1", "w2-8a15b113", "w2-6f5ed2b9"])
        self.assertTrue(all(c["rule_result"]["status"] == "feasible" for c in candidates))
        self.assertEqual([c["team_cost"] for c in candidates], [4400, 5600, 1600])
        vote = {"candidate_batch_id": batch_id, "candidate_id": candidates[0]["candidate_id"]}
        for member in members:
            self.assertEqual(self.client.put(self.path + "/votes/me", headers=member_headers(member),
                                             json=vote).status_code, 200)
        selection = self.client.post(self.path + "/selection", headers=self.headers,
                                     json={**vote, "expected_plan_version": None}).json()["selected_plan"]
        for member in members:
            confirmation = self.client.post(self.path + "/confirmations", headers=member_headers(member),
                                            json=selection)
            self.assertEqual(confirmation.status_code, 200)
        with TestClient(create_app(self.db)) as restarted:
            for member in members:
                snapshot = restarted.get(self.path, headers=member_headers(member)).json()
                self.assertEqual(snapshot["locked_plan"], selection)
                self.assertEqual(len(snapshot["confirmation_progress"]["confirmed_member_ids"]), 4)

    def test_recheck_phase_and_collection_round_after_provider(self):
        self.submit_benchmark()
        for reopen in (False, True):
            async def delayed(*args):
                published = await asyncio.to_thread(self.publish)
                if reopen:
                    reset = await asyncio.to_thread(
                        self.client.post, self.path + "/reopen", headers=self.headers,
                        json={"candidate_batch_id": published["candidate_batch"]["candidate_batch_id"]},
                    )
                    self.assertEqual(reset.status_code, 200)
                return deepcopy(CASES[-1]["draft"])

            with patch.object(self.provider, "extract", side_effect=delayed):
                result = self.extract(CASES[-1]["source_text"], status=409)["error"]
            if not reopen:
                self.assertEqual(result["code"], "INVALID_PHASE")
                with patch.object(self.provider, "extract", new_callable=AsyncMock) as invoke:
                    self.assertEqual(self.extract("新请求", status=409)["error"]["code"], "INVALID_PHASE")
                    invoke.assert_not_awaited()
                published = self.snapshot()
                reset = self.client.post(self.path + "/reopen", headers=self.headers,
                                         json={"candidate_batch_id": published["candidate_batch"]["candidate_batch_id"]})
                self.assertEqual(reset.status_code, 200)
            else:
                self.assertEqual(result["code"], "STALE_COLLECTION_ROUND")
                self.assertEqual(result["details"]["current_collection_round"], 3)
