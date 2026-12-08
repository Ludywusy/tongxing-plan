"""规划基线：用四份完整个人提交生成可解释候选，整程硬过滤后按群体偏好稳定排序。"""

from __future__ import annotations

import itertools
import json
import sys
from collections.abc import Iterator, Mapping, Sequence
from copy import deepcopy
from datetime import date, datetime, time as clock_time, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, TypedDict

from algorithm.conflict_detector import (
    REQUIRED_MEMBER_IDS,
    Status,
    common_windows,
    detect_resolved,
    fingerprint,
    parse_time,
    window_from_nodes,
)

TZ = timezone(timedelta(hours=8))
ID_PREFIX = "w2-"
NEUTRAL = Fraction(1, 2)
TOP_N = 3
MIN_CANDIDATES = 3
BASELINE_VERSION = "planner-baseline-0.1"
SCORING_VERSION = "group-score-0.1"

POI_ID = "id"
POI_TAGS = "tags"
POI_CATEGORY = "category"
POI_INDOOR = "indoor"
POI_OPEN = "opening_hours"
POI_LAST_ADMISSION = "admission_cutoff"
POI_OPEN_WEEKDAYS = "opening_weekdays"
POI_VISIT = "visit_duration_minutes"
POI_COST = "cost_cents"
EDGE_FROM = "from_id"
EDGE_TO = "to_id"
EDGE_MODE = "mode"
EDGE_MIN = "duration_minutes"
EDGE_COST = "travel_cost_cents"
EDGE_MEMBER_COSTS = "travel_cost_per_member_cents"
EDGE_VALIDITY = "validity"

MEMBER_ID = "member_id"
INTEREST_WEIGHT = "interest_weight"
TRIP_WINDOW = "window"
TRIP_COST = "cost_per_member"
WINDOW_START = "start"
WINDOW_END = "end"

ISSUE_MISSING_EDGE = "missing_edge"
ISSUE_UNKNOWN_FIELD = "unknown_field"
ISSUE_POI_MISSING = "poi_missing"
ISSUE_OPENING_UNKNOWN = "opening_unknown"
ISSUE_OUTSIDE_OPENING = "outside_opening"
ISSUE_BEYOND_COMMON = "beyond_common_window"
ISSUE_WINDOW_INVALID = "window_invalid"

Fixture = dict[str, Any]
Dataset = dict[str, Any]
Trip = dict[str, Any]
Node = dict[str, Any]
Poi = dict[str, Any]
Edge = dict[str, Any]
EdgeIndex = dict[tuple[str, str], list[Edge]]
Window = tuple[datetime, datetime]


class PrecheckIssue(TypedDict):
    """一条组装阶段的前置校验证据。"""

    code: str
    field: str
    message: str


class MemberScore(TypedDict):
    """单人覆盖分；保留整数分子分母，排序时按 Fraction 精确还原。"""

    member_id: str
    hit_weight: int
    total_weight: int
    score: float
    hit: list[str]
    miss: list[str]
    neutral: bool


class ScoreBreakdown(TypedDict):
    """一条候选的评分明细；精确分数串可序列化。"""

    per_member: dict[str, MemberScore]
    mean: float
    min: float
    mean_exact: str
    min_exact: str
    duration_minutes: int
    total_cost_cents: int
    tags: list[str]
    notes: list[str]


class Comparison(TypedDict):
    """候选比较卡：回答费用、耗时、偏好取舍、事实来源与模拟标记。"""

    total_cost_cents: int
    duration_minutes: int
    satisfied_members: list[str]
    sacrificed: list[str]
    fact_sources: list[str]
    flags: list[str]


class CandidateRow(TypedDict):
    """一条候选：行程、三态、六字段结果、前置证据、标签、评分与比较卡。"""

    candidate_id: str
    route: list[str]
    trip: Trip | None
    status: str
    detection: dict[str, Any] | None
    precheck: list[PrecheckIssue]
    tags: list[str]
    score: ScoreBreakdown | None
    comparison: Comparison | None


class BaselineResult(TypedDict):
    """plan() 的出口；candidates 含全部三态，top 只取可行前 N 条。"""

    dataset_version: str
    is_mock: bool
    fixture_version: str
    baseline_version: str
    scoring_version: str
    departure: str
    limits: dict[str, int]
    explored: int
    feasible: int
    infeasible: int
    incomplete: int
    scored: int
    candidates: list[CandidateRow]
    top: list[CandidateRow]
    shortage: list[str]
    baseline_fingerprint: str
    note: str


