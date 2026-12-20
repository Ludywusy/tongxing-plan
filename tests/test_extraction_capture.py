"""只用契约样例或模拟上游，不能把这些用例当作真实模型成绩。"""

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx

from backend.extraction_provider import ExtractionFailure, ExtractionProvider, SAMPLES
from scripts.capture_extraction import PROJECTION_VERSION, STAGES, capture, measure
from scripts.evaluate_week4_extraction import load_cases


class CaptureTests(IsolatedAsyncioTestCase):
    def setUp(self):
        samples = json.loads(SAMPLES.read_text(encoding="utf-8"))
        self.context = {k: samples[k] for k in ("room_date", "timezone")}
        self.samples = {c["case_id"]: c for c in samples["cases"]}
        self.upstream = AsyncMock(mode="model", model="fake-model", url="https://example.invalid/secret")

    async def pair(self, key, draft=None):
        sample = self.samples[key]
        self.upstream.extract.return_value = draft or sample["draft"]
        return await measure(self.upstream, {"id": key, "text": sample["source_text"]}, self.context)

    async def test_same_response_before_and_after_rules(self):
        draft = deepcopy(self.samples["C01"]["draft"])
        draft["fields"]["taboo_tags"]["raw_text"] = "不在原文的私密片段"
        draft["issues"] = []
        before, after = await self.pair("C01", draft)
        self.upstream.extract.assert_awaited_once()
        self.assertEqual(before["fields"]["taboo_tags"], [])
        self.assertIsNone(after["fields"]["taboo_tags"])
        self.assertEqual(after["follow_ups"], ["taboo_tags"])
        self.assertEqual(before["fields"]["budget_basis"], {"scope": "per_person", "includes_transport": True})
        for entry in [before, after]:
            encoded = json.dumps(entry, ensure_ascii=False)
            for forbidden in ("raw_text", "source_text", "私密", "question", "evidence", "share_rule"):
                self.assertNotIn(forbidden, encoded)

    async def test_followup_projection_in_both_stages(self):
        for key, field in (("C02", "budget_basis"), ("C03", "available_windows")):
            for observation in await self.pair(key):
                self.assertIn(field, observation["follow_ups"])
                self.assertNotIn("budget_cap", observation["follow_ups"])

    async def test_alias_is_normalized_only_by_service(self):
        for state, value, raw, checked in [
            ("resolved", ["bike"], ["<unknown>"], ["bicycle"]),
            ("resolved", ["bicycle"], ["bicycle"], ["bicycle"]),
            ("resolved", ["Bike"], ["<unknown>"], None),
            ("ambiguous", None, None, None),
        ]:
            with self.subTest(state=state, value=value):
                draft = deepcopy(self.samples["C01"]["draft"])
                draft["fields"]["allowed_transport"].update(state=state, value=value, raw_text="bike")
                self.upstream.extract.return_value = draft
                pair = await measure(self.upstream, {"id": "alias", "text": "只接受 bike。没有禁忌。"},
                                     self.context)
                self.assertEqual([r["fields"]["allowed_transport"] for r in pair], [raw, checked])
                self.assertEqual(pair[1]["follow_ups"], ["allowed_transport"] if checked is None else [])
                self.assertNotIn("bike", json.dumps(pair).lower())

    async def test_unrecognized_tags_redacted(self):
        draft = deepcopy(self.samples["C01"]["draft"])
        draft["fields"]["taboo_tags"]["value"] = ["sensitive-custom-tag"]
        pair = await self.pair("C01", draft)
        self.assertEqual(pair[0]["fields"]["taboo_tags"], ["<unknown>"])
        self.assertNotIn("sensitive", json.dumps(pair))

    async def test_transport_evidence_changes_only_service_projection(self):
        for suffix, keep in (("，没有禁忌", True), ("，但不能打车，没有禁忌", False)):
            with self.subTest(keep=keep):
                raw = deepcopy(self.samples["C01"]["draft"])
                phrase = "步行与打车这2种均可"
                raw["fields"]["allowed_transport"].update(raw_text=phrase, value=["walk", "taxi"])
                self.upstream.extract.return_value = raw
                self.upstream.extract.reset_mock()
                before, after = await measure(self.upstream, {"id":"new", "text":phrase + suffix}, self.context)
                self.upstream.extract.assert_awaited_once()
                self.assertEqual(before["fields"]["allowed_transport"], ["walk", "taxi"])
                self.assertEqual(after["fields"]["allowed_transport"], ["walk", "taxi"] if keep else None)
                self.assertEqual(after["follow_ups"], [] if keep else ["allowed_transport"])
                self.assertNotIn(phrase, json.dumps([before, after], ensure_ascii=False))

    async def test_failure_has_no_projected_values(self):
        for cause, result in (("timeout", "timeout"), ("rate_limited", "upstream_error"),
                              ("invalid_output", "invalid_response")):
            self.upstream.extract.side_effect = ExtractionFailure(cause)
            for observation in await self.pair("C01"):
                self.assertEqual(observation["status"], result)
                keys = {"case_id", "duration_ms", "status"}
                if result == "invalid_response":
                    keys.add("failure_stage")
                    self.assertEqual(observation["failure_stage"], "provider_output")
                self.assertEqual(set(observation), keys)

    async def test_http_status_without_response_body_or_credentials(self):
        provider = ExtractionProvider()
        provider.mode, provider.model = "model", "test-model"
        provider.url, provider.api_key = "https://example.invalid/private-path", "private-key"
        for code in (400, 401, 402, 403, 404, 407, 422, 429, 500, 503):
            response = httpx.Response(code, json={"error": "private-reply"})
            with self.subTest(code=code), patch("httpx.AsyncClient.post", return_value=response) as post:
                pair = await measure(provider, {"id": "case", "text": "private-text"}, self.context)
                post.assert_awaited_once()
                for row in pair:
                    self.assertEqual(row["status"], "upstream_error")
                    self.assertEqual(row["http_status"], code)
                    self.assertNotIn("private", json.dumps(row))
                    self.assertNotIn("fields", row)

    async def test_transport_categories_are_bounded_and_private(self):
        provider = ExtractionProvider()
        provider.mode, provider.model = "model", "test-model"
        provider.url, provider.api_key = "https://example.invalid", "private-key"
        for error, category in ((httpx.ProxyError("private"), "proxy"),
                                (httpx.ConnectError("private"), "connection"),
                                (httpx.ConnectError("CERTIFICATE_VERIFY_FAILED private"), "tls"),
                                (httpx.ReadError("private"), "network")):
            with self.subTest(category=category), patch("httpx.AsyncClient.post", side_effect=error):
                pair = await measure(provider, {"id": "case", "text": "private-text"}, self.context)
                for row in pair:
                    self.assertEqual(row["upstream_category"], category)
                    self.assertNotIn("http_status", row)
                    self.assertNotIn("private", json.dumps(row))
        bad = ExtractionFailure("provider_unavailable", http_status="private", category="private")
        self.assertIsNone(bad.http_status)
        self.assertIsNone(bad.category)

    async def test_request_denied_stops_batch_and_scores_attempts_only(self):
        catalogue = load_cases()
        with TemporaryDirectory() as temp, patch("scripts.capture_extraction.ROOT", Path(temp)), \
                patch("scripts.capture_extraction.rule_version", return_value="test-rules"):
            for code in (401, 402, 403, 404, 407, 429):
                with self.subTest(code=code):
                    self.upstream.extract.reset_mock()
                    self.upstream.extract.side_effect = [self.samples["C01"]["draft"],
                                                         ExtractionFailure("provider_unavailable", http_status=code)]
                    result = await capture(self.upstream, catalogue, "development")
                    self.assertEqual((self.upstream.extract.await_count, result["attempted"], result["planned"]),
                                     (2, 2, 30))
                    for stage in STAGES:
                        path = Path(temp) / result["output"] / (stage + "-score.json")
                        score = json.loads(path.read_text(encoding="utf-8"))
                        self.assertEqual((score["attempted"], score["not_run"]), (2, 28))
                        self.assertEqual(score["outcomes"]["upstream_error"], 1)

    async def test_schema_diagnostics_never_include_invalid_data_or_property_names(self):
        for section, rule in (("fields", "additionalProperties"), ("budget_cap", "type"), ("issues", "enum")):
            draft = deepcopy(self.samples["C01"]["draft"])
            if section == "fields":
                draft["fields"]["private-key"] = "private-value"
            elif section == "budget_cap":
                draft["fields"]["budget_cap"]["value"] = "private-value"
            else:
                draft["issues"] = [{"code": "private-value", "field": "/fields/budget_cap",
                                    "question": "private-question"}]
            with self.subTest(section=section):
                for row in await self.pair("C01", draft):
                    self.assertEqual(row["status"], "invalid_response")
                    self.assertEqual(row["failure_stage"], "draft_schema")
                    self.assertEqual((row["section"], row["schema_rule"]), (section, rule))
                    self.assertNotIn("private", json.dumps(row))
                    self.assertNotIn("fields", row)

    async def test_service_error_keeps_only_valid_model_projection(self):
        with patch("scripts.capture_extraction.checked_fields", side_effect=ValueError("private-details")):
            before, after = await self.pair("C01")
        self.assertEqual(before["status"], "ok")
        self.assertEqual(after["status"], "invalid_response")
        self.assertEqual(after["failure_stage"], "service_validation")
        self.assertNotIn("fields", after)
        self.assertNotIn("private", json.dumps(after))

    async def test_missing_budget_is_asked_in_two_fields_without_inventing_model_questions(self):
        draft = deepcopy(self.samples["C01"]["draft"])
        for name in ("budget_cap", "budget_basis"):
            draft["fields"][name] = {"state": "missing", "value": None, "raw_text": None}
        draft["issues"] = []
        before, after = await self.pair("C01", draft)
        self.assertEqual(before["follow_ups"], [])
        self.assertEqual(after["follow_ups"], ["budget_basis", "budget_cap"])
        self.assertIsNone(after["fields"]["budget_cap"])
        self.assertIsNone(after["fields"]["budget_basis"])

    async def test_development_only_and_score_compatible(self):
        catalogue = load_cases()
        self.upstream.extract.side_effect = [self.samples["C01"]["draft"], {"broken": True}]
        with TemporaryDirectory() as temp, patch("scripts.capture_extraction.ROOT", Path(temp)), \
                patch("scripts.capture_extraction.rule_version", return_value="test-rules"):
            result = await capture(self.upstream, catalogue, "development", 2)
            folder = Path(temp) / result["output"]
            self.assertEqual(self.upstream.extract.await_count, 2)
            for stage in STAGES:
                data = (folder / (stage + ".json")).read_text(encoding="utf-8")
                self.assertNotIn("secret", data)
                batch = json.loads(data)
                self.assertEqual(batch["stage"], stage)
                self.assertEqual(batch["rule_version"], "test-rules")
                self.assertEqual(batch["projection_version"], PROJECTION_VERSION)
                self.assertEqual(PROJECTION_VERSION, "extraction-projection-v1")
                self.assertEqual([catalogue[1][row["case_id"]]["split"] for row in batch["observations"]],
                                 ["development", "development"])
                score = json.loads((folder / (stage + "-score.json")).read_text(encoding="utf-8"))
                self.assertEqual((score["attempted"], score["not_run"]), (2, 28))
                self.assertEqual(score["outcomes"]["invalid_response"], 1)

    async def test_replay_is_never_scored_as_model(self):
        self.upstream.mode = "mock"
        with self.assertRaises(ValueError):
            await capture(self.upstream, load_cases(), "development")
        self.upstream.extract.assert_not_awaited()
