"""交通反例回归：草稿追问码、别名归一与检测器分段违反。"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from algorithm.conflict_detector import detect
from algorithm.draft_validator import validate_draft

CASES_FILE = "schemas/preference-draft-cases.json"
TRIP_FILE = "fixtures/demo-trip.json"
OUTPUT_FILE = "reproduction/week6/transport-counterexamples.json"
ROOM_DATE = "2026-12-05"
FIELD = "/fields/allowed_transport"
NODE = "c01-n01"

DRAFT_EXAMPLES = [
    ("T01", "明确交通列表", "resolved", ["metro", "bus"],
        "坐地铁和公交都行", [], True, ["metro", "bus"]),
    ("T02", "泛泛同意", "ambiguous", None, "都行",
        ["TRANSPORT_VAGUE"], False, None),
    ("T03", "泛泛同意变体", "ambiguous", [], "随便，都可以",
        ["TRANSPORT_VAGUE"], False, None),
    ("T04", "无法映射的方式", "resolved", ["飞船"], "坐飞船",
        ["TRANSPORT_UNKNOWN"], False, None),
    ("T05", "空列表", "missing", [], None,
        ["FIELD_MISSING"], False, None),
    ("T06", "bike 别名", "resolved", ["bike"], "骑车",
        [], True, ["bicycle"]),
    ("T07", "大小写敏感", "resolved", ["BICYCLE"], "BICYCLE",
        ["TRANSPORT_UNKNOWN"], False, None),
    ("T08", "别名与规范码混用", "resolved", ["bike", "metro"],
        "骑车或地铁", [], True, ["bicycle", "metro"]),
]


def load_json(rel: str) -> Any:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def base_draft(cases: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(
        next(c for c in cases["cases"] if c["case_id"] == "C01")["draft"])


def draft_report(cases: dict[str, Any], status: str,
    value: Any, raw: str | None) -> dict[str, Any]:
    draft = base_draft(cases)
    draft["fields"]["allowed_transport"].update({
        "status": status,
        "value": copy.deepcopy(value),
        "raw_text": raw,
    })
    return validate_draft(draft, ROOM_DATE)


def check_draft_examples() -> tuple[list[str], list[dict[str, Any]]]:
    cases = load_json(CASES_FILE)
    failures = []
    rows = []
    for spec in DRAFT_EXAMPLES:
        case_id, focus, status, value, raw, want_codes, want_ready, want_dto = spec
        result = draft_report(cases, status, value, raw)
        codes = [i["code"] for i in result["issues"]]
        dto = result["dto"]["allowed_transport"] if result["dto"] else None
        if codes != want_codes:
            failures.append(case_id + " 追问码不符: " + "/".join(codes))
        if result["ready"] != want_ready:
            failures.append(case_id + " ready 不符")
        if dto != want_dto:
            failures.append(case_id + " 归一结果不符: " + str(dto))
        if codes and any(i["field"] != FIELD for i in result["issues"]):
            failures.append(case_id + " 追问定位不是 " + FIELD)
        rows.append({
            "case_id": case_id,
            "focus": focus,
            "status": status,
            "value": value,
            "raw_text": raw,
            "want_codes": want_codes,
            "want_ready": want_ready,
            "want_dto": want_dto,
            "got_codes": codes,
            "got_ready": result["ready"],
            "got_dto": dto,
        })
    return failures, rows


def detector_report(fixture: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    result = detect(fixture, "c01")
    rules = [r["rule_id"] for r in result["reasons"]]
    fields = [r["field"] for r in result["reasons"]
        if r["rule_id"] == "R-TRANS-01"]
    return result["status"], rules, fields


def clean_fixture() -> dict[str, Any]:
    fixture = load_json(TRIP_FILE)
    for member in fixture["members"]:
        member["budget_cap"] = 12000
    return fixture


def check_detector_examples() -> tuple[list[str], list[dict[str, Any]]]:
    base = clean_fixture()
    failures = []
    rows = []

    status, rules, fields = detector_report(copy.deepcopy(base))
    if status != "feasible" or rules:
        failures.append("D01 基线应可行且无违反")
    rows.append({"case_id": "D01", "focus": "交通集合匹配",
        "want_status": "feasible", "want_rules": [],
        "want_fields": [], "got_status": status,
        "got_rules": rules, "got_fields": fields})

    mismatch = copy.deepcopy(base)
    for member in mismatch["members"]:
        member["allowed_transport"] = ["bike"]
    status, rules, fields = detector_report(mismatch)
    if status != "infeasible" or rules.count("R-TRANS-01") != 4:
        failures.append("D02 应报 4 条 R-TRANS-01")
    if fields != [NODE] * 4:
        failures.append("D02 违反节点定位不符: " + "/".join(fields))
    rows.append({"case_id": "D02", "focus": "成员集合与分段冲突",
        "want_status": "infeasible", "want_rules": ["R-TRANS-01"] * 4,
        "want_fields": [NODE] * 4, "got_status": status,
        "got_rules": rules, "got_fields": fields})

    alias = copy.deepcopy(mismatch)
    candidate = next(c for c in alias["candidates"]
        if c["candidate_id"] == "c01")
    for node in candidate["nodes"]:
        if node["kind"] == "transit":
            node["transport"] = "bicycle"
    status, rules, fields = detector_report(alias)
    if status != "feasible" or "R-TRANS-01" in rules:
        failures.append("D03 归一后不该报 R-TRANS-01")
    rows.append({"case_id": "D03", "focus": "别名投影两侧归一",
        "want_status": "feasible", "want_rules": [],
        "want_fields": [], "got_status": status,
        "got_rules": rules, "got_fields": fields})
    return failures, rows


def main() -> int:
    draft_failures, draft_rows = check_draft_examples()
    detector_failures, detector_rows = check_detector_examples()
    failures = draft_failures + detector_failures
    print("草稿反例:", len(draft_rows))
    for row in draft_rows:
        print(" ", row["case_id"], row["focus"],
            "码=" + ("/".join(row["got_codes"]) or "无"),
            "归一=" + str(row["got_dto"]))
    print("检测器反例:", len(detector_rows))
    for row in detector_rows:
        print(" ", row["case_id"], row["focus"],
            "状态=" + row["got_status"],
            "规则=" + ("/".join(row["got_rules"]) or "无"))
    print("失败项:", len(failures))
    for item in failures:
        print("  ", item)
    if failures:
        return 1
    payload = {
        "version": "transport-counterexamples-1.0",
        "room_date": ROOM_DATE,
        "field": FIELD,
        "draft_examples": draft_rows,
        "detector_examples": detector_rows,
        "note": "交通枚举、bike 别名投影与泛泛同意边界的构造反例。",
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    (ROOT / OUTPUT_FILE).write_text(text + "\n", encoding="utf-8")
    print("反例集:", OUTPUT_FILE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