__all__ = [
    "PrecheckIssue", "MemberScore", "ScoreBreakdown", "Comparison",
    "CandidateRow", "BaselineResult",
    "read_json", "load_dataset", "routes", "build_trip", "hard_filter",
    "coverage", "score", "sort_key", "rank", "plan", "demo_dataset", "main",
]


def _issue(code: str, field: str, message: str) -> PrecheckIssue:
    """唯一的前置证据构造器，保证三字段齐全。"""
    return {"code": code, "field": field, "message": message}


def _make_row(
    candidate_id: str,
    route: Sequence[str],
    trip: Trip | None,
    issues: list[PrecheckIssue],
    tags: list[str],
) -> CandidateRow:
    """唯一的候选行构造器；初始为 incomplete，评分与比较卡置 None。"""
    return {
        "candidate_id": candidate_id,
        "route": list(route),
        "trip": trip,
        "status": Status.INCOMPLETE.value,
        "detection": None,
        "precheck": issues,
        "tags": tags,
        "score": None,
        "comparison": None,
    }


def _nonneg_int(value: Any) -> bool:
    """金额/耗时必须是非负整数；bool 是 int 的子类，要单独排除。"""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _tags_of(poi: Poi) -> list[str]:
    """兴趣标签：优先多标签字段，退回 category；去重排序保证确定性。"""
    tags = poi.get(POI_TAGS)
    if isinstance(tags, list) and tags:
        return sorted({str(tag) for tag in tags})
    return [str(poi[POI_CATEGORY])] if poi.get(POI_CATEGORY) else []


def _at(value: Any, day: date) -> datetime:
    """把 '09:00' 或带偏移的 ISO 串变成 +08:00 的绝对时刻。"""
    if isinstance(value, str) and len(value) <= 5 and ":" in value:
        if value == "24:00":
            return datetime.combine(day + timedelta(days=1), clock_time(0), tzinfo=TZ)
        hour, minute = value.split(":")
        return datetime.combine(day, clock_time(int(hour), int(minute)), tzinfo=TZ)
    return parse_time(value)


def _opening_windows(poi: Poi, day: date) -> list[Window] | None:
    """营业时段展开；兼容单段/多段/windows 列表，未知或解析不了返回 None。"""
    raw = poi.get(POI_OPEN)
    if raw is None:
        return None
    entries = raw.get("windows", raw) if isinstance(raw, dict) else raw
    if isinstance(entries, dict):
        entries = [entries]
    try:
        return [(_at(e["start"], day), _at(e["end"], day)) for e in entries]
    except (KeyError, TypeError, ValueError):
        return None


def _edge_order(edge: Edge) -> tuple[int, int, str]:
    """合法边按耗时升序排前；字段非法的边排后但仍确定性。"""
    duration = edge.get(EDGE_MIN)
    mode = str(edge.get(EDGE_MODE, ""))
    return (0, duration, mode) if _nonneg_int(duration) else (1, 0, mode)


def _edge_index(dataset: Dataset) -> tuple[EdgeIndex, list[PrecheckIssue]]:
    """有向边索引与坏边证据。"""
    index: EdgeIndex = {}
    bad = 0
    for edge in dataset["edges"]:
        if not isinstance(edge, dict) or EDGE_FROM not in edge or EDGE_TO not in edge:
            bad += 1
            continue
        key = (str(edge[EDGE_FROM]), str(edge[EDGE_TO]))
        index.setdefault(key, []).append(edge)
    for edges in index.values():
        edges.sort(key=_edge_order)
    issues: list[PrecheckIssue] = []
    if bad:
        issues.append(_issue(
            ISSUE_UNKNOWN_FIELD,
            "edges",
            f"有 {bad} 条交通记录缺 from_id/to_id，已跳过，相关路线按缺边处理",
        ))
    return index, issues


def _stable_id(dataset: Dataset, route: Sequence[str], start: datetime) -> str:
    """稳定候选 ID：规范化 JSON 的 sha256 前 8 位，与录入顺序无关。"""
    return ID_PREFIX + fingerprint({
        "dataset_version": dataset["version"],
        "route": list(route),
        "departure": start.isoformat(),
    })


def _common_or_empty(fixture: Fixture) -> list[Window]:
    """成员资料不全时按空共同窗处理，不在这里抛异常。"""
    try:
        return common_windows(fixture)
    except (KeyError, TypeError, ValueError):
        return []


