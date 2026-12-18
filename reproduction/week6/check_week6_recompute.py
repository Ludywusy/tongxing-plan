"""第六周行程变更独立复算：用本地数据包与本地算法核对 A 侧快照。"""

from __future__ import annotations

import copy
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from algorithm.conflict_detector import detect_resolved
from algorithm.route_recheck import (
    FACTUAL_COST_STATUS,
    FACTUAL_OPENING_STATUS,
    SIMULATED_COST_STATUS,
    SIMULATED_OPENING_STATUS,
    SIMULATED_TIME_STATUS,
    fact_status,
)
from core.change_impact import analyze_rain

CASES = "fixtures/week6-change-cases.json"
SNAPSHOTS = "fixtures/week6-change-previews.json"
DEMO = "fixtures/demo-trip.json"
TRAVEL = "data/travel_times.json"
ROUTES = "data/demo_routes.json"
OUT = "reproduction/week6/week6-recompute.json"
VERSION = "week6-recompute-1.0"

WINDOW_START = "2026-12-05T13:30:00+08:00"
WINDOW_END = "2026-12-05T17:00:00+08:00"
RETURN_OK = "2026-12-05T16:12:00+08:00"
RETURN_LATE = "2026-12-05T17:01:00+08:00"
RETURN_BASE = "2026-12-05T16:21:00+08:00"
MEMBERS = ["m01", "m02", "m03", "m04"]

HIT_E01 = ("w2-3730d66a-n02",)
UNCHANGED_E01 = (
    "w2-3730d66a-n01",
    "w2-3730d66a-n03",
    "w2-3730d66a-n04",
    "w2-3730d66a-n05",
)
R04_SEGMENTS = ["t06b", "t10a", "t03a"]
CHAIN = [("t06b", 27, 0), ("t10a", 28, 200), ("t03a", 30, 300)]
BRIDGE_NODE = "w2-3730d66a-n04-wait-v2"
ARRIVE_BRIDGE = "15:10"
WAIT_MINUTES = 7
COST_BEFORE = 2000
COST_AFTER = 1000
TEAM_BEFORE = 8000
TEAM_AFTER = 4000
DELAYS = [(10, "16:31", True), (39, "17:00", True), (40, "17:01", False)]
BUDGET_CASES = [(2000, 2000, 0), (1999, 2000, 4)]
FORWARD_PAIR = ("poi-library-east", "poi-zhongshan")


