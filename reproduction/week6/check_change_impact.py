"""展开降雨变更节点，核对事实、模拟、未知三态与有效时窗。"""

from __future__ import annotations

import copy
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from algorithm.conflict_detector import trip_from_candidate
from algorithm.route_recheck import (
    FACTUAL_COST_STATUS,
    FACTUAL_OPENING_STATUS,
    SIMULATED_COST_STATUS,
    SIMULATED_OPENING_STATUS,
    SIMULATED_TIME_STATUS,
    fact_status,
    recheck_route,
)
from core.change_impact import analyze_rain

TRIP = "fixtures/demo-trip.json"
ROUTE = "fixtures/week5-route-demo.json"
MAP = "reproduction/week6/node-route-map.json"
TRAVEL = "data/travel_times.json"
OUT = "reproduction/week6/change-impact-nodes.json"
VERSION = "change-impact-nodes-1.0"
VALID_DATE = "2026-12-05"
DEMO_DATE = "2026-11-21"
BASE_ID = "c02"
TARGET_ID = "c02-n02"
NEW_ID = "c02-n02-r1"
BRIDGE_TIMELINE = ["t04a", "poi-lanzhou-museum", "t05a", "poi-library-east", "t06a"]
BRIDGE_SEGMENTS = ["t04a", "t05a", "t06a"]
BRIDGE_ALLOCATED = {"m01": 601, "m02": 600, "m03": 600, "m04": 600}
WINDOW_RULE = (
    "数据包有效窗只覆盖 2026-12-05；降雨演示夹具日期是 2026-11-21，"
    "不落在该有效窗内，节点时间和营业状态按模拟处理，实测值缺失标为未知；"
    "局部重排接分段复算时须换到同一有效窗下的路段与营业状态。"
)

CASES = [
    ("C01", "室内替代通过整程复检", "base", (TARGET_ID,),
        "已通过整程硬约束复检", "feasible", 4, None),
    ("C02", "雨窗不与户外活动重叠", "no_overlap", (),
        "当前行程不变", None, 0, None),
    ("C03", "两个户外活动命中", "two_outdoor", (TARGET_ID, "c02-n03"),
        "没有可覆盖受影响节点", None, 0, None),
    ("C04", "缺少替代", "no_replacement", (TARGET_ID,),
        "没有可覆盖受影响节点", None, 0, None),
    ("C05", "替代不是室内", "not_indoor", (TARGET_ID,),
        "必须是具有独立 ID 的室内活动", None, 0, None),
    ("C06", "替代 ID 重复", "duplicate_id", (TARGET_ID,),
        "必须是具有独立 ID 的室内活动", None, 0, None),
    ("C07", "替代费用超预算", "over_budget", (TARGET_ID,),
        "未通过整程硬约束复检", "infeasible", 0, None),
    ("C08", "替代与其他节点冲突", "time_conflict", (TARGET_ID,),
        "替代与其他节点时间冲突", None, 0, None),
    ("C09", "替代时间格式不合法", "bad_time", (TARGET_ID,),
        "时间格式或顺序不合法", None, 0, None),
    ("C10", "来源不是模拟", "source_observed", (),
        "", None, 0, "simulated rain event"),
    ("C11", "事件类型不是降雨", "type_snow", (),
        "", None, 0, "simulated rain event"),
]


def load_json(rel: str) -> Any:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def make_inputs(variant: str):
    fixture = load_json(TRIP)
    candidate = next(c for c in fixture["candidates"]
        if c["candidate_id"] == BASE_ID)
    itinerary = trip_from_candidate(candidate)
    rain = copy.deepcopy(fixture["rain_event"])
    replacement = copy.deepcopy(fixture["rain_replacement"])
    if variant == "no_overlap":
        rain["window"] = {"start": "2026-11-21T16:30:00+08:00",
            "end": "2026-11-21T17:00:00+08:00"}
    elif variant == "two_outdoor":
        for node in itinerary["nodes"]:
            if node["node_id"] == "c02-n03":
                node["indoor"] = False
        rain["window"] = {"start": "2026-11-21T14:30:00+08:00",
            "end": "2026-11-21T15:30:00+08:00"}
    elif variant == "no_replacement":
        replacement = None
    elif variant == "not_indoor":
        replacement["node"]["indoor"] = False
    elif variant == "duplicate_id":
        replacement["node"]["node_id"] = "c02-n03"
    elif variant == "over_budget":
        replacement["cost_per_member"] = {
            key: 20000 for key in replacement["cost_per_member"]
        }
    elif variant == "time_conflict":
        replacement["node"]["end"] = "2026-11-21T15:30:00+08:00"
    elif variant == "bad_time":
        replacement["node"]["start"] = "2026-11-21 14:00"
    elif variant == "source_observed":
        rain["source"]["type"] = "observed"
    elif variant == "type_snow":
        rain["type"] = "snow"
    return fixture, itinerary, rain, replacement