def _members(fixture: Fixture) -> list[Mapping[str, Any]]:
    """按固定四人名单取成员；缺人、重复或格式非法都不猜。"""
    raw = fixture.get("members")
    if not isinstance(raw, list):
        raise ValueError("fixture 缺成员名单，不能评分")
    by_id: dict[str, Mapping[str, Any]] = {}
    for member in raw:
        if (
            not isinstance(member, Mapping)
            or not isinstance(member.get(MEMBER_ID), str)
        ):
            raise ValueError("成员资料格式非法，不能评分")
        mid = member[MEMBER_ID]
        if mid in by_id:
            raise ValueError(f"成员 {mid} 重复，不能评分")
        by_id[mid] = member
    if set(by_id) != set(REQUIRED_MEMBER_IDS):
        raise ValueError("成员名单不是固定四人，不能评分")
    return [by_id[mid] for mid in REQUIRED_MEMBER_IDS]


def _valid_weights(member: Mapping[str, Any]) -> list[tuple[str, int]]:
    """只留正整数权重；bool 是 int 子类要排除，空标签与未知类型不猜。"""
    raw = member.get(INTEREST_WEIGHT)
    if not isinstance(raw, Mapping):
        return []
    valid = [
        (tag, weight)
        for tag, weight in raw.items()
        if (
            isinstance(tag, str)
            and tag.strip()
            and isinstance(weight, int)
            and not isinstance(weight, bool)
            and weight > 0
        )
    ]
    return sorted(valid)


