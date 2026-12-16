"""有向路段查询与发布快照。查询不会替换已参与规划的路段。"""

import os
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import Field

from algorithm.conflict_detector import REQUIRED_MEMBER_IDS, parse_time
from algorithm.planner_service import PlanningUnavailable
from algorithm.week3_regression import split_cost
from backend.models import NonBlank, RequestModel, RouteRequest, TimeWindow
from backend.rules_adapter import CandidatePool

ZONE = ZoneInfo("Asia/Shanghai")


class RouteQuote(RequestModel):
    segment_id: NonBlank
    from_id: NonBlank
    to_id: NonBlank
    mode: NonBlank
    dataset_version: NonBlank
    duration_minutes: int = Field(gt=0)
    amount_cents: int = Field(ge=0)
    basis: Literal["per_person", "group_total"]
    validity: TimeWindow
    source_id: NonBlank
    updated_at: str | None
    is_mock: bool


def _segment(query, quote, *, reviewed_on=None, facts=None, retrieved_at=None):
    if any(getattr(quote, key) != getattr(query, key) for key in ("from_id", "to_id", "mode", "dataset_version")):
        return None
    start = parse_time(query.departure)
    end = start + timedelta(minutes=quote.duration_minutes)
    if not parse_time(quote.validity.start) <= start < end <= parse_time(quote.validity.end):
        return None
    if quote.updated_at is not None:
        TimeWindow.require_offset(quote.updated_at)
    return {
        **quote.model_dump(exclude={"source_id", "updated_at", "is_mock"}),
        "start": start.astimezone(ZONE).isoformat(), "end": end.astimezone(ZONE).isoformat(),
        "cost_per_member": split_cost(quote.amount_cents, quote.basis, REQUIRED_MEMBER_IDS),
        "map_nodes": [query.from_id, query.to_id],
        "source": {
            "type": "simulated" if quote.is_mock else "provider",
            "is_mock": quote.is_mock, "source_ids": list(dict.fromkeys([quote.source_id, *(facts or {}).get("source_ids", [])])),
            "updated_at": quote.updated_at, "reviewed_on": reviewed_on,
            "retrieved_at": retrieved_at or datetime.now(timezone.utc).isoformat(),
        },
        "actual_duration_minutes": (facts or {}).get("duration_minutes"),
        "actual_cost_cents": (facts or {}).get("fare", {}).get("amount_cents"),
        "actual_cost_status": (facts or {}).get("fare", {}).get("status", "unknown"),
    }


def offline_segment(query: RouteRequest, pool: CandidatePool, retrieved_at=None):
    """仅允许同版本、同方向、同交通方式且完整覆盖该段的模拟值。"""
    data = pool.package["travel_times"]
    if query.dataset_version != data["data_version"]:
        return None
    for record in data["segments"]:
        if any(record[key] != getattr(query, key) for key in ("from_id", "to_id", "mode")):
            continue
        demo = record.get("demonstration") or {}
        if demo.get("status") != "simulated":
            continue
        try:
            quote = RouteQuote(
                segment_id=record["id"], from_id=record["from_id"], to_id=record["to_id"],
                mode=record["mode"], dataset_version=data["data_version"],
                duration_minutes=demo["minutes"], amount_cents=demo["fare_cents"], basis=demo["fare_basis"],
                validity={"start": demo["valid_from"], "end": demo["valid_until"]},
                source_id=demo["source_id"], is_mock=True, updated_at=None,
            )
            segment = _segment(query, quote, reviewed_on=data["reviewed_on"], facts=record,
                               retrieved_at=retrieved_at)
        except (KeyError, ValueError, OverflowError):
            continue
        if segment is not None:
            return segment
    return None


