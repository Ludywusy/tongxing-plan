"""Regression cases for the optional local model profile."""
import unittest

from backend.compact_extraction import project
from backend.extraction import checked_fields


def parse(text, spans=None):
    date = "2026-12-05"
    return checked_fields(project(spans or {}, text, date), text, date)


class CompactExtractionTests(unittest.TestCase):
    def test_minutes_are_not_money(self):
        draft = parse("13点30分到17点，每人预算50元含往返交通，可坐公交，地铁不行，无禁忌。")
        self.assertEqual(draft["status"], "ready")
        self.assertEqual(draft["draft"]["budget_cap"], 5000)
        self.assertEqual(draft["draft"]["allowed_transport"], ["bus"])
        self.assertEqual(draft["draft"]["available_windows"][0]["start"], "2026-12-05T13:30:00+08:00")

    def test_conflicting_travel_mode(self):
        result = parse("可以坐公交，但是不能坐公交。", {"可接受交通": "公交"})
        self.assertNotIn("allowed_transport", result["draft"])

    def test_date_and_budget_ambiguity(self):
        result = parse("明天下午一点到五点，预算80元，坐地铁。", {"时间": "下午一点到五点"})
        self.assertEqual(result["status"], "needs_clarification")
        self.assertTrue({"DATE_CONFLICT", "BUDGET_SCOPE_UNCLEAR", "TABOO_MISSING"}.issubset(
            {i["code"] for i in result["issues"]}))

    def test_optional_interest_needs_original_words(self):
        text = "我对美术馆很感兴趣。"
        self.assertNotIn("interest_tags", parse(text, {"想去": "公园"})["draft"])
        self.assertEqual(parse(text, {"想去": "美术馆"})["draft"]["interest_tags"], ["gallery"])

    def test_invented_hard_constraints_ignored(self):
        result = parse("未定", {"时间": "13:30-17:00", "个人预算": "70元", "可接受交通": "公交",
                              "不去": "不去公园"})
        self.assertEqual(result["draft"], {})

    def test_mismatched_list_size(self):
        result = parse("地铁、公交这三种均可，无禁忌。")
        self.assertNotIn("allowed_transport", result["draft"])