def _duration_minutes(trip: Mapping[str, Any]) -> int:
    """全程耗时（分钟）；缺窗或时间无时区直接报错，不按 0 处理。"""
    window = trip.get(TRIP_WINDOW)
    if not isinstance(window, Mapping):
        raise ValueError(f"候选缺 {TRIP_WINDOW}，耗时未知")
    start = parse_time(window.get(WINDOW_START))
    end = parse_time(window.get(WINDOW_END))
    minutes = int((end - start).total_seconds() // 60)
    if minutes < 0:
        raise ValueError("全程窗结束早于开始")
    return minutes


def _total_cost_cents(trip: Mapping[str, Any]) -> int:
    """四人承担额合计，单位固定为整数分；缺人或金额非法都不猜。"""
    costs = trip.get(TRIP_COST)
    if not isinstance(costs, Mapping) or set(costs) != set(REQUIRED_MEMBER_IDS):
        raise ValueError(f"{TRIP_COST} 必须是固定四人的整数分")
    values = list(costs.values())
    if any(
        not isinstance(value, int) or isinstance(value, bool) or value < 0
        for value in values
    ):
        raise ValueError(f"{TRIP_COST} 含非非负整数，不能合计")
    return sum(values)


def read_json(path: str | Path) -> Any:
    """读 JSON；文件不存在就明说。"""
    file = Path(path)
    if not file.is_file():
        raise FileNotFoundError(f"数据文件不存在：{file}")
    return json.loads(file.read_text(encoding="utf-8"))


def load_dataset(
    poi_path: str = "data/poi.json",
    travel_path: str = "data/travel_times.json",
) -> Dataset:
    """读两份数据，归一成 {version, origin, pois, edges, is_mock}。"""
    poi_raw = read_json(poi_path)
    travel_raw = read_json(travel_path)
    pois = poi_raw.get("pois", []) if isinstance(poi_raw, dict) else poi_raw
    edges = travel_raw.get("edges", []) if isinstance(travel_raw, dict) else travel_raw
    if not isinstance(pois, list):
        pois = []
    if not isinstance(edges, list):
        edges = []
    origin = poi_raw.get("origin", {}) if isinstance(poi_raw, dict) else {}
    version = (
        poi_raw.get("dataset_version", "unversioned")
        if isinstance(poi_raw, dict)
        else "unversioned"
    )
    return {
        "version": version,
        "origin": origin,
        "pois": pois,
        "edges": edges,
        "is_mock": any(isinstance(p, dict) and p.get("is_mock") for p in pois),
    }


def routes(
    dataset: Dataset, max_stops: int = 2, max_routes: int = 24
) -> Iterator[tuple[str, ...]]:
    """确定性枚举：地点 ID 排序后，按 1..max_stops 个点的排列展开。"""
    origin_data = dataset.get("origin", {})
    origin_id = str(origin_data.get(POI_ID)) if isinstance(origin_data, dict) else ""
    ids: list[str] = []
    for poi in dataset["pois"]:
        pid = poi.get(POI_ID) if isinstance(poi, dict) else None
        if pid is None or str(pid) == origin_id:
            continue
        ids.append(str(pid))
    ids.sort()
    produced = 0
    for stops in range(1, max_stops + 1):
        for combo in itertools.permutations(ids, stops):
            if produced >= max_routes:
                return
            produced += 1
            yield combo


def build_trip(
    dataset: Dataset,
    route: Sequence[str],
    fixture: Fixture,
    start: datetime,
    *,
    planning_window: Window | None = None,
) -> tuple[Trip | None, list[PrecheckIssue], list[str]]:
    """一条路线 -> 完整行程；返回 (trip, issues, tags)，组装失败时 trip 为 None。"""
    edges, issues = _edge_index(dataset)
    if not route:
        issues.append(_issue(ISSUE_POI_MISSING, "route", "路线为空，没有可排的活动"))
        return None, issues, []

    pois: dict[str, Poi] = {}
    for poi in dataset["pois"]:
        if not isinstance(poi, dict):
            continue
        pid = poi.get(POI_ID)
        if pid is not None:
            pois[str(pid)] = poi
    origin_data = dataset.get("origin", {})
    origin = str(origin_data.get(POI_ID)) if isinstance(origin_data, dict) else ""
    day = start.date()
    cid = _stable_id(dataset, route, start)
    nodes: list[Node] = []
    cursor = start
    costs = dict.fromkeys(REQUIRED_MEMBER_IDS, 0)
    tags: list[str] = []
    seq = 0

    def pick(frm: str, to: str) -> Edge | None:
        """查一段有向交通；缺边或字段未知都留证据并返回 None。"""
        found = edges.get((frm, to))
        if not found:
            issues.append(_issue(
                ISSUE_MISSING_EDGE,
                f"{frm}->{to}",
                f"缺有向交通 {frm}->{to}，返程不能按零耗时处理",
            ))
            return None
        for edge in found:
            if (
                _nonneg_int(edge.get(EDGE_MIN))
                and edge[EDGE_MIN] != 0
                and _nonneg_int(edge.get(EDGE_COST))
                and isinstance(edge.get(EDGE_MODE), str)
                and edge[EDGE_MODE].strip()
            ):
                validity = edge.get(EDGE_VALIDITY)
                end = cursor + timedelta(minutes=edge[EDGE_MIN])
                if validity is None or validity[0] <= cursor and end <= validity[1]:
                    return edge
        issues.append(_issue(
            ISSUE_UNKNOWN_FIELD,
            f"{frm}->{to}",
            f"{frm}->{to} 缺当前时段内可用的耗时、费用或交通方式",
        ))
        return None

    def transit(edge: Edge) -> None:
        """把一个交通段排进时间轴。"""
        nonlocal cursor, seq
        seq += 1
        end = cursor + timedelta(minutes=int(edge[EDGE_MIN]))
        nodes.append({
            "node_id": f"{cid}-n{seq:02d}",
            "start": cursor.isoformat(),
            "end": end.isoformat(),
            "kind": "transit",
            "transport": edge[EDGE_MODE],
        })
        fares = edge.get(EDGE_MEMBER_COSTS)
        for mid in REQUIRED_MEMBER_IDS:
            costs[mid] += fares[mid] if fares is not None else edge[EDGE_COST]
        cursor = end

    def activity(poi: Poi) -> bool:
        """把一个活动排进时间轴；任何未知值都不按 0 处理。"""
        nonlocal cursor, seq
        pid = str(poi[POI_ID])
        visit, cost = poi.get(POI_VISIT), poi.get(POI_COST)
        if not _nonneg_int(visit) or visit == 0 or not _nonneg_int(cost):
            issues.append(_issue(
                ISSUE_UNKNOWN_FIELD,
                pid,
                f"{pid} 停留时长/费用未知，不能按 0 处理",
            ))
            return False
        opening = _opening_windows(poi, day)
        if opening is None:
            issues.append(_issue(
                ISSUE_OPENING_UNKNOWN,
                pid,
                f"{pid} 营业未知，不能按全天营业处理",
            ))
            return False
        end = cursor + timedelta(minutes=int(visit))
        last_admission = poi.get(POI_LAST_ADMISSION)
        weekdays = poi.get(POI_OPEN_WEEKDAYS)
        if (
            (weekdays is not None and day.isoweekday() not in weekdays)
            or (last_admission is not None and cursor >= _at(last_admission, day))
            or not any(ws <= cursor and end <= we for ws, we in opening)
        ):
            issues.append(_issue(
                ISSUE_OUTSIDE_OPENING,
                pid,
                f"{pid} 活动无法完整落在营业段（端点相碰不算）",
            ))
            return False
        poi_tags = _tags_of(poi)
        if not poi_tags:
            issues.append(_issue(
                ISSUE_UNKNOWN_FIELD,
                pid,
                f"{pid} 缺兴趣标签，不能按 unknown 处理",
            ))
            return False
        seq += 1
        nodes.append({
            "node_id": f"{cid}-n{seq:02d}",
            "start": cursor.isoformat(),
            "end": end.isoformat(),
            "kind": "activity",
            "place_tag": poi.get(POI_CATEGORY) or poi_tags[0],
            "indoor": bool(poi.get(POI_INDOOR, False)),
        })
        for mid in REQUIRED_MEMBER_IDS:
            costs[mid] += cost
        tags.extend(poi_tags)
        cursor = end
        return True

    first = pick(origin, route[0])
    if first is None:
        return None, issues, []
    transit(first)

    for i, pid in enumerate(route):
        poi = pois.get(pid)
        if poi is None:
            issues.append(_issue(ISSUE_POI_MISSING, pid, f"清单外地点 {pid}"))
            return None, issues, []
        if not activity(poi):
            return None, issues, []
        if i + 1 < len(route):
            link = pick(pid, route[i + 1])
            if link is None:
                return None, issues, []
            transit(link)

    last = pick(route[-1], origin)
    if last is None:
        return None, issues, []
    transit(last)

    common = _common_or_empty(fixture)
    if planning_window is None and common and not any(ws <= start and cursor <= we for ws, we in common):
        issues.append(_issue(
            ISSUE_BEYOND_COMMON, "window", "返程完成时间超出四人共同可用窗"
        ))
        return None, issues, []
    if planning_window is not None and cursor > planning_window[1]:
        issues.append(_issue(
            ISSUE_BEYOND_COMMON, "window", "返程完成时间超出演示数据有效时段"
        ))
        return None, issues, []

    window = window_from_nodes(nodes)
    if not window:
        issues.append(_issue(ISSUE_WINDOW_INVALID, "window", "节点时间非法"))
        return None, issues, []

    trip: Trip = {
        "candidate_id": cid,
        "window": window,
        "cost_per_member": costs,
        "nodes": nodes,
    }
    return trip, issues, sorted(set(tags))


def hard_filter(fixture: Fixture, rows: list[CandidateRow]) -> None:
    """逐条调检测器，三态与六字段结果原样挂外层；组装失败的记为 incomplete。"""
    for row in rows:
        if row["trip"] is None:
            row["status"] = Status.INCOMPLETE.value
            row["detection"] = None
            continue
        detection = dict(detect_resolved(fixture, deepcopy(row["trip"])))
        row["detection"] = detection
        row["status"] = detection["status"]


def coverage(member: Mapping[str, Any], tags: Sequence[str]) -> MemberScore:
    """单人覆盖分 = 命中权重和 / 有效权重和；无有效兴趣取中性值并标记。"""
    mid = str(member.get(MEMBER_ID, ""))
    valid = _valid_weights(member)
    total = sum(weight for _, weight in valid)
    if total == 0:
        return {
            "member_id": mid,
            "hit_weight": NEUTRAL.numerator,
            "total_weight": NEUTRAL.denominator,
            "score": float(NEUTRAL),
            "hit": [],
            "miss": [],
            "neutral": True,
        }
    tag_set = set(tags)
    hit = [tag for tag, _ in valid if tag in tag_set]
    miss = [tag for tag, _ in valid if tag not in tag_set]
    hit_weight = sum(weight for tag, weight in valid if tag in tag_set)
    ratio = Fraction(hit_weight, total)
    return {
        "member_id": mid,
        "hit_weight": ratio.numerator,
        "total_weight": ratio.denominator,
        "score": float(ratio),
        "hit": hit,
        "miss": miss,
        "neutral": False,
    }


def score(row: Mapping[str, Any], fixture: Fixture) -> ScoreBreakdown:
    """只对硬约束通过的候选评分；四人等权，逐人留命中/未命中与中性标记。"""
    if row.get("status") != Status.FEASIBLE.value:
        raise ValueError("只有 feasible 候选能评分")
    trip = row.get("trip")
    if not isinstance(trip, Mapping):
        raise ValueError("feasible 候选缺行程，不能评分")
    tags = row.get("tags")
    if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
        raise ValueError("候选标签格式非法，不能评分")
    per_member: dict[str, MemberScore] = {}
    for member in _members(fixture):
        item = coverage(member, tags)
        per_member[item["member_id"]] = item

    fracs = [
        Fraction(item["hit_weight"], item["total_weight"])
        for item in per_member.values()
    ]
    mean = sum(fracs, Fraction(0)) / len(fracs)
    lowest = min(fracs)
    notes = [
        "覆盖分为 interest_weight 与候选标签的代理值，不等于真实满意度。",
        "权重口径与 POI 字段清单未回签，取 fixture.interest_weight 现算。",
        "金额为整数分，逐人费用按各段交通和活动开销累计。",
    ]
    if any(item["neutral"] for item in per_member.values()):
        notes.append("有成员未填有效兴趣，按中性值 1/2 计入并标记。")
    return {
        "per_member": per_member,
        "mean": float(mean),
        "min": float(lowest),
        "mean_exact": str(mean),
        "min_exact": str(lowest),
        "duration_minutes": _duration_minutes(trip),
        "total_cost_cents": _total_cost_cents(trip),
        "tags": sorted(set(tags)),
        "notes": notes,
    }


def sort_key(row: CandidateRow) -> tuple[Fraction, Fraction, int, int, str]:
    """均分、最低分降序，耗时、总费用、稳定 ID 升序；用精确分数不丢精度。"""
    detail = row["score"]
    if detail is None:
        raise ValueError("未评分的候选不参与排序")
    return (
        -Fraction(detail["mean_exact"]),
        -Fraction(detail["min_exact"]),
        detail["duration_minutes"],
        detail["total_cost_cents"],
        row["candidate_id"],
    )


def _comparison(row: CandidateRow, dataset: Dataset) -> Comparison | None:
    """给已评分候选生成比较卡：费用、耗时、偏好取舍、来源与模拟标记。"""
    detail = row["score"]
    if detail is None:
        return None
    satisfied: list[str] = []
    sacrificed: list[str] = []
    for mid in REQUIRED_MEMBER_IDS:
        item = detail["per_member"][mid]
        if item["score"] > 0 and not item["neutral"]:
            satisfied.append(mid)
        for tag in item["miss"]:
            sacrificed.append(f"{mid}:{tag}")
    flags: list[str] = []
    if dataset["is_mock"]:
        flags.append("费用/营业/交通为模拟数据")
    if any(item["neutral"] for item in detail["per_member"].values()):
        flags.append("有成员未填兴趣，按中性值计入")
    return {
        "total_cost_cents": detail["total_cost_cents"],
        "duration_minutes": detail["duration_minutes"],
        "satisfied_members": satisfied,
        "sacrificed": sacrificed,
        "fact_sources": [
            "费用来自 POI 的 cost_cents 与交通边的 travel_cost_cents",
            "耗时来自 visit_duration_minutes 与 duration_minutes",
            "偏好来自各成员 interest_weight 与候选标签",
        ],
        "flags": flags,
    }


def _score_row(row: CandidateRow, fixture: Fixture, dataset: Dataset) -> None:
    """唯一的评分写回点；非可行候选保留三态，评分与比较卡置 None。"""
    if row["status"] != Status.FEASIBLE.value:
        row["score"] = None
        row["comparison"] = None
        return
    row["score"] = score(row, fixture)
    row["comparison"] = _comparison(row, dataset)


def rank(
    rows: Sequence[CandidateRow], *, top_n: int = TOP_N
) -> list[CandidateRow]:
    """只对已评分的可行候选排序，取前 top_n；不足则按实际数量返回。"""
    feasible = [
        row for row in rows
        if row["status"] == Status.FEASIBLE.value and row["score"] is not None
    ]
    feasible.sort(key=sort_key)
    return feasible[:top_n]


def _shortage_reasons(rows: Sequence[CandidateRow]) -> list[str]:
    """如实输出候选不足、无解与缺项的数量和原因，不凑数。"""
    if not rows:
        return ["未枚举出候选：数据清单为空或枚举上限为 0。"]
    reasons: list[str] = []
    feasible = [r for r in rows if r["status"] == Status.FEASIBLE.value]
    infeasible = [r for r in rows if r["status"] == Status.INFEASIBLE.value]
    incomplete = [r for r in rows if r["status"] == Status.INCOMPLETE.value]
    if not feasible:
        parts: list[str] = []
        if infeasible:
            parts.append(f"{len(infeasible)} 条未通过整程硬约束")
        if incomplete:
            parts.append(f"{len(incomplete)} 条因缺项无法判定")
        reasons.append("无可行组合：" + "、".join(parts) + "。")
        codes = sorted({issue["code"] for r in rows for issue in r["precheck"]})
        rules = sorted({
            reason["rule_id"]
            for r in rows
            for reason in (r["detection"] or {}).get("reasons", [])
        })
        if codes:
            reasons.append("前置校验原因：" + "、".join(codes))
        if rules:
            reasons.append("硬约束规则：" + "、".join(rules))
    elif len(feasible) < MIN_CANDIDATES:
        reasons.append(
            f"可行候选仅 {len(feasible)} 条，少于 {MIN_CANDIDATES} 条，按实际数量返回。"
        )
    if incomplete:
        fields = sorted({
            item["field"]
            for r in incomplete
            for item in (r["detection"] or {}).get("missing_fields", [])
        })
        if fields:
            reasons.append("待补字段：" + "、".join(fields))
    return reasons


def _result_fingerprint(
    fixture: Fixture,
    dataset: Dataset,
    limits: dict[str, int],
    rows: Sequence[CandidateRow],
    top: Sequence[CandidateRow],
) -> str:
    """可复现指纹：只收会影响结论的字段。"""
    return fingerprint({
        "baseline_version": BASELINE_VERSION,
        "scoring_version": SCORING_VERSION,
        "dataset_version": dataset["version"],
        "fixture_version": str(fixture.get("fixture_version", "unversioned")),
        "limits": limits,
        "scored": [
            {
                "candidate_id": r["candidate_id"],
                "mean_exact": r["score"]["mean_exact"],
                "min_exact": r["score"]["min_exact"],
            }
            for r in rows
            if r["score"] is not None
        ],
        "top_ids": [r["candidate_id"] for r in top],
    })


def _boundary_notes(dataset: Dataset) -> list[str]:
    """整体口径边界：只写已实现与未实现的范围。"""
    notes = [
        "只提供纯计算入口；房间权限、阶段与写入校验由服务端负责。",
        "候选仅由四份完整个人提交生成，不以共同时间、交通交集或最小预算汇总替代。",
        "费用为人民币整数分，含往返交通与已声明活动开销。",
        "覆盖分为 interest_weight 与候选标签的代理值，不等于真实满意度。",
        "天气数据未接入，比较卡不生成天气标记。",
        "计票、推荐、批次与版本失效未实现，待接口契约回签后补。",
        "标签词表、评分权重、数据字典、至少 12 个固定场景与正式报告待数据齐后补。",
    ]
    if dataset["is_mock"]:
        notes.append("当前为 is_mock 模拟数据，报告须标注。")
    return notes


def _empty_result(
    fixture: Fixture,
    dataset: Dataset,
    reason: str,
    limits: dict[str, int],
) -> BaselineResult:
    """无法枚举时的完整出口，字段与正常出口一致。"""
    return {
        "dataset_version": dataset["version"],
        "is_mock": dataset["is_mock"],
        "fixture_version": str(fixture.get("fixture_version", "unversioned")),
        "baseline_version": BASELINE_VERSION,
        "scoring_version": SCORING_VERSION,
        "departure": "",
        "limits": limits,
        "explored": 0,
        "feasible": 0,
        "infeasible": 0,
        "incomplete": 0,
        "scored": 0,
        "candidates": [],
        "top": [],
        "shortage": [reason],
        "baseline_fingerprint": _result_fingerprint(
            fixture, dataset, limits, [], []
        ),
        "note": " ".join(_boundary_notes(dataset)),
    }


def _route_row(
    dataset: Dataset,
    route: Sequence[str],
    fixture: Fixture,
    windows: Sequence[Window],
    planning_window: Window | None,
) -> CandidateRow:
    fallback = None
    for start, end in windows:
        trip, issues, tags = build_trip(
            dataset, route, fixture, start, planning_window=planning_window
        )
        cid = trip["candidate_id"] if trip else _stable_id(dataset, route, start)
        row = _make_row(cid, route, trip, issues, tags)
        if trip is not None and parse_time(trip["window"]["end"]) <= end:
            return row
        if fallback is None or (fallback["trip"] is None and trip is not None):
            fallback = row
    assert fallback is not None
    return fallback


def plan(
    fixture: Fixture,
    dataset: Dataset,
    *,
    max_stops: int = 2,
    max_routes: int = 24,
    top_n: int = TOP_N,
    planning_window: Window | None = None,
) -> BaselineResult:
    """统一入口：四份完整个人提交 -> 候选、整程硬过滤、群体评分与稳定排序。"""
    limits = {"max_stops": max_stops, "max_routes": max_routes, "top_n": top_n}
    common = _common_or_empty(fixture)
    if not common:
        return _empty_result(
            fixture, dataset, "四人无共同可用时间或成员资料不全。", limits
        )
    windows = common[:1]
    if planning_window is not None:
        valid_from, valid_until = planning_window
        windows = []
        for window_start, window_end in common:
            start, end = max(window_start, valid_from), min(window_end, valid_until)
            if start < end:
                windows.append((start.astimezone(valid_from.tzinfo), end))
        if not windows:
            return _empty_result(
                fixture, dataset, "四人共同可用时间与演示数据有效时段无交集。", limits
            )
    rows = [
        _route_row(dataset, route, fixture, windows, planning_window)
        for route in routes(dataset, max_stops, max_routes)
    ]
    hard_filter(fixture, rows)
    for row in rows:
        _score_row(row, fixture, dataset)
    top = rank(rows, top_n=top_n)
    return {
        "dataset_version": dataset["version"],
        "is_mock": dataset["is_mock"],
        "fixture_version": str(fixture.get("fixture_version", "unversioned")),
        "baseline_version": BASELINE_VERSION,
        "scoring_version": SCORING_VERSION,
        "departure": windows[0][0].isoformat(),
        "limits": limits,
        "explored": len(rows),
        "feasible": sum(1 for r in rows if r["status"] == Status.FEASIBLE.value),
        "infeasible": sum(1 for r in rows if r["status"] == Status.INFEASIBLE.value),
        "incomplete": sum(1 for r in rows if r["status"] == Status.INCOMPLETE.value),
        "scored": sum(1 for r in rows if r["score"] is not None),
        "candidates": rows,
        "top": top,
        "shortage": _shortage_reasons(rows),
        "baseline_fingerprint": _result_fingerprint(
            fixture, dataset, limits, rows, top
        ),
        "note": " ".join(_boundary_notes(dataset)),
    }


def demo_dataset() -> Dataset:
    """自测用的 is_mock 样例。"""
    def poi(pid: str, indoor: bool, tags: list[str], cost: int) -> Poi:
        return {
            "id": pid,
            "indoor": indoor,
            "category": tags[0],
            "tags": tags,
            "opening_hours": {"start": "09:00", "end": "20:00"},
            "visit_duration_minutes": 60,
            "cost_cents": cost,
            "is_mock": True,
        }

    def edge(a: str, b: str) -> Edge:
        return {
            "from_id": a,
            "to_id": b,
            "mode": "metro",
            "duration_minutes": 15,
            "travel_cost_cents": 100,
            "is_mock": True,
        }

    pois = [
        poi("p-photo", False, ["photo", "outdoor"], 1200),
        poi("p-gallery", True, ["exhibition", "photo"], 1500),
        poi("p-craft", True, ["craft"], 1800),
        poi("p-park", False, ["outdoor"], 900),
    ]
    ids = ["campus"] + [p["id"] for p in pois]
    return {
        "version": "draft-mock-0.1",
        "origin": {"id": "campus"},
        "pois": pois,
        "edges": [edge(a, b) for a in ids for b in ids if a != b],
        "is_mock": True,
    }


def _print_result(result: BaselineResult) -> None:
    """把可复跑结果打印成报告可用的证据。"""
    print(
        f"数据版本 {result['dataset_version']} | is_mock={result['is_mock']} "
        f"| 基线版本 {result['baseline_version']} "
        f"| 评分版本 {result['scoring_version']}"
    )
    print(
        f"枚举 {result['explored']} 条 | 可行 {result['feasible']} | "
        f"不可行 {result['infeasible']} | 缺项 {result['incomplete']} | "
        f"已评分 {result['scored']} | 指纹 {result['baseline_fingerprint']}"
    )
    print(f"枚举范围 {result['limits']} | 出发 {result['departure']}")
    if result["shortage"]:
        print("候选与缺口：")
        for reason in result["shortage"]:
            print(f"  {reason}")
    print(f"前 {len(result['top'])} 条可行候选：")
    for number, row in enumerate(result["top"], 1):
        detail = row["score"]
        card = row["comparison"]
        print(
            f"  {number}. {row['candidate_id']} {' > '.join(row['route'])} "
            f"均分={detail['mean']:.3f} 最低={detail['min']:.3f} "
            f"耗时={detail['duration_minutes']}分 "
            f"总费用={detail['total_cost_cents']}分"
        )
        print(
            f"     满足={','.join(card['satisfied_members']) or '无'} "
            f"| 牺牲={','.join(card['sacrificed']) or '无'} "
            f"| 标记={','.join(card['flags']) or '无'}"
        )
    print("说明：" + result["note"])


def main(argv: Sequence[str] | None = None) -> None:
    """可执行入口：无参数跑模拟样例；给三个路径则读真实数据。"""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) == 3:
        fixture = read_json(args[0])
        dataset = load_dataset(args[1], args[2])
    elif args:
        raise SystemExit(
            "用法：不传参数跑模拟样例，或依次传 fixture.json poi.json "
            "travel_times.json 三个路径"
        )
    else:
        fixture = read_json("fixtures/demo-trip.json")
        dataset = demo_dataset()
    _print_result(plan(fixture, dataset))


if __name__ == "__main__":
    main()
