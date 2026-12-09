"""离线路线分段复算：只读数据包与时间线，核对分段分钟、费用、来源与营业窗。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

ERROR = "error"
INCOMPLETE = "incomplete"

FACTUAL_COST_STATUS = {"confirmed_free", "not_applicable"}
SIMULATED_TIME_STATUS = {"simulated"}
SIMULATED_COST_STATUS = {"simulated"}
FACTUAL_OPENING_STATUS = {"confirmed", "verified"}
SIMULATED_OPENING_STATUS = {"simulated", "regular_reference"}


def load_json(rel: str) -> Any:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def index_by_id(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {item["id"]: item for item in items}


def clock_to_minutes(text: str | None) -> int | None:
    if not text:
        return None
    parts = text.split(":")
    if len(parts) != 2:
        return None
    try:
        return int(parts[0]) * 60 + int(parts[1])
    except ValueError:
        return None


def minutes_between(start: str, end: str) -> int | None:
    a = clock_to_minutes(start)
    b = clock_to_minutes(end)
    if a is None or b is None or b < a:
        return None
    return b - a


def add_issue(issues: list[dict[str, str]], code: str,
              severity: str, detail: str) -> None:
    issues.append({"code": code, "severity": severity, "detail": detail})


def fact_status(record: dict[str, Any], actual_key: str, status_key: str,
                factual: set[str], simulated: set[str]) -> str:
    if record.get(actual_key) is not None:
        return "fact"
    state = record.get(status_key)
    if state in factual:
        return "fact"
    if state in simulated:
        return "simulated"
    return "unknown"


def check_segments(fixture: dict[str, Any], segments: dict[str, Any],
                   sources: dict[str, Any], poi: dict[str, Any],
                   issues: list[dict[str, str]]) -> list[dict[str, Any]]:
    rows = []
    for seg in fixture["timeline"]:
        sid = seg["id"]
        kind = seg["kind"]
        recomputed = minutes_between(seg["start"], seg["end"])
        if recomputed != seg["minutes"]:
            add_issue(issues, "SEGMENT_MINUTES_MISMATCH", ERROR,
                      sid + " 声明分钟与起止不符")
        known_sources = []
        for src in seg.get("source_ids", []):
            found = src in sources
            if not found:
                add_issue(issues, "UNKNOWN_SOURCE", ERROR,
                          sid + " 来源未登记: " + src)
            known_sources.append({
                "id": src,
                "known": found,
                "reuse_status": sources[src]["reuse_status"] if found else None,
            })
        opening_check = None
        opening_fact = None
        if kind == "visit":
            opening_fact = fact_status(seg, "actual_opening", "opening_status",
                                       FACTUAL_OPENING_STATUS,
                                       SIMULATED_OPENING_STATUS)
            place = poi.get(sid, {})
            demo = place.get("demonstration", {}).get("opening")
            if demo:
                opens = clock_to_minutes(demo["opens"])
                closes = clock_to_minutes(demo["closes"])
                cutoff = clock_to_minutes(demo.get("admission_cutoff"))
                begin = clock_to_minutes(seg["start"])
                finish = clock_to_minutes(seg["end"])
                inside = (begin >= opens and finish <= closes
                          and (cutoff is None or begin <= cutoff))
                opening_check = "in_window" if inside else "out_of_window"
                if not inside:
                    add_issue(issues, "OPENING_VIOLATION", ERROR,
                              sid + " 停留超出演示营业窗")
            else:
                opening_check = "unknown"
                add_issue(issues, "OPENING_UNKNOWN", INCOMPLETE,
                          sid + " 营业窗未录入")
        if kind == "transport":
            ref = segments.get(sid)
            if ref and (ref["from_id"] != seg["from_id"]
                        or ref["to_id"] != seg["to_id"]
                        or ref["mode"] != seg["mode"]):
                add_issue(issues, "SEGMENT_NODE_MISMATCH", ERROR,
                          sid + " 起终点或方式与数据包不符")
        rows.append({
            "id": sid,
            "kind": kind,
            "from_id": seg.get("from_id"),
            "to_id": seg.get("to_id"),
            "mode": seg.get("mode"),
            "start": seg["start"],
            "end": seg["end"],
            "minutes": seg["minutes"],
            "recomputed_minutes": recomputed,
            "amount_cents": seg["amount_cents"],
            "basis": seg["basis"],
            "time_status": seg.get("time_status"),
            "cost_status": seg.get("cost_status"),
            "opening_status": seg.get("opening_status"),
            "actual_duration_minutes": seg.get("actual_duration_minutes"),
            "actual_cost_cents": seg.get("actual_cost_cents"),
            "time_fact": fact_status(seg, "actual_duration_minutes", "time_status",
                                     set(), SIMULATED_TIME_STATUS),
            "cost_fact": fact_status(seg, "actual_cost_cents", "cost_status",
                                     FACTUAL_COST_STATUS, SIMULATED_COST_STATUS),
            "sources": known_sources,
            "opening_check": opening_check,
            "opening_fact": opening_fact,
        })
    return rows


def check_timeline(fixture: dict[str, Any], rows: list[dict[str, Any]],
                   issues: list[dict[str, str]]) -> dict[str, Any]:
    for left, right in zip(rows, rows[1:]):
        if left["end"] != right["start"]:
            add_issue(issues, "SEGMENT_GAP", ERROR,
                      left["id"] + " 与 " + right["id"] + " 时刻不衔接")
    if rows[0]["start"] != fixture["valid_from"][11:16]:
        add_issue(issues, "START_MISMATCH", ERROR,
                  "首段起点与有效起始不符")
    transport = sum(r["minutes"] for r in rows if r["kind"] == "transport")
    activity = sum(r["minutes"] for r in rows if r["kind"] == "visit")
    total = transport + activity
    expected = fixture["expected"]
    if (transport != expected["transport_minutes"]
            or activity != expected["activity_minutes"]
            or total != expected["total_minutes"]):
        add_issue(issues, "TOTAL_MINUTES_MISMATCH", ERROR,
                  "分段分钟合计与期望不符")
    returned = expected["returned_at"][11:16]
    if rows[-1]["end"] != returned:
        add_issue(issues, "RETURNED_AT_MISMATCH", ERROR,
                  "末段结束与期望返校时刻不符")
    slack = clock_to_minutes(fixture["return_by"][11:16]) - clock_to_minutes(returned)
    if slack < 0:
        add_issue(issues, "RETURN_AFTER_WINDOW", INCOMPLETE,
                  "返校时刻晚于要求时限")
    return {
        "transport_minutes": transport,
        "activity_minutes": activity,
        "total_minutes": total,
        "returned_at": expected["returned_at"],
        "slack_minutes": slack,
        "within_window": slack >= 0,
    }


def check_cost(fixture: dict[str, Any], rows: list[dict[str, Any]],
               issues: list[dict[str, str]]) -> dict[str, Any]:
    expected = fixture["expected"]
    personal = sum(r["amount_cents"] for r in rows if r["basis"] == "per_person")
    members = expected["budget_cap_cents"]
    group = personal * len(members)
    for value in expected["personal_cost_cents"].values():
        if value != personal:
            add_issue(issues, "PERSONAL_COST_MISMATCH", ERROR,
                      "逐人费用与期望不符")
            break
    if group != expected["group_cost_cents"]:
        add_issue(issues, "GROUP_COST_MISMATCH", ERROR,
                  "团队费用与期望不符")
    for mid, cap in members.items():
        if personal > cap:
            add_issue(issues, "BUDGET_EXCEEDED", ERROR,
                      mid + " 超出个人上限")
    return {
        "personal_cost_cents": personal,
        "group_cost_cents": group,
        "within_budget": all(personal <= cap for cap in members.values()),
    }


def check_shared_cost(fixture: dict[str, Any], routes: list[dict[str, Any]],
                      segments: dict[str, Any],
                      issues: list[dict[str, str]]) -> dict[str, Any]:
    reg = fixture["shared_cost_regression"]
    route = next(r for r in routes if r["id"] == reg["route_id"])
    base = sum(segments[i]["demonstration"]["fare_cents"]
               for i in route["segment_ids"]
               if i != reg["segment_id"]
               and segments[i]["demonstration"]["fare_basis"] == "per_person")
    total = reg["amount_cents"]
    members = sorted(reg["allocated_cents"])
    each = total // len(members)
    remainder = total % len(members)
    computed = {mid: each + (1 if idx < remainder else 0)
                for idx, mid in enumerate(members)}
    if computed != reg["allocated_cents"]:
        add_issue(issues, "ALLOCATION_MISMATCH", ERROR,
                  "尾差分摊与声明不符")
    personal = {mid: base + computed[mid] for mid in members}
    if personal != reg["route_personal_cost_cents"]:
        add_issue(issues, "ROUTE_PERSONAL_MISMATCH", ERROR,
                  "含分摊的逐人费用不符")
    group = sum(personal.values())
    if group != reg["route_group_cost_cents"]:
        add_issue(issues, "ROUTE_GROUP_MISMATCH", ERROR,
                  "含分摊的团队费用不符")
    conserved = (sum(computed.values()) == total
                 and base * len(members) + total == group)
    if not conserved:
        add_issue(issues, "SHARED_COST_NOT_CONSERVED", ERROR,
                  "尾差守恒不成立")
    return {
        "segment_id": reg["segment_id"],
        "base_cents": base,
        "total_cents": total,
        "remainder": remainder,
        "allocated": computed,
        "declared_allocated": reg["allocated_cents"],
        "personal": personal,
        "group_cents": group,
        "conserved": conserved,
    }


def check_window(fixture: dict[str, Any], data: dict[str, Any],
                 segments: dict[str, Any],
                 issues: list[dict[str, str]]) -> dict[str, Any]:
    if fixture["room_date"] != data["scenario_date"]:
        add_issue(issues, "WINDOW_DATE_MISMATCH", INCOMPLETE,
                  "房间日期与数据包模拟日不符")
    if (fixture["valid_from"] != data["start"]
            or fixture["return_by"] != data["return_by"]):
        add_issue(issues, "WINDOW_BOUND_MISMATCH", INCOMPLETE,
                  "有效起止与数据包不符")
    for seg in fixture["timeline"]:
        if seg["kind"] != "transport":
            continue
        demo = segments[seg["id"]]["demonstration"]
        if (demo["valid_from"] != fixture["valid_from"]
                or demo["valid_until"] != fixture["return_by"]):
            add_issue(issues, "SEGMENT_WINDOW_MISMATCH", INCOMPLETE,
                      seg["id"] + " 演示窗与有效期不符")
    return {
        "room_date": fixture["room_date"],
        "scenario_date": data["scenario_date"],
        "valid_from": fixture["valid_from"],
        "return_by": fixture["return_by"],
    }


def recheck_route(fixture: dict[str, Any]) -> dict[str, Any]:
    data = load_json("data/demo_routes.json")
    travel = load_json("data/travel_times.json")
    poi_data = load_json("data/poi.json")
    source_data = load_json("data/sources.json")
    segments = index_by_id(travel["segments"])
    poi = index_by_id(poi_data["pois"])
    sources = index_by_id(source_data["sources"])
    issues: list[dict[str, str]] = []
    rows = check_segments(fixture, segments, sources, poi, issues)
    timeline = check_timeline(fixture, rows, issues)
    cost = check_cost(fixture, rows, issues)
    shared = check_shared_cost(fixture, data["routes"], segments, issues)
    window = check_window(fixture, data, segments, issues)
    errors = [i for i in issues if i["severity"] == ERROR]
    waiting = [i for i in issues if i["severity"] == INCOMPLETE]
    status = "infeasible" if errors else ("incomplete" if waiting else "feasible")
    return {
        "fixture_version": fixture["fixture_version"],
        "route_id": fixture["route_id"],
        "data_version": fixture["data_version"],
        "room_date": fixture["room_date"],
        "status": status,
        "segments": rows,
        "timeline": timeline,
        "cost": cost,
        "shared_cost": shared,
        "window": window,
        "issues": issues,
    }


def main() -> int:
    path = (Path(sys.argv[1]) if len(sys.argv) > 1
            else ROOT / "fixtures/week5-route-demo.json")
    fixture = json.loads(path.read_text(encoding="utf-8"))
    report = recheck_route(fixture)
    print("路线", report["route_id"], "版本", report["fixture_version"],
          "状态", report["status"])
    for row in report["segments"]:
        print(" ", row["id"], row["kind"], row["start"] + "-" + row["end"],
              str(row["minutes"]) + "分", str(row["amount_cents"]) + "分",
              "时间=" + row["time_fact"], "费用=" + row["cost_fact"],
              "营业=" + (row["opening_fact"] or "-"))
    t = report["timeline"]
    print("合计", t["transport_minutes"], "+", t["activity_minutes"],
          "=", t["total_minutes"], "分，余量", t["slack_minutes"], "分")
    c = report["cost"]
    print("费用", c["personal_cost_cents"], "x4 =", c["group_cost_cents"])
    s = report["shared_cost"]
    print("尾差", str(s["total_cents"]) + " ->", s["allocated"],
          "守恒", s["conserved"])
    print("问题", len(report["issues"]))
    for issue in report["issues"]:
        print(" ", issue["severity"], issue["code"], issue["detail"])
    return 1 if any(i["severity"] == ERROR for i in report["issues"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