def load_json(rel: str) -> Any:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def minutes_between(start: str, end: str) -> int:
    a = datetime.fromisoformat(start)
    b = datetime.fromisoformat(end)
    return int((b - a).total_seconds() // 60)


def clock(text: str) -> str:
    return datetime.fromisoformat(text).strftime("%H:%M")


def local_fixture(cap: int) -> dict[str, Any]:
    fixture = copy.deepcopy(load_json(DEMO))
    for member in fixture["members"]:
        member["budget_cap"] = cap
        member["allowed_transport"] = ["metro", "bus", "taxi", "walk", "bicycle"]
        member["available_windows"] = [
            {
                "start": WINDOW_START,
                "end": WINDOW_END,
            }
        ]
    return fixture


def make_trip(nodes: list, cost: int, end: str) -> dict[str, Any]:
    return {
        "window": {"start": WINDOW_START, "end": end},
        "cost_per_member": {m: cost for m in MEMBERS},
        "nodes": copy.deepcopy(nodes),
    }


def segment_index() -> dict[str, dict[str, Any]]:
    data = load_json(TRAVEL)
    return {
        s["id"]: {
            "from_id": s["from_id"],
            "to_id": s["to_id"],
            "mode": s["mode"],
            "minutes": s["demonstration"]["minutes"],
            "fare": s["demonstration"]["fare_cents"],
        }
        for s in data["segments"]
    }


def check_hits(cases: dict, snapshots: dict, fixture: dict) -> tuple[list, list]:
    active = snapshots["before"]["active_plan"]
    itinerary = {
        "nodes": active["nodes"],
        "window": active["window"],
        "cost_per_member": active["cost_per_member"],
    }
    failures = []
    rows = []
    e01 = cases["cases"]["feasible"]["request"]["rain_event"]
    e02 = cases["cases"]["boundary"]["request"]["event"]
    r01 = analyze_rain(itinerary, e01, fixture)
    r02 = analyze_rain(itinerary, e02, fixture)
    if r01.affected_node_ids != HIT_E01:
        failures.append("E01 命中节点不符：" + str(r01.affected_node_ids))
    if r01.unchanged_node_ids != UNCHANGED_E01:
        failures.append("E01 未变节点不符：" + str(r01.unchanged_node_ids))
    if r02.affected_node_ids:
        failures.append("E02 不应有命中：" + str(r02.affected_node_ids))
    if len(r01.unchanged_node_ids) != len(active["nodes"]) - 1:
        failures.append("E01 命中数与原计划节点数不一致")
    rows.append({
        "case_id": "E01",
        "label": "雨窗与户外活动正时长交集",
        "affected": list(r01.affected_node_ids),
        "unchanged": list(r01.unchanged_node_ids),
        "reason": r01.reason,
    })
    rows.append({
        "case_id": "E02",
        "label": "雨窗与活动仅端点相接",
        "affected": list(r02.affected_node_ids),
        "unchanged": list(r02.unchanged_node_ids),
        "reason": r02.reason,
    })
    return failures, rows


def check_chain(snapshots: dict, segs: dict) -> tuple[list, list]:
    failures = []
    rows = []
    rep = snapshots["feasible"]["body"]["preview"]["replacement"]
    timeline = rep["route"]["timeline"]
    transit = [t for t in timeline if t["kind"] == "transit"]
    actual_ids = [t["segment_id"] for t in transit]
    if actual_ids != R04_SEGMENTS:
        failures.append("替代段序不符：" + str(actual_ids))
    routes = load_json(ROUTES)
    r04 = next(r for r in routes["routes"] if r["id"] == "r04")
    if r04["segment_ids"] != R04_SEGMENTS:
        failures.append("本地 r04 段序不符：" + str(r04["segment_ids"]))
    for item, want in zip(transit, CHAIN):
        sid, minutes, fare = want
        got = segs.get(sid)
        if got is None:
            failures.append("数据包缺少路段 " + sid)
            continue
        if (item["duration_minutes"], item["amount_cents"]) != (minutes, fare):
            failures.append("快照分钟或费用与数据包不符 " + sid)
        if (got["from_id"], got["to_id"]) != (item["from_id"], item["to_id"]):
            failures.append("路段起终点不符 " + sid)
        if got["minutes"] != minutes or got["fare"] != fare:
            failures.append("数据包分钟或费用不符 " + sid)
        rows.append({
            "segment_id": sid,
            "from_id": got["from_id"],
            "to_id": got["to_id"],
            "mode": got["mode"],
            "minutes": got["minutes"],
            "fare": got["fare"],
        })
    for left, right in zip(timeline, timeline[1:]):
        if left["end"] != right["start"]:
            failures.append("时间链不连续：" + str(left["node_id"]))
    waits = [t for t in timeline if t["kind"] == "wait"]
    if len(waits) != 1 or waits[0]["duration_minutes"] != WAIT_MINUTES:
        failures.append("等候段不是唯一的 7 分钟")
    elif clock(waits[0]["start"]) != ARRIVE_BRIDGE:
        failures.append("到桥时刻不是 15:10")
    if timeline[-1]["end"] != RETURN_OK:
        failures.append("返校时刻不是 16:12：" + str(timeline[-1]["end"]))
    nodes = rep["nodes"]
    wait_node = next(n for n in nodes if n["node_id"] == BRIDGE_NODE)
    if minutes_between(wait_node["start"], wait_node["end"]) != WAIT_MINUTES:
        failures.append("替代节点等候时长不符")
    return failures, rows


def check_recheck(snapshots: dict, fixture: dict) -> tuple[list, list]:
    failures = []
    rows = []
    rep = snapshots["feasible"]["body"]["preview"]["replacement"]
    nodes = rep["nodes"]
    ok = detect_resolved(fixture, make_trip(nodes, COST_AFTER, RETURN_OK))
    late = detect_resolved(fixture, make_trip(nodes, COST_AFTER, RETURN_LATE))
    ok_rules = [x["rule_id"] for x in ok["reasons"]]
    late_rules = [x["rule_id"] for x in late["reasons"]]
    if ok["status"] != "feasible" or ok_rules:
        failures.append("替代后整程复检不是可行：" + str(ok["status"]))
    if late["status"] != "infeasible" or late_rules != ["R-TIME-01"]:
        failures.append("17:01 顺延未按时间窗拦下：" + str(late_rules))
    for label, result, want in [("E01 复检", ok, "feasible"), ("E05 越界", late, "infeasible")]:
        rows.append({
            "label": label,
            "status": result["status"],
            "rules": [x["rule_id"] for x in result["reasons"]],
            "expected": want,
            "missing": len(result["missing_fields"]),
        })
    return failures, rows


def check_budget(fixture: dict, snapshots: dict) -> tuple[list, list]:
    failures = []
    rows = []
    rep = snapshots["feasible"]["body"]["preview"]["replacement"]
    nodes = rep["nodes"]
    for cap, cost, want in BUDGET_CASES:
        local = copy.deepcopy(fixture)
        for member in local["members"]:
            member["budget_cap"] = cap
        result = detect_resolved(local, make_trip(nodes, cost, RETURN_OK))
        rules = [x["rule_id"] for x in result["reasons"]]
        count = rules.count("R-BUD-01")
        if count != want:
            failures.append("预算边界 " + str(cap) + " 的违反条数不符：" + str(count))
        rows.append({
            "cap": cap,
            "cost": cost,
            "status": result["status"],
            "budget_violations": count,
            "expected": want,
        })
    return failures, rows


def check_delays() -> tuple[list, list]:
    failures = []
    rows = []
    base = datetime.fromisoformat(RETURN_BASE)
    for delay, want, allowed in DELAYS:
        got = (base + timedelta(minutes=delay)).strftime("%H:%M")
        if got != want:
            failures.append("延误 " + str(delay) + " 分返校时刻算错：" + got)
        over = minutes_between(WINDOW_START, WINDOW_END)
        span = minutes_between(WINDOW_START, RETURN_BASE) + delay
        if (span <= over) != allowed:
            failures.append("延误 " + str(delay) + " 分的越界判定不符")
        rows.append({
            "delay": delay,
            "return_at": got,
            "expected": want,
            "within_window": allowed,
        })
    return failures, rows


def check_forward_segment(segs: dict) -> tuple[list, list]:
    failures = []
    rows = []
    forward = [
        sid for sid, s in segs.items()
        if (s["from_id"], s["to_id"]) == FORWARD_PAIR
    ]
    backward = [
        sid for sid, s in segs.items()
        if (s["from_id"], s["to_id"]) == FORWARD_PAIR[::-1]
    ]
    if forward != ["t10a"]:
        failures.append("正向段不是唯一的 t10a：" + str(forward))
    if backward != ["t10b"]:
        failures.append("反向段不是唯一的 t10b：" + str(backward))
    reduced = {k: v for k, v in segs.items() if k != "t10a"}
    left = [
        sid for sid, s in reduced.items()
        if (s["from_id"], s["to_id"]) == FORWARD_PAIR
    ]
    if left:
        failures.append("移除 t10a 后仍有正向段：" + str(left))
    rows.append({
        "pair": list(FORWARD_PAIR),
        "forward": forward,
        "backward": backward,
        "after_removing_t10a": left,
    })
    return failures, rows


def check_expectations(cases: dict, snapshots: dict) -> tuple[list, list]:
    failures = []
    rows = []
    expected = cases["cases"]["feasible"]["expected"]
    preview = snapshots["feasible"]["body"]["preview"]
    rep = preview["replacement"]
    if expected["segment_ids"] != R04_SEGMENTS:
        failures.append("验收预期的段序与本地 r04 不符")
    if expected["wait_minutes"] != WAIT_MINUTES:
        failures.append("验收预期的等候分钟不符")
    if expected["return_at"] != RETURN_OK:
        failures.append("验收预期的返校时刻不符")
    if expected["team_cost"] != TEAM_AFTER:
        failures.append("验收预期的全组费用不符")
    if rep["team_cost"] != TEAM_AFTER:
        failures.append("快照全组费用与验收预期不符")
    if rep["cost_per_member"] != {m: COST_AFTER for m in MEMBERS}:
        failures.append("快照逐人费用不是每人 1000 分")
    if rep["delta_team_cost"] != TEAM_AFTER - TEAM_BEFORE:
        failures.append("快照全组费用增量不符")
    if rep["delta_per_member"] != {m: COST_AFTER - COST_BEFORE for m in MEMBERS}:
        failures.append("快照逐人费用增量不符")
    if rep["replaces"] != HIT_E01[0]:
        failures.append("替代节点未对应唯一命中节点")
    if preview["affected_node_ids"] != list(HIT_E01):
        failures.append("快照命中节点与本地复算不符")
    if preview["unchanged_node_ids"] != [x for x in UNCHANGED_E01 if x in (
        "w2-3730d66a-n04", "w2-3730d66a-n05")]:
        failures.append("快照保留节点不符")
    infeasible = snapshots["infeasible"]["body"]["preview"]
    if infeasible["reason_code"] != cases["cases"]["infeasible"]["expected"]["reason_code"]:
        failures.append("不可行响应的原因码与验收预期不符")
    if infeasible["can_apply"] or infeasible["replacement"] is not None:
        failures.append("不可行响应不应给出可应用替代")
    if snapshots["inactive"]["status"] != cases["cases"]["inactive"]["expected"]["http_status"]:
        failures.append("失效响应的状态码与验收预期不符")
    rows.append({
        "case_id": "cases-vs-snapshot",
        "segment_ids": expected["segment_ids"],
        "wait_minutes": expected["wait_minutes"],
        "return_at": expected["return_at"],
        "team_cost": expected["team_cost"],
        "snapshot_team_cost": rep["team_cost"],
    })
    return failures, rows


def fact_rows(snapshots: dict) -> list:
    rep = snapshots["feasible"]["body"]["preview"]["replacement"]
    rows = []
    for item in rep["route"]["timeline"]:
        rows.append({
            "kind": item["kind"],
            "segment_id": item.get("segment_id"),
            "minutes": item["duration_minutes"],
            "time_state": fact_status(
                item, "actual_duration_minutes", "actual_duration_status",
                set(), SIMULATED_TIME_STATUS),
            "cost_state": fact_status(
                item, "actual_cost_cents", "actual_cost_status",
                FACTUAL_COST_STATUS, SIMULATED_COST_STATUS),
            "opening_state": fact_status(
                item, "actual_opening", "opening_status",
                FACTUAL_OPENING_STATUS, SIMULATED_OPENING_STATUS),
        })
    return rows


def main() -> int:
    cases = load_json(CASES)
    snapshots = load_json(SNAPSHOTS)
    fixture = local_fixture(COST_BEFORE)
    segs = segment_index()
    failures = []
    f1, hit_rows = check_hits(cases, snapshots, fixture)
    f2, chain_rows = check_chain(snapshots, segs)
    f3, recheck_rows = check_recheck(snapshots, fixture)
    f4, budget_rows = check_budget(fixture, snapshots)
    f5, delay_rows = check_delays()
    f6, forward_rows = check_forward_segment(segs)
    f7, expected_rows = check_expectations(cases, snapshots)
    failures.extend(f1)
    failures.extend(f2)
    failures.extend(f3)
    failures.extend(f4)
    failures.extend(f5)
    failures.extend(f6)
    failures.extend(f7)
    states = fact_rows(snapshots)
    print("命中判定", len(hit_rows), "段链", len(chain_rows),
        "整程复检", len(recheck_rows), "预算边界", len(budget_rows))
    print("延误边界", len(delay_rows), "方向段", len(forward_rows),
        "预期对照", len(expected_rows), "三态登记", len(states))
    for row in chain_rows:
        print("  ", row["segment_id"], row["from_id"], "->", row["to_id"],
            row["mode"], row["minutes"], "分", row["fare"], "分")
    for row in delay_rows:
        print("  延误", row["delay"], "->", row["return_at"],
            "窗内" if row["within_window"] else "越界")
    for row in states:
        print("  三态", row["kind"], row["segment_id"], row["minutes"],
            row["time_state"], row["cost_state"], row["opening_state"])
    print("失败项", len(failures))
    for item in failures:
        print("  " + item)
    if failures:
        return 1
    payload = {
        "version": VERSION,
        "room_date": "2026-12-05",
        "window_start": WINDOW_START,
        "window_end": WINDOW_END,
        "hits": hit_rows,
        "segment_chain": chain_rows,
        "rechecks": recheck_rows,
        "budget_boundaries": budget_rows,
        "delays": delay_rows,
        "forward_segments": forward_rows,
        "expectations": expected_rows,
        "three_states": states,
        "note": "复算使用本地数据包与本地算法，快照仅作核对输入。",
    }
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2)
    (ROOT / OUT).write_text(text + "\n", encoding="utf-8", newline="\n")
    print("已写", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