class RouteProvider:
    """可选的统一报价上游。故障模式只由联调进程设置，客户端无权切换。"""

    def __init__(self):
        self.url = os.getenv("TONGXING_ROUTE_URL", "").strip()
        self.key = os.getenv("TONGXING_ROUTE_API_KEY", "").strip()
        self.mode = os.getenv("TONGXING_ROUTE_MODE", "online" if self.url else "offline")

    def fetch(self, query: RouteRequest):
        if self.mode == "timeout":
            raise TimeoutError
        if self.mode == "no_route":
            return None
        if self.mode != "online" or not self.url:
            raise ValueError("未配置在线路段源")
        headers = {"Authorization": "Bearer " + self.key} if self.key else {}
        reply = httpx.post(self.url, json=query.model_dump(), headers=headers, timeout=4.0)
        if reply.status_code in (204, 404):
            return None
        reply.raise_for_status()
        return reply.json()

    def lookup(self, query: RouteRequest, pool: CandidatePool, trip_date: str):
        missing = {"status": "unavailable", "segment": None, "mode": None}
        if parse_time(query.departure).astimezone(ZONE).date().isoformat() != trip_date:
            return {**missing, "reason": "room_date_mismatch"}
        if pool.dataset_version != query.dataset_version:
            return {**missing, "reason": "dataset_mismatch"}
        fallback = None
        if self.mode != "offline":
            try:
                payload = self.fetch(query)
                if payload is None:
                    fallback = "no_route"
                else:
                    segment = _segment(query, RouteQuote.model_validate(payload))
                    if segment is not None:
                        return {"status": "ok", "mode": "online", "reason": None, "segment": segment}
                    fallback = "outside_coverage"
            except (TimeoutError, httpx.TimeoutException):
                fallback = "timeout"
            except (httpx.HTTPError, httpx.InvalidURL):
                fallback = "provider_unavailable"
            except (ValueError, TypeError, OverflowError, RecursionError):
                fallback = "invalid_quote"
        segment = offline_segment(query, pool)
        if segment is None:
            return {**missing, "reason": "no_coverage", "upstream_reason": fallback}
        return {"status": "ok", "mode": "offline_fallback" if fallback else "offline_simulated",
                "reason": fallback, "segment": segment}


def activity_details(place: dict, reviewed_on: str, retrieved: str) -> dict:
    """发布与变更使用同一费用口径。模拟预留与真实票价分别保留。"""
    demo, admission = place["demonstration"], place["admission"]
    free = admission["status"] == "confirmed_free"
    amount = admission["amount_cents"] if free else demo["reserve_cents"]
    if type(amount) is not int or amount < 0:
        raise PlanningUnavailable("缺少活动费用或模拟预留")
    return {
        "place_id": place["id"], "duration_minutes": demo["duration_minutes"], "amount_cents": amount,
        "basis": "per_person", "cost_per_member": split_cost(amount, "per_person", REQUIRED_MEMBER_IDS),
        "actual_cost_status": admission["status"], "actual_cost_cents": admission["amount_cents"],
        "opening": demo["opening"], "opening_status": demo["opening_status"],
        "source": {"type": "simulated", "is_mock": True,
                   "source_ids": [demo["source_id"], *place["source_ids"]],
                   "updated_at": None, "reviewed_on": reviewed_on, "retrieved_at": retrieved},
    }


def freeze_route(candidate: dict, pool: CandidatePool) -> dict:
    """从规划时使用的同一离线包固定节点明细；不以新报价修改既有计划。"""
    poi = pool.package["poi"]
    origin = poi["origin"]
    places = {place["id"]: place for place in poi["pois"]}
    scenario = pool.package["demo_routes"]
    timeline = []
    order = [origin["id"]]
    sums = dict.fromkeys(REQUIRED_MEMBER_IDS, 0)
    retrieved = datetime.now(timezone.utc).isoformat()
    cursor = parse_time(candidate["window"]["start"])
    for node in candidate["nodes"]:
        start, end = parse_time(node["start"]), parse_time(node["end"])
        if cursor != start or end <= start:
            raise PlanningUnavailable("节点时刻不连续")
        entry = {k: node[k] for k in ("node_id", "kind", "display_name", "start", "end")}
        if node["kind"] == "transit":
            query = RouteRequest(from_id=node["from_id"], to_id=node["to_id"], mode=node["transport"],
                                 departure=node["start"], dataset_version=pool.dataset_version)
            segment = offline_segment(query, pool, retrieved)
            if not segment or order[-1] != query.from_id or parse_time(segment["end"]) != end:
                raise PlanningUnavailable("实际路段与规划结果不符")
            order.append(query.to_id)
            entry.update(segment)
        else:
            place = places[node["place_id"]]
            details = activity_details(place, poi["reviewed_on"], retrieved)
            if place["id"] != order[-1] or end - start != timedelta(minutes=details["duration_minutes"]):
                raise PlanningUnavailable("活动节点与规划结果不符")
            entry.update(details)
        for member, amount in entry["cost_per_member"].items():
            sums[member] += amount
        timeline.append(entry)
        cursor = end
    if (order[-1] != origin["id"] or cursor != parse_time(candidate["window"]["end"])
            or sums != candidate["cost_per_member"] or sum(sums.values()) != candidate["team_cost"]):
        raise PlanningUnavailable("整程时间或分摊与候选不一致")
    return {
        "dataset_version": pool.dataset_version, "mode": "offline_simulated",
        "validity": {"start": scenario["start"], "end": scenario["return_by"]},
        "meeting_point": origin["name"], "node_order": order,
        "map": {"mode": "ordered_node_schematic", "has_verified_coordinates": False,
                "label": "路线示意，时间与连线均非实测导航"},
        "timeline": timeline, "cost_per_member": sums, "team_cost": sum(sums.values()),
        "duration_minutes": sum(row["duration_minutes"] for row in timeline),
    }