def impact_row(fixture: dict, itinerary: dict, rain: dict,
    replacement: dict | None) -> dict[str, Any]:
    try:
        out = analyze_rain(itinerary, rain, fixture, replacement)
    except ValueError as exc:
        return {"error": str(exc), "affected": (), "unchanged": (),
            "reason": "", "status": None, "rules": [], "node_ids": []}
    checked = out.rule_result
    updated = out.itinerary
    return {
        "error": None,
        "affected": tuple(out.affected_node_ids),
        "unchanged": tuple(out.unchanged_node_ids),
        "reason": out.reason,
        "status": None if checked is None else checked["status"],
        "rules": [] if checked is None else [x["rule_id"] for x in checked["reasons"]],
        "node_ids": [] if updated is None else [n["node_id"] for n in updated["nodes"]],
    }


def check_impact_examples():
    failures = []
    rows = []
    for cid, label, variant, affected, keyword, status, count, error_word in CASES:
        fixture, itinerary, rain, replacement = make_inputs(variant)
        got = impact_row(fixture, itinerary, rain, replacement)
        if got["affected"] != affected:
            failures.append(cid + " 受影响节点不符：" + str(got["affected"]))
        if error_word is None and got["error"] is not None:
            failures.append(cid + " 意外抛错：" + got["error"])
        if error_word is not None and error_word not in (got["error"] or ""):
            failures.append(cid + " 未按预期拦截来源或事件类型")
        if keyword and keyword not in got["reason"]:
            failures.append(cid + " 原因关键词缺失：" + got["reason"])
        if got["status"] != status:
            failures.append(cid + " 复检状态不符：" + str(got["status"]))
        if len(got["node_ids"]) != count:
            failures.append(cid + " 展开节点数不符：" + str(len(got["node_ids"])))
        if variant == "base" and NEW_ID not in got["node_ids"]:
            failures.append(cid + " 新节点 ID 未进入展开结果")
        if variant == "over_budget" and got["rules"] != ["R-BUD-01"] * 4:
            failures.append(cid + " 预算违反条数不符：" + str(got["rules"]))
        rows.append({
            "case_id": cid,
            "label": label,
            "variant": variant,
            "affected": list(got["affected"]),
            "unchanged": list(got["unchanged"]),
            "reason": got["reason"],
            "status": got["status"],
            "rules": got["rules"],
            "node_ids": got["node_ids"],
            "error": got["error"],
        })
    return failures, rows


def clock(text: str) -> str:
    return datetime.fromisoformat(text).strftime("%H:%M")


