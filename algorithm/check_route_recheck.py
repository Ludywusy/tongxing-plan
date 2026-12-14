"""分段复算模块的确定性回归：正向复算、营业三态、负向拦截、尾差守恒。"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from algorithm.route_recheck import recheck_route

FIXTURE = ROOT / "fixtures/week5-route-demo.json"


def load_fixture() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def codes(report: dict[str, Any]) -> set[str]:
    return {i["code"] for i in report["issues"]}


def check_positive(base: dict[str, Any]) -> list[str]:
    failures = []
    report = recheck_route(base)
    timeline = report["timeline"]
    cost = report["cost"]
    shared = report["shared_cost"]
    checks = [
        ("总状态", report["status"], "feasible"),
        ("交通分钟", timeline["transport_minutes"], 66),
        ("活动分钟", timeline["activity_minutes"], 105),
        ("合计分钟", timeline["total_minutes"], 171),
        ("返校余量", timeline["slack_minutes"], 39),
        ("逐人费用", cost["personal_cost_cents"], 400),
        ("团队费用", cost["group_cost_cents"], 1600),
        ("尾差基础", shared["base_cents"], 900),
        ("尾差余数", shared["remainder"], 1),
        ("团队合计", shared["group_cents"], 6001),
    ]
    for name, got, want in checks:
        if got != want:
            failures.append(name + " 期望 " + str(want) + " 实得 " + str(got))
    want_alloc = {"m01": 601, "m02": 600, "m03": 600, "m04": 600}
    if shared["allocated"] != want_alloc:
        failures.append("尾差分摊不符")
    if not shared["conserved"]:
        failures.append("尾差守恒不成立")
    if report["issues"]:
        failures.append("正向用例不应有问题")
    return failures


def check_opening_facts(base: dict[str, Any]) -> list[str]:
    failures = []

    def visit_facts(fixture: dict[str, Any]) -> list[str | None]:
        report = recheck_route(fixture)
        return [r["opening_fact"] for r in report["segments"]
                if r["kind"] == "visit"]

    if visit_facts(base) != ["simulated", "simulated"]:
        failures.append("原始营业态应为模拟")

    confirmed = copy.deepcopy(base)
    confirmed["timeline"][1]["opening_status"] = "confirmed"
    confirmed["timeline"][1]["actual_opening"] = "09:00-17:00"
    if visit_facts(confirmed) != ["fact", "simulated"]:
        failures.append("确认态应为事实")

    verified = copy.deepcopy(base)
    verified["timeline"][1]["opening_status"] = "verified"
    if visit_facts(verified) != ["fact", "simulated"]:
        failures.append("核验态应为事实")

    missing = copy.deepcopy(base)
    missing["timeline"][1].pop("opening_status", None)
    if visit_facts(missing) != ["unknown", "simulated"]:
        failures.append("无状态应为未知")

    transport_fact = [r["opening_fact"] for r in recheck_route(base)["segments"]
                      if r["kind"] == "transport"]
    if any(f is not None for f in transport_fact):
        failures.append("交通段不应有营业态")
    return failures


def check_negative(base: dict[str, Any]) -> list[str]:
    failures = []

    def run(name: str, mutate: Callable[[dict[str, Any]], None],
            status: str, want: set[str]) -> None:
        fixture = copy.deepcopy(base)
        mutate(fixture)
        report = recheck_route(fixture)
        if report["status"] != status:
            failures.append(name + " 状态期望 " + status
                            + " 实得 " + report["status"])
        missing = want - codes(report)
        if missing:
            failures.append(name + " 漏码 " + str(sorted(missing)))

    def change_date(f: dict[str, Any]) -> None:
        f["room_date"] = "2026-12-14"
        f["valid_from"] = "2026-12-14T13:30:00+08:00"
        f["return_by"] = "2026-12-14T17:00:00+08:00"
        f["expected"]["returned_at"] = "2026-12-14T16:21:00+08:00"

    def wrong_minutes(f: dict[str, Any]) -> None:
        f["timeline"][0]["minutes"] = 19

    def broken_chain(f: dict[str, Any]) -> None:
        f["timeline"][1]["start"] = "13:50"

    def out_of_window(f: dict[str, Any]) -> None:
        f["timeline"][1]["start"] = "08:00"
        f["timeline"][1]["end"] = "09:00"

    def late_return(f: dict[str, Any]) -> None:
        f["timeline"][-1]["end"] = "17:30"
        f["timeline"][-1]["minutes"] = 97
        f["expected"]["returned_at"] = "2026-12-05T17:30:00+08:00"
        f["expected"]["transport_minutes"] = 135
        f["expected"]["total_minutes"] = 240

    def unknown_source(f: dict[str, Any]) -> None:
        f["timeline"][0]["source_ids"] = ["not-registered"]

    def changed_cost(f: dict[str, Any]) -> None:
        f["timeline"][0]["amount_cents"] = 300
        f["expected"]["personal_cost_cents"] = {
            k: 500 for k in f["expected"]["personal_cost_cents"]}

    def broken_alloc(f: dict[str, Any]) -> None:
        f["shared_cost_regression"]["allocated_cents"]["m01"] = 600

    run("换日期", change_date, "incomplete",
        {"WINDOW_DATE_MISMATCH", "WINDOW_BOUND_MISMATCH",
         "SEGMENT_WINDOW_MISMATCH"})
    run("分钟不符", wrong_minutes, "infeasible",
        {"SEGMENT_MINUTES_MISMATCH", "TOTAL_MINUTES_MISMATCH"})
    run("衔接断裂", broken_chain, "infeasible",
        {"SEGMENT_MINUTES_MISMATCH", "SEGMENT_GAP"})
    run("营业窗外", out_of_window, "infeasible", {"OPENING_VIOLATION"})
    run("超时返校", late_return, "incomplete", {"RETURN_AFTER_WINDOW"})
    run("来源未知", unknown_source, "infeasible", {"UNKNOWN_SOURCE"})
    run("费用不符", changed_cost, "infeasible", {"GROUP_COST_MISMATCH"})
    run("尾差破坏", broken_alloc, "infeasible", {"ALLOCATION_MISMATCH"})
    return failures


def main() -> int:
    base = load_fixture()
    groups = [
        ("正向复算", check_positive),
        ("营业三态", check_opening_facts),
        ("负向拦截", check_negative),
    ]
    total = 0
    for name, fn in groups:
        failures = fn(base)
        total += len(failures)
        print(name, "失败", len(failures))
        for item in failures:
            print("  ", item)
    report = recheck_route(base)
    print("复算状态:", report["status"], "问题数:", len(report["issues"]))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
