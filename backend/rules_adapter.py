"""把房间偏好接到硬约束检测器与第三周演示候选。"""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from math import floor
from zoneinfo import ZoneInfo

from algorithm.conflict_detector import common_windows, detect_resolved, parse_time
from core.transport_codes import normalize_transports
from scripts.validate_poi_data import load_package, validate


class PlanningUnavailable(Exception):
    """演示数据包不可读或未通过质检。"""


@dataclass(frozen=True)
class CandidatePool:
    package: dict
    transport_codes: dict
    dataset_version: str
    digest: str
    planner_version: str = "d-demo-routes-1"


def load_candidate_pool() -> CandidatePool:
    try:
        package, transport_codes = load_package()
        payload = json.dumps([package, transport_codes], sort_keys=True, ensure_ascii=False, allow_nan=False)
        return CandidatePool(
            package=package,
            transport_codes=transport_codes,
            dataset_version=package["demo_routes"]["data_version"],
            digest=hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PlanningUnavailable from exc


def project_members(members: list[dict]) -> list[dict]:
    """将房间成员与偏好投影到 `fixture['members']`，仅纳入已提交成员。"""
    return [
        {**member["preferences"], "member_id": member["member_id"],
         "display_name": member["display_name"]}
        for member in members
        if member["preferences"] is not None
    ]


def summarize_preferences(members: list[dict], timezone: str) -> dict:
    """同一快照内已收齐的四份偏好，用 B 的时间窗规则计算汇总。"""
    room_zone = ZoneInfo(timezone)
    shared_windows = common_windows({"members": members})
    shared_transport = set(normalize_transports(members[0]["allowed_transport"]))
    for member in members[1:]:
        shared_transport.intersection_update(normalize_transports(member["allowed_transport"]))

    return {
        "common_windows": [
            {"start": start.astimezone(room_zone).isoformat(),
             "end": end.astimezone(room_zone).isoformat()}
            for start, end in shared_windows
        ],
        # 按发起人的填写顺序展示共同方式，同时去重。
        "common_allowed_transport": [
            mode for mode in normalize_transports(members[0]["allowed_transport"])
            if mode in shared_transport
        ],
        "min_budget_cap": min(member["budget_cap"] for member in members),
    }


def _published_score(score: Fraction) -> float:
    return floor(score * 1_000_000 + Fraction(1, 2)) / 1_000_000


def _score_route(members: list[dict], route_tags: set[str], public_tags: set[str]) -> dict:
    scores = {}
    coverages = []
    for member in members:
        weights = member.get("interest_weight", {})
        active = {
            tag: weights.get(tag, 1)
            for tag in member.get("interest_tags", []) if weights.get(tag, 1) > 0
        }
        hits = active.keys() & route_tags
        total = sum(active.values())
        coverage = Fraction(sum(active[tag] for tag in hits), total) if total else Fraction(1, 2)
        coverages.append(coverage)
        scores[member["member_id"]] = {
            "coverage": _published_score(coverage),
            "matched_tags": sorted(hits),
            "unmatched_tags": sorted((active.keys() - hits) & public_tags),
            "used_neutral_score": total == 0,
        }
    return {
        "group_score": _published_score(sum(coverages) / len(members)),
        "min_member_score": _published_score(min(coverages)),
        "members": scores,
    }


def _candidate_order(candidate: dict) -> tuple:
    score = candidate["score"]
    if score is None:
        return 1, candidate["candidate_id"]
    duration = parse_time(candidate["window"]["end"]) - parse_time(candidate["window"]["start"])
    return (
        0, -score["group_score"], -score["min_member_score"], duration, candidate["team_cost"], candidate["candidate_id"],
    )


def generate_candidates(pool: CandidatePool, trip_date: str, timezone: str, members: list[dict]) -> tuple[list[dict], str | None]:
    scenario = pool.package["demo_routes"]
    try:
        # 复用 D 的连续路线、有效窗和整数分摊校验。再按房间的 4 份真实提交检测。
        reports = validate(pool.package, pool.transport_codes, demo=True)["simulation"]["routes"]
    except (ValueError, OSError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise PlanningUnavailable from exc
    if trip_date != scenario["scenario_date"]:
        return [], f"当前有 0 个可行候选。模拟路线仅适用于 {scenario['scenario_date']}，可在该日期的房间试用。"

    poi_data = pool.package["poi"]
    places = {place["id"]: place for place in [poi_data["origin"], *poi_data["pois"]]}
    public_tags = {place[key] for place in poi_data["pois"] for key in ("category", "environment")}
    retrieved = datetime.fromisoformat(poi_data["reviewed_on"]).replace(tzinfo=ZoneInfo(timezone))
    source = {
        "type": "simulated",
        "is_mock": True,
        "note": f"同行计划 D 演示数据包 {pool.dataset_version}。交通耗时、交通估价和未核实项目的预留额按模拟值计算。",
        "retrieved_at": retrieved.isoformat(),
        "license": None,
    }
    fixture = {"fixture_version": pool.dataset_version, "members": members}
    candidates = []
    for route in reports:
        if route["alternative_for"] is not None:
            continue  # 降雨替代留给已有的变更流程。
        template = route["candidate_projection"]
        nodes = []
        route_tags = set()
        for node in template["nodes"]:
            if node["kind"] == "activity":
                place = places[node["node_id"]]
                route_tags.update((place["category"], place["environment"]))
                label = place["name"]
            else:
                label = f"{places[node['from_id']]['name']} → {places[node['to_id']]['name']}"
            nodes.append({**node, "node_id": f"{route['id']}-{node['node_id']}", "display_name": label, "source": source})

        trip = {**template, "nodes": nodes, "source": source}
        result = detect_resolved(fixture, trip)
        score = _score_route(members, route_tags, public_tags) if result["status"] == "feasible" else None
        candidates.append({
            **trip,
            "display_name": route["name"],
            "team_cost": route["group_total_cents"],
            "rule_result": result,
            "score": score,
        })
    candidates.sort(key=_candidate_order)
    count = sum(candidate["rule_result"]["status"] == "feasible" for candidate in candidates)
    summary = None if count >= 3 else f"当前有 {count} 个可行候选。其余演示路线的冲突或缺项可在各候选中查看。"
    return candidates, summary
