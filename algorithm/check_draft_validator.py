"""草稿校验器的确定性回归：追问码、DTO 等价、硬约束复检。"""

import copy
import json
from pathlib import Path

from algorithm.conflict_detector import detect
from scratch.draft_validator import validate_draft, dto_equal

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "scratch/preference-draft-cases.json").read_text(
    encoding="utf-8"))


def issue_keys(issues):
    return {(i["field"], i["code"]) for i in issues}


def expected_keys(case):
    return {(i["field"], i["code"]) for i in case["draft"]["issues"]}


def check_cases():
    failures = []
    for case in CASES["cases"]:
        result = validate_draft(case["draft"], CASES["room_date"])
        got = issue_keys(result["issues"])
        want = expected_keys(case)
        if not want <= got:
            failures.append((case["case_id"], "漏码",
                             str(sorted(want - got))))
        if (case["case_id"] in ("C01", "C07")) != result["ready"]:
            failures.append((case["case_id"], "ready 不符",
                             "期望 " + str(case["case_id"] in ("C01", "C07"))
                             + " 实得 " + str(result["ready"])))
    return failures


def check_dto_equivalence():
    case = CASES["cases"][0]
    draft = copy.deepcopy(case["draft"])
    draft["fields"]["allowed_transport"]["value"] = ["bicycle"]
    result = validate_draft(draft, CASES["room_date"])
    hand = copy.deepcopy(result["dto"])
    hand["allowed_transport"] = ["bike"]
    return dto_equal(result["dto"], hand)


def check_detector_integration():
    case = CASES["cases"][0]
    result = validate_draft(case["draft"], CASES["room_date"])
    fixture = json.loads((ROOT / "fixtures/demo-trip.json").read_text(
        encoding="utf-8"))
    member = fixture["members"][0]
    for key, value in result["dto"].items():
        member[key] = value
    candidate_id = fixture["candidates"][0]["candidate_id"]
    report = detect(fixture, candidate_id)
    return report["status"]


def check_correction():
    case = next(c for c in CASES["cases"] if c["case_id"] == "C02")
    draft = copy.deepcopy(case["draft"])
    fields = draft["fields"]
    fields["available_windows"].update({
        "status": "resolved",
        "value": [{"start": "2026-12-05T13:30:00+08:00",
                   "end": "2026-12-05T17:00:00+08:00"}],
    })
    fields["budget_cap"]["status"] = "resolved"
    fields["budget_basis"].update({
        "status": "resolved",
        "value": {"includes_transport": True, "scope": "per_person",
                  "share_rule": None},
    })
    fields["allowed_transport"].update({
        "status": "resolved", "value": ["metro", "bus"]})
    fields["taboo_tags"].update({"status": "resolved", "value": []})
    result = validate_draft(draft, CASES["room_date"])
    return result["ready"], result["dto"] is not None


def check_equal_start_end():
    case = CASES["cases"][0]
    draft = copy.deepcopy(case["draft"])
    draft["fields"]["available_windows"]["value"] = [
        {"start": "2026-12-05T13:00:00+08:00",
         "end": "2026-12-05T13:00:00+08:00"}]
    result = validate_draft(draft, CASES["room_date"])
    return any(i["code"] == "TIME_REVERSED" for i in result["issues"])


def main():
    failures = check_cases()
    print("回归 case 数:", len(CASES["cases"]))
    for case in CASES["cases"]:
        result = validate_draft(case["draft"], CASES["room_date"])
        codes = [i["code"] for i in result["issues"]]
        print(" ", case["case_id"], "ready=" + str(result["ready"]),
              "码=" + ",".join(codes) if codes else "码=无")
    print("码或 ready 不符:", len(failures))
    for item in failures:
        print("  ", item)
    print("DTO 归一等价:", check_dto_equivalence())
    print("补答后转 ready:", check_correction())
    print("起止相等被拦:", check_equal_start_end())
    print("检测器接入状态:", check_detector_integration())
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