def minutes_between(start: str, end: str) -> int:
    a = datetime.fromisoformat(start)
    b = datetime.fromisoformat(end)
    return int((b - a).total_seconds() // 60)


def entry_from_node(node: dict) -> dict[str, Any]:
    activity = node["kind"] == "activity"
    return {
        "id": node["node_id"],
        "kind": "visit" if activity else "transport",
        "start": clock(node["start"]),
        "end": clock(node["end"]),
        "minutes": minutes_between(node["start"], node["end"]),
        "time_status": "simulated",
        "cost_status": "confirmed_free" if activity else "simulated",
        "actual_duration_minutes": None,
        "actual_cost_cents": None,
        "opening_status": "simulated" if activity else None,
        "source_ids": ["demo-model"],
    }


def valid_window() -> tuple[str, str, list[str]]:
    travel = load_json(TRAVEL)
    starts = [x["demonstration"]["valid_from"] for x in travel["segments"]]
    ends = [x["demonstration"]["valid_until"] for x in travel["segments"]]
    dates = sorted({text[:10] for text in starts + ends})
    return starts[0], ends[0], dates


def expand_nodes(nodes: list[dict], valid_from: str,
    valid_until: str) -> list[dict[str, Any]]:
    rows = []
    previous = None
    for node in nodes:
        entry = entry_from_node(node)
        activity = node["kind"] == "activity"
        rows.append({
            "node_id": node["node_id"],
            "depends_on": previous,
            "kind": entry["kind"],
            "start": entry["start"],
            "end": entry["end"],
            "minutes": entry["minutes"],
            "indoor": node.get("indoor"),
            "place_tag": node.get("place_tag"),
            "transport": node.get("transport"),
            "time_state": fact_status(entry, "actual_duration_minutes",
                "time_status", set(), SIMULATED_TIME_STATUS),
            "cost_state": fact_status(entry, "actual_cost_cents",
                "cost_status", FACTUAL_COST_STATUS,
                SIMULATED_COST_STATUS),
            "opening_state": (fact_status(entry, "actual_opening", "opening_status",
                FACTUAL_OPENING_STATUS,
                SIMULATED_OPENING_STATUS)
                if activity else None),
            "valid_from": valid_from,
            "valid_until": valid_until,
            "in_valid_window": DEMO_DATE == VALID_DATE,
        })
        previous = node["node_id"]
    return rows


def check_expansion(rows: list[dict], dates: list[str]) -> list[str]:
    failures = []
    expected_ids = ["c02-n01", NEW_ID, "c02-n03", "c02-n04"]
    expected_dep = [None, "c02-n01", NEW_ID, "c02-n03"]
    expected_minutes = [30, 60, 90, 30]
    if dates != [VALID_DATE]:
        failures.append("有效窗日期集合不符：" + str(dates))
    if [r["node_id"] for r in rows] != expected_ids:
        failures.append("展开节点顺序不符：" + str([r["node_id"] for r in rows]))
    if [r["depends_on"] for r in rows] != expected_dep:
        failures.append("节点依赖链不符：" + str([r["depends_on"] for r in rows]))
    if [r["minutes"] for r in rows] != expected_minutes:
        failures.append("节点分钟不符：" + str([r["minutes"] for r in rows]))
    if [r["time_state"] for r in rows] != ["simulated"] * 4:
        failures.append("时间三态不符：" + str([r["time_state"] for r in rows]))
    costs = [r["cost_state"] for r in rows]
    if costs != ["simulated", "fact", "fact", "simulated"]:
        failures.append("费用三态不符：" + str(costs))
    openings = [r["opening_state"] for r in rows]
    if openings != [None, "simulated", "simulated", None]:
        failures.append("营业三态不符：" + str(openings))
    if any(r["in_valid_window"] for r in rows):
        failures.append("演示日期不应落在数据包有效窗内")
    indoors = [r["indoor"] for r in rows]
    if indoors != [None, True, True, None]:
        failures.append("室内标记不符：" + str(indoors))
    return failures


def check_bridge() -> tuple[list[str], dict[str, Any]]:
    failures = []
    report = recheck_route(load_json(ROUTE))
    if report["status"] != "feasible":
        failures.append("整程复检入口状态不符：" + report["status"])
    if report["issues"]:
        failures.append("整程复检存在未解决问题：" + str(len(report["issues"])))
    if not report["shared_cost"]["conserved"]:
        failures.append("尾差不守恒")
    if report["shared_cost"]["allocated"] != BRIDGE_ALLOCATED:
        failures.append("尾差分配不符：" + str(report["shared_cost"]["allocated"]))
    if report["window"]["room_date"] != VALID_DATE:
        failures.append("复检房间日期不符：" + str(report["window"]["room_date"]))
    openings = [x["opening_fact"] for x in report["segments"]]
    if openings != [None, "simulated", None, "simulated", None]:
        failures.append("复检营业三态不符：" + str(openings))
    mp = load_json(MAP)
    timeline = [x["entry_id"] for x in mp["timeline"]]
    if timeline != BRIDGE_TIMELINE:
        failures.append("映射表时间线不符：" + str(timeline))
    segments = [x["segment_ids"] for x in mp["routes"]
        if x["route_id"] == "r02"]
    if segments != [BRIDGE_SEGMENTS]:
        failures.append("映射表 r02 段序不符：" + str(segments))
    summary = {
        "status": report["status"],
        "issues": len(report["issues"]),
        "conserved": report["shared_cost"]["conserved"],
        "allocated": report["shared_cost"]["allocated"],
        "room_date": report["window"]["room_date"],
        "opening_facts": openings,
        "timeline": timeline,
        "r02_segments": BRIDGE_SEGMENTS,
    }
    return failures, summary


def main() -> int:
    failures, rows = check_impact_examples()
    fixture, itinerary, rain, replacement = make_inputs("base")
    out = analyze_rain(itinerary, rain, fixture, replacement)
    valid_from, valid_until, dates = valid_window()
    nodes = expand_nodes(out.itinerary["nodes"], valid_from, valid_until)
    failures.extend(check_expansion(nodes, dates))
    bridge_failures, bridge = check_bridge()
    failures.extend(bridge_failures)
    print("变更用例", len(rows))
    for row in rows:
        print(" ", row["case_id"], row["label"],
            "命中=" + (",".join(row["affected"]) or "无"),
            "复检=" + str(row["status"] or "-"),
            "节点=" + str(len(row["node_ids"])))
    print("展开节点", len(nodes))
    for row in nodes:
        print(" ", row["node_id"], row["kind"],
            row["start"] + "-" + row["end"],
            str(row["minutes"]) + "分",
            "时间=" + row["time_state"],
            "费用=" + row["cost_state"],
            "营业=" + str(row["opening_state"] or "-"),
            "依赖=" + str(row["depends_on"] or "-"))
    print("有效窗", valid_from, valid_until, ",".join(dates))
    print("整程复检", bridge["status"], "问题", bridge["issues"],
        "尾差守恒", bridge["conserved"])
    print("失败项", len(failures))
    for item in failures:
        print(" ", item)
    if failures:
        return 1
    payload = {
        "version": VERSION,
        "demo_date": DEMO_DATE,
        "valid_date": VALID_DATE,
        "valid_from": valid_from,
        "valid_until": valid_until,
        "window_rule": WINDOW_RULE,
        "cases": rows,
        "nodes": nodes,
        "bridge": bridge,
        "note": "变更来源为模拟降雨；节点时间与营业按模拟标注，实测值缺失标为未知。",
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    (ROOT / OUT).write_text(text + "\n", encoding="utf-8")
    print("已写", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
