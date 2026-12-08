"""第三周离线回归：把规划与决策结果对齐接口契约，跑十二个固定场景。"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from pathlib import Path
from typing import Any, TypedDict

from algorithm.conflict_detector import (
    REQUIRED_MEMBER_IDS,
    R_BUD_01,
    R_TABOO_01,
    R_TRANS_01,
    Status,
    detect_resolved,
    fingerprint,
    parse_time,
)
from core.transport_codes import normalize_transport
from algorithm.decision import (
    DECISION_VERSION,
    PLAN_INCOMPLETE_VOTES,
    PLAN_STALE_DATASET,
    PLAN_STALE_INPUT,
    PLAN_STALE_REVISION,
    PLAN_STALE_VERSION,
    VOTE_FROZEN,
    VOTE_NOT_FEASIBLE,
    VOTE_NOT_IN_BATCH,
    VOTE_STALE_BATCH,
    VOTE_UNKNOWN_MEMBER,
    Batch,
    RoomState,
    Selection,
    Verdict,
    Vote,
    activate_batch,
    cast_vote,
    check_batch,
    check_plan_result,
    check_plan_version,
    new_room,
    publish_batch,
    reopen,
    select_candidate,
    tally,
)
from algorithm.planner_baseline import (
    BASELINE_VERSION,
    SCORING_VERSION,
    BaselineResult,
    CandidateRow,
    ScoreBreakdown,
    demo_dataset,
    plan,
    read_json,
    sort_key,
)

REGRESSION_VERSION = "week3-regression-0.1"
CONTRACT_VERSION = "api-contract-v0.1"
PUBLISH_DIGITS = 6
ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "fixtures" / "demo-trip.json"
PACKAGE_FILES = ("poi", "travel_times", "sources", "demo_routes")
RULE_RESULT_KEYS = (
    "candidate_id",
    "fixture_version",
    "input_fingerprint",
    "status",
    "reasons",
    "missing_fields",
)

ERROR_CODE_MAP = {
    "": "",
    VOTE_UNKNOWN_MEMBER: "FORBIDDEN",
    VOTE_STALE_BATCH: "STALE_CANDIDATE_BATCH",
    VOTE_NOT_IN_BATCH: "CANDIDATE_NOT_FOUND",
    VOTE_NOT_FEASIBLE: "CANDIDATE_NOT_FEASIBLE",
    VOTE_FROZEN: "INVALID_PHASE",
    PLAN_STALE_REVISION: "STALE_PLANNING_INPUT",
    PLAN_STALE_DATASET: "STALE_PLANNING_INPUT",
    PLAN_STALE_INPUT: "STALE_PLANNING_INPUT",
    PLAN_STALE_VERSION: "STALE_PLAN_VERSION",
    PLAN_INCOMPLETE_VOTES: "VOTES_PENDING",
}

BOUNDARY_NOTES = [
    "纯计算回归不覆盖服务端权限、阶段与持久化，由集成测试验证。",
    "检测器六字段与整体规划输入指纹分别计算，投影不互相替换。",
    "对外分数保留六位小数；内部排序仍按精确分数，差异需与页面同步。",
    "原始基线指纹的已评分列表按枚举顺序写入，建议按候选编号排序后取指纹。",
    "契约新增 planner_version 与 collection_round，发布请求需一并携带。",
    "决策草稿错误码经映射转成契约 code，服务端错误结构未改。",
    "数据包事实层耗时与费用均为 unknown，只有演示层可枚举，须标 is_mock。",
    "group_total 交通段需逐人分摊，当前规划器按每人同额记账，暂不接入。",
    "演示层交通时窗只覆盖 2026-12-05，固定样例日期为 2026-11-21。",
    "演示路线按段 ID 展开，当前枚举器按地点排列生成，两者口径不同。",
    "部分候选缺项而可行数足够时 shortage 不汇总缺项，证据只在逐条 precheck。",
]

Fixture = dict[str, Any]
Dataset = dict[str, Any]
Package = dict[str, Any]


class ContractMemberScore(TypedDict):
    """契约里单个成员的评分视图。"""

    coverage: float
    matched_tags: list[str]
    unmatched_tags: list[str]
    used_neutral_score: bool


class ContractScore(TypedDict):
    """契约里一条可行候选的评分视图。"""

    group_score: float
    min_member_score: float
    members: dict[str, ContractMemberScore]


class ContractSource(TypedDict):
    """契约里候选的主要事实来源。"""

    type: str
    note: str
    retrieved_at: str | None
    license: str | None
    is_mock: bool


class ContractCandidate(TypedDict):
    """契约第 2.7 节的一条候选。"""

    candidate_id: str
    display_name: str
    window: dict[str, str] | None
    cost_per_member: dict[str, int] | None
    nodes: list[dict[str, Any]]
    team_cost: int | None
    score: ContractScore | None
    source: ContractSource
    rule_result: dict[str, Any]


class ContractBatch(TypedDict):
    """契约第 2.4 节的 candidate_batch 对象。"""

    candidate_batch_id: str
    preference_revision: int
    input_hash: str
    dataset_version: str
    planner_version: str
    collection_round: int
    feasible_count: int
    summary_message: str
    candidates: list[ContractCandidate]
    shortage: list[str]


class Check(TypedDict):
    """一条断言集合；全部通过才算场景通过。"""

    ok: bool
    evidence: list[str]


class Context(TypedDict):
    """一次回归共用的基准输入，各场景自行深拷贝后再改。"""

    fixture: Fixture
    dataset: Dataset
    room: RoomState
    batch: Batch
    result: BaselineResult


class ScenarioSpec(TypedDict):
    """一个固定场景的编号、验证重点、预期与执行函数。"""

    scenario_id: str
    focus: str
    expected: str
    run: Callable[[Context], Check]


class ScenarioResult(TypedDict):
    """一个场景的实测结果。"""

    scenario_id: str
    focus: str
    expected: str
    ok: bool
    evidence: list[str]


class RegressionResult(TypedDict):
    """回归出口；指纹只收会影响结论的字段。"""

    regression_version: str
    contract_version: str
    planner_version: str
    scoring_version: str
    decision_version: str
    fixture_version: str
    dataset_version: str
    package_version: str
    scenarios: list[ScenarioResult]
    passed: int
    failed: int
    notes: list[str]
    regression_fingerprint: str


__all__ = [
    "ContractMemberScore", "ContractScore", "ContractSource",
    "ContractCandidate", "ContractBatch", "Check", "Context",
    "ScenarioSpec", "ScenarioResult", "RegressionResult",
    "published", "contract_score", "contract_candidate", "contract_batch",
    "map_error", "order_free_fingerprint", "load_package", "adapt_dataset",
    "split_cost", "check_data_package", "SCENARIOS", "run_regression",
    "regression_fingerprint", "main",
]


def _check(pairs: Sequence[tuple[bool, str]]) -> Check:
    """把若干条判断收成一条场景结论，文本全部保留。"""
    return {
        "ok": all(ok for ok, _ in pairs),
        "evidence": [text for _, text in pairs],
    }


def published(value: Fraction | str) -> float:
    """按四舍五入保留至多六位小数，得到对外公布的分数。"""
    frac = value if isinstance(value, Fraction) else Fraction(value)
    exact = Decimal(frac.numerator) / Decimal(frac.denominator)
    quantum = Decimal(1).scaleb(-PUBLISH_DIGITS)
    return float(exact.quantize(quantum, rounding=ROUND_HALF_UP))


def map_error(code: str) -> str:
    """把纯计算侧的错误码转成契约里的稳定 code。"""
    return ERROR_CODE_MAP.get(code, code)


def contract_score(detail: ScoreBreakdown) -> ContractScore:
    """把评分明细投影成契约的 score 结构。"""
    members: dict[str, ContractMemberScore] = {}
    for mid, item in sorted(detail["per_member"].items()):
        members[mid] = {
            "coverage": published(
                Fraction(item["hit_weight"], item["total_weight"])
            ),
            "matched_tags": list(item["hit"]),
            "unmatched_tags": list(item["miss"]),
            "used_neutral_score": item["neutral"],
        }
    return {
        "group_score": published(Fraction(detail["mean_exact"])),
        "min_member_score": published(Fraction(detail["min_exact"])),
        "members": members,
    }


def _rule_result(row: CandidateRow, fixture_version: str) -> dict[str, Any]:
    """六字段结果原样保留；组装失败的补结构化缺项。"""
    detection = row["detection"]
    if isinstance(detection, dict):
        return {key: deepcopy(detection[key]) for key in RULE_RESULT_KEYS}
    missing = [
        {
            "member_id": None,
            "field": issue["field"],
            "rule_id": "R-DATA-01",
        }
        for issue in row["precheck"]
    ]
    return {
        "candidate_id": row["candidate_id"],
        "fixture_version": fixture_version,
        "input_fingerprint": "",
        "status": row["status"],
        "reasons": [],
        "missing_fields": missing,
    }


def contract_candidate(
    row: CandidateRow,
    result: BaselineResult,
    fixture_version: str,
) -> ContractCandidate:
    """把一条规划候选投影成契约的候选结构。"""
    trip = row["trip"]
    detail = row["score"]
    costs = trip.get("cost_per_member") if isinstance(trip, dict) else None
    known = isinstance(costs, dict) and all(
        isinstance(value, int) and not isinstance(value, bool)
        for value in costs.values()
    )
    team = sum(costs.values()) if known else None
    return {
        "candidate_id": row["candidate_id"],
        "display_name": " > ".join(row["route"]),
        "window": deepcopy(trip.get("window")) if isinstance(trip, dict) else None,
        "cost_per_member": deepcopy(costs) if known else None,
        "nodes": deepcopy(trip.get("nodes", [])) if isinstance(trip, dict) else [],
        "team_cost": team,
        "score": contract_score(detail) if detail is not None else None,
        "source": {
            "type": "simulated" if result["is_mock"] else "catalogued",
            "note": "费用与营业取自候选枚举所用数据版本，许可未确认时留空。",
            "retrieved_at": None,
            "license": None,
            "is_mock": result["is_mock"],
        },
        "rule_result": _rule_result(row, fixture_version),
    }


def contract_batch(
    batch: Batch,
    result: BaselineResult,
    *,
    collection_round: int = 1,
    planner_version: str = BASELINE_VERSION,
) -> ContractBatch:
    """把一批已发布候选投影成契约的 candidate_batch 对象。"""
    rows = {row["candidate_id"]: row for row in result["candidates"]}
    items = [
        contract_candidate(
            rows[item["candidate_id"]], result, batch["fixture_version"]
        )
        for item in batch["candidates"]
    ]
    feasible = sum(
        1 for item in batch["candidates"]
        if item["status"] == Status.FEASIBLE.value
    )
    summary = f"可行 {feasible} 条。"
    if batch["shortage"]:
        summary += "候选不足或无解原因见 shortage。"
    return {
        "candidate_batch_id": batch["candidate_batch_id"],
        "preference_revision": batch["preference_revision"],
        "input_hash": batch["input_hash"],
        "dataset_version": batch["dataset_version"],
        "planner_version": planner_version,
        "collection_round": collection_round,
        "feasible_count": feasible,
        "summary_message": summary,
        "candidates": items,
        "shortage": list(batch["shortage"]),
    }


def order_free_fingerprint(result: BaselineResult) -> str:
    """按候选编号排序后取指纹，用来检查顺序无关的确定性。"""
    scored = sorted(
        (
            row["candidate_id"],
            row["score"]["mean_exact"],
            row["score"]["min_exact"],
        )
        for row in result["candidates"]
        if row["score"] is not None
    )
    return fingerprint({
        "dataset_version": result["dataset_version"],
        "fixture_version": result["fixture_version"],
        "top_ids": [row["candidate_id"] for row in result["top"]],
        "scored": scored,
    })


def split_cost(
    cents: int, basis: str, members: Sequence[str]
) -> dict[str, int]:
    """按数据字典的分摊规则复算；整组项余分按成员编号字典序分配。"""
    if basis == "per_person":
        return {mid: cents for mid in members}
    base, remainder = divmod(cents, len(members))
    return {
        mid: base + (index < remainder)
        for index, mid in enumerate(sorted(members))
    }


def load_package(root: str | Path) -> Package:
    """读同批四份数据文件，缺文件直接抛错，不做补全。"""
    folder = Path(root) / "data"
    return {
        name: read_json(folder / f"{name}.json")
        for name in PACKAGE_FILES
    }


def adapt_dataset(package: Mapping[str, Any], *, include_group_fares: bool = False) -> Dataset:
    """把数据包的事实层与演示层映射成规划器认识的地点与有向边。"""
    poi_doc = package["poi"]
    travel_doc = package["travel_times"]
    pois: list[dict[str, Any]] = []
    for item in poi_doc["pois"]:
        demo = item.get("demonstration")
        if item["opening"]["status"] == "closure_notice":
            continue
        if not isinstance(demo, dict):
            continue
        window = demo.get("opening") or {}
        if not window.get("opens") or not window.get("closes"):
            continue
        if not isinstance(demo.get("duration_minutes"), int):
            continue
        admission = item["admission"]
        if admission["status"] == "confirmed_free":
            cost = admission["amount_cents"]
        elif admission["status"] == "unknown":
            cost = demo.get("reserve_cents")
        else:
            continue
        if not isinstance(cost, int) or isinstance(cost, bool):
            continue
        pois.append({
            "id": item["id"],
            "tags": sorted({str(item["category"]), str(item["environment"])}),
            "category": item["category"],
            "indoor": item["environment"] == "indoor",
            "opening_hours": {
                "start": window["opens"],
                "end": window["closes"],
            },
            "admission_cutoff": window.get("admission_cutoff"),
            "opening_weekdays": item["opening"].get("weekdays"),
            "visit_duration_minutes": demo["duration_minutes"],
            "cost_cents": cost,
            "is_mock": True,
            "source_ids": list(item["source_ids"]),
            "opening_status": item["opening"]["status"],
            "admission_status": admission["status"],
        })
    edges: list[dict[str, Any]] = []
    for segment in travel_doc["segments"]:
        demo = segment.get("demonstration") or {}
        minutes = demo.get("minutes")
        fare = demo.get("fare_cents")
        if not isinstance(minutes, int) or minutes <= 0:
            continue
        if not isinstance(fare, int) or isinstance(fare, bool):
            continue
        basis = demo.get("fare_basis")
        if basis == "group_total" and not include_group_fares:
            continue
        edge = {
            "from_id": segment["from_id"],
            "to_id": segment["to_id"],
            "mode": segment["mode"],
            "duration_minutes": minutes,
            "travel_cost_cents": fare,
            "is_mock": True,
        }
        if include_group_fares:
            if basis not in {"per_person", "group_total"}:
                continue
            edge["validity"] = (parse_time(demo["valid_from"]), parse_time(demo["valid_until"]))
            if basis == "group_total":
                edge["travel_cost_per_member_cents"] = split_cost(fare, basis, REQUIRED_MEMBER_IDS)
        edges.append(edge)
    return {
        "version": str(poi_doc["data_version"]),
        "origin": {"id": poi_doc["origin"]["id"]},
        "pois": pois,
        "edges": edges,
        "is_mock": True,
        "schema_version": str(poi_doc["schema_version"]),
        "reviewed_on": str(poi_doc["reviewed_on"]),
        "transport_codes_version": str(travel_doc["transport_codes_version"]),
        "demonstration_window": {
            "valid_from": travel_doc["segments"][0]["demonstration"]["valid_from"],
            "valid_until": travel_doc["segments"][0]["demonstration"]["valid_until"],
        },
    }


def check_data_package(root: str | Path) -> list[str]:
    """核对同批数据版本、结构计数、未知状态与演示路线闭合性。"""
    package = load_package(root)
    poi_doc = package["poi"]
    travel_doc = package["travel_times"]
    source_doc = package["sources"]
    scenario = package["demo_routes"]
    versions = {
        str(doc["data_version"])
        for doc in (poi_doc, travel_doc, source_doc, scenario)
    }
    indoor = sum(
        1 for item in poi_doc["pois"]
        if item["environment"] == "indoor"
    )
    outdoor = sum(
        1 for item in poi_doc["pois"]
        if item["environment"] == "outdoor"
    )
    closed = [
        item["id"] for item in poi_doc["pois"]
        if item["opening"]["status"] == "closure_notice"
    ]
    unknown_duration = sum(
        1 for item in travel_doc["segments"]
        if item["duration_minutes"] is None
    )
    unknown_fare = sum(
        1 for item in travel_doc["segments"]
        if item["fare"]["status"] == "unknown"
    )
    group_edges = [
        item for item in travel_doc["segments"]
        if (item.get("demonstration") or {}).get("fare_basis") == "group_total"
    ]
    splits = [
        split_cost(
            item["demonstration"]["fare_cents"],
            "group_total",
            REQUIRED_MEMBER_IDS,
        )
        for item in group_edges
    ]
    edge_ids = {item["id"]: item for item in travel_doc["segments"]}
    route_notes: list[str] = []
    for route in scenario["routes"]:
        chain = [edge_ids.get(sid) for sid in route["segment_ids"]]
        connected = all(isinstance(item, dict) for item in chain)
        if connected:
            connected = all(
                left["to_id"] == right["from_id"]
                for left, right in zip(chain, chain[1:])
            )
        ends = chain[-1]["to_id"] if connected else "未闭合"
        route_notes.append(
            f"{route['id']} 段数={len(chain)} 闭合={connected} 终点={ends}"
        )
    adapted = adapt_dataset(package)
    probed = plan(read_json(FIXTURE_PATH), adapted)
    notes = [
        f"数据包版本 {sorted(versions)}；POI {len(poi_doc['pois'])} 个，"
        f"室内 {indoor}、室外 {outdoor}，闭馆不入候选 {closed}。",
        f"有向段 {len(travel_doc['segments'])} 条，事实层耗时未知 "
        f"{unknown_duration} 条、票价未知 {unknown_fare} 条。",
        f"按组分摊段 {len(group_edges)} 条，复算分摊 {splits}。",
        f"演示路线 {'；'.join(route_notes)}。",
        f"适配后地点 {len(adapted['pois'])} 个、可用边 {len(adapted['edges'])} 条；"
        f"按地点排列枚举 {probed['explored']} 条，可行 {probed['feasible']} 条，"
        f"缺项 {probed['incomplete']} 条。",
        f"适配数据版本 {adapted['version']}，模拟标记 "
        f"{adapted['is_mock']}，演示时窗 {adapted['demonstration_window']}。",
    ]
    return notes


def _context() -> Context:
    """构造一次回归共用的基准输入。"""
    fixture = read_json(FIXTURE_PATH)
    dataset = demo_dataset()
    room = new_room("r-demo", preference_revision=4)
    result = plan(fixture, dataset)
    batch = publish_batch(fixture, dataset, room)
    return {
        "fixture": fixture,
        "dataset": dataset,
        "room": activate_batch(room, batch),
        "batch": batch,
        "result": result,
    }


def _feasible_ids(batch: Batch) -> list[str]:
    """按批次顺序取当前可行候选编号。"""
    return [
        item["candidate_id"] for item in batch["candidates"]
        if item["status"] == Status.FEASIBLE.value
    ]


def _votes(batch: Batch, pairs: Sequence[tuple[str, str]]) -> list[Vote]:
    """按成员与候选编号成对生成当前票。"""
    return [
        {
            "member_id": mid,
            "candidate_batch_id": batch["candidate_batch_id"],
            "candidate_id": cid,
        }
        for mid, cid in pairs
    ]


def _select_first(
    room: RoomState, batch: Batch
) -> tuple[RoomState, Selection | None, Verdict]:
    """四人投同一条可行候选后由发起人选定。"""
    ids = _feasible_ids(batch)
    votes = _votes(batch, [(mid, ids[0]) for mid in REQUIRED_MEMBER_IDS])
    result = tally(votes, batch)
    return select_candidate(room, batch, result, ids[0])


def _sc_01(ctx: Context) -> Check:
    """正常四人场景：三条以上不同可行路线，逐人费用与排序可核查。"""
    result = ctx["result"]
    feasible = [
        row for row in result["candidates"]
        if row["status"] == Status.FEASIBLE.value
    ]
    ids = [row["candidate_id"] for row in feasible]
    view = contract_batch(ctx["batch"], result)
    per_head = all(
        set(row["trip"]["cost_per_member"]) == set(REQUIRED_MEMBER_IDS)
        for row in feasible
    )
    return _check([
        (len(feasible) >= 3, f"可行候选 {len(feasible)} 条"),
        (len(set(ids)) == len(ids), "候选编号互不重复"),
        (len(result["top"]) == 3, f"前三条 {len(result['top'])} 条"),
        (view["feasible_count"] == len(feasible), "契约可行数与规划一致"),
        (all(row["score"] is not None for row in feasible), "可行候选均已评分"),
        (
            all(len(row["detection"]) == 6 for row in feasible),
            "六字段检测结果齐全",
        ),
        (per_head, "逐人承担额覆盖固定四人"),
        (
            all(item["score"] is not None for item in view["candidates"]
                if item["rule_result"]["status"] == Status.FEASIBLE.value),
            "契约可行候选带 score",
        ),
    ])


def _sc_02(ctx: Context) -> Check:
    """共同窗不存在与返校时间不足，都如实输出无解。"""
    no_common = deepcopy(ctx["fixture"])
    for member in no_common["members"]:
        if member["member_id"] == "m01":
            member["available_windows"] = [{
                "start": "2026-11-21T18:30:00+08:00",
                "end": "2026-11-21T20:00:00+08:00",
            }]
    empty = plan(no_common, ctx["dataset"])
    tight = deepcopy(ctx["fixture"])
    for member in tight["members"]:
        member["available_windows"] = [{
            "start": "2026-11-21T13:00:00+08:00",
            "end": "2026-11-21T13:20:00+08:00",
        }]
    late = plan(tight, ctx["dataset"])
    return _check([
        (empty["explored"] == 0, "共同窗为空时不枚举候选"),
        (empty["feasible"] == 0, "共同窗为空时无可行候选"),
        (bool(empty["shortage"]), "共同窗为空时给出缺口原因"),
        (late["feasible"] == 0, "返校时间不足时无可行候选"),
        (late["incomplete"] > 0, "返校时间不足时按缺项如实输出"),
        (
            any("前置校验原因" in text for text in late["shortage"]),
            "缺口原因列出前置校验码",
        ),
    ])


def _sc_03(ctx: Context) -> Check:
    """预算等号通过，超一分报出成员与数值，原输入不变。"""
    fixture = ctx["fixture"]
    trip = next(
        row["trip"] for row in ctx["result"]["candidates"]
        if row["trip"] is not None
    )
    cap = next(
        member["budget_cap"] for member in fixture["members"]
        if member["member_id"] == "m01"
    )
    equal = deepcopy(trip)
    over = deepcopy(trip)
    equal["cost_per_member"]["m01"] = cap
    over["cost_per_member"]["m01"] = cap + 1
    passed = detect_resolved(fixture, equal)
    rejected = detect_resolved(fixture, over)
    budget = [
        reason for reason in rejected["reasons"]
        if reason["rule_id"] == R_BUD_01
    ]
    return _check([
        (passed["status"] == Status.FEASIBLE.value, "等于上限通过"),
        (rejected["status"] == Status.INFEASIBLE.value, "超一分被拒绝"),
        (len(budget) == 1, "只报一条预算规则原因"),
        (budget[0]["actual"] == cap + 1, "原因带实际金额"),
        (budget[0]["threshold"] == cap, "原因带预算上限"),
        (budget[0]["member_ids"] == ["m01"], "原因指向正确成员"),
        (
            trip["cost_per_member"]["m01"] not in (cap, cap + 1),
            "原行程金额未被改写",
        ),
    ])


def _sc_04(ctx: Context) -> Check:
    """交通与禁忌冲突只过滤相关候选，交通别名与正式码一致。"""
    transport_fixture = deepcopy(ctx["fixture"])
    for member in transport_fixture["members"]:
        if member["member_id"] == "m01":
            member["allowed_transport"] = ["walk"]
    transport_result = plan(transport_fixture, ctx["dataset"])
    transport_rules = {
        reason["rule_id"]
        for row in transport_result["candidates"]
        for reason in (row["detection"] or {}).get("reasons", [])
    }
    taboo_fixture = deepcopy(ctx["fixture"])
    for member in taboo_fixture["members"]:
        if member["member_id"] == "m02":
            member["taboo_tags"] = ["craft"]
    taboo_result = plan(taboo_fixture, ctx["dataset"])
    taboo_rules = {
        reason["rule_id"]
        for row in taboo_result["candidates"]
        for reason in (row["detection"] or {}).get("reasons", [])
    }
    return _check([
        (R_TRANS_01 in transport_rules, "不接受 metro 时命中交通规则"),
        (transport_result["feasible"] == 0, "交通冲突候选全部被过滤"),
        (R_TABOO_01 in taboo_rules, "禁忌命中地点标签"),
        (0 < taboo_result["feasible"] < ctx["result"]["feasible"],
         "禁忌只过滤命中路线，其余仍可行"),
        (
            normalize_transport("bike") == normalize_transport("bicycle"),
            "旧别名 bike 归一到 bicycle",
        ),
    ])


def _sc_05(ctx: Context) -> Check:
    """营业未知、价格未知、缺返程都补项，不虚构数据。"""
    unknown_open = deepcopy(ctx["dataset"])
    bad_id = str(unknown_open["pois"][0]["id"])
    unknown_open["pois"][0]["opening_hours"] = None
    unknown_cost = deepcopy(ctx["dataset"])
    unknown_cost["pois"][0]["cost_cents"] = None
    no_return = deepcopy(ctx["dataset"])
    no_return["edges"] = [
        edge for edge in no_return["edges"]
        if edge["to_id"] != "campus"
    ]
    cases = [
        ("营业未知", plan(ctx["fixture"], unknown_open),
         "opening_unknown", bad_id),
        ("价格未知", plan(ctx["fixture"], unknown_cost),
         "unknown_field", bad_id),
        ("缺返程", plan(ctx["fixture"], no_return), "missing_edge", None),
    ]
    pairs: list[tuple[bool, str]] = []
    for label, result, code, affected_id in cases:
        codes = {
            issue["code"] for row in result["candidates"]
            for issue in row["precheck"]
        }
        affected = [
            row for row in result["candidates"]
            if affected_id is None or affected_id in row["route"]
        ]
        pairs.append((code in codes, f"{label}：前置校验码 {code}"))
        pairs.append((
            bool(affected)
            and all(row["status"] != Status.FEASIBLE.value
                    for row in affected),
            f"{label}：受影响路线不判可行",
        ))
        pairs.append((
            all(row["score"] is None and row["detection"] is None
                for row in affected),
            f"{label}：缺项候选不评分、不进检测器",
        ))
        pairs.append((
            all(row["precheck"] and all(
                issue["field"] and issue["message"]
                for issue in row["precheck"]
            ) for row in affected),
            f"{label}：逐条缺项带字段与原因",
        ))
    pairs.append((
        cases[2][1]["feasible"] == 0,
        "缺返程：整批无可行候选",
    ))
    return _check(pairs)


def _sc_06(ctx: Context) -> Check:
    """无兴趣取中性 0.5，四人等权；明显偏好差异保留分项。"""
    flat = deepcopy(ctx["fixture"])
    for member in flat["members"]:
        member["interest_weight"] = {}
        member["interest_tags"] = []
    flat_result = plan(flat, ctx["dataset"])
    details = [
        row["score"] for row in flat_result["candidates"]
        if row["score"] is not None
    ]
    flat_batch = publish_batch(flat, ctx["dataset"], ctx["room"])
    view = contract_batch(flat_batch, flat_result)
    neutral_views = [
        item for candidate in view["candidates"]
        if candidate["score"] is not None
        for item in candidate["score"]["members"].values()
    ]
    base = ctx["result"]["candidates"][0]["score"]
    shapes = {
        (tuple(item["hit"]), tuple(item["miss"]))
        for item in base["per_member"].values()
    }
    return _check([
        (bool(details), "无兴趣样例仍产生可行候选"),
        (
            all(item["neutral"] for detail in details
                for item in detail["per_member"].values()),
            "四人均标记中性",
        ),
        (all(detail["mean"] == 0.5 for detail in details), "群体分为 0.5"),
        (all(detail["min"] == 0.5 for detail in details), "最低成员分为 0.5"),
        (
            bool(neutral_views) and all(item["used_neutral_score"]
                                        for item in neutral_views),
            "契约投影带中性标记",
        ),
        (len(shapes) > 1, "原样例四人命中与未命中不完全相同"),
        (base["mean"] != base["min"], "原样例群体分与最低分不同"),
    ])


def _sc_07(ctx: Context) -> Check:
    """同分按编号升序；录入顺序改变时排序与顺序无关指纹不变。"""
    scored = next(
        row for row in ctx["result"]["candidates"]
        if row["score"] is not None
    )
    twin = deepcopy(scored)
    twin["candidate_id"] = "w2-zzzzzzzz"
    keys = [sort_key(scored), sort_key(twin)]
    reversed_data = deepcopy(ctx["dataset"])
    reversed_data["pois"] = list(reversed(reversed_data["pois"]))
    reordered = plan(ctx["fixture"], reversed_data)
    base_ids = [row["candidate_id"] for row in ctx["result"]["top"]]
    new_ids = [row["candidate_id"] for row in reordered["top"]]
    base_scored = sorted(
        (row["candidate_id"], row["score"]["mean_exact"])
        for row in ctx["result"]["candidates"]
        if row["score"] is not None
    )
    new_scored = sorted(
        (row["candidate_id"], row["score"]["mean_exact"])
        for row in reordered["candidates"]
        if row["score"] is not None
    )
    return _check([
        (keys[0][0] == keys[1][0] and keys[0][1] == keys[1][1],
         "两条候选精确分数相同"),
        (sorted([twin, scored], key=sort_key)[0]["candidate_id"]
         == scored["candidate_id"], "同分按候选编号升序"),
        (base_ids == new_ids, "录入顺序改变后前三条不变"),
        (base_scored == new_scored, "录入顺序改变后逐条评分不变"),
        (
            order_free_fingerprint(reordered)
            == order_free_fingerprint(ctx["result"]),
            "顺序无关指纹一致",
        ),
    ])


def _sc_08(ctx: Context) -> Check:
    """同一成员重试与改投只保留一张当前票，零票候选仍在计数。"""
    batch = ctx["batch"]
    ids = _feasible_ids(batch)
    vote = {
        "member_id": "m01",
        "candidate_batch_id": batch["candidate_batch_id"],
        "candidate_id": ids[0],
    }
    votes, first = cast_vote([], vote, batch)
    votes, repeated = cast_vote(votes, vote, batch)
    changed = dict(vote, candidate_id=ids[1])
    votes, switched = cast_vote(votes, changed, batch)
    result = tally(votes, batch)
    return _check([
        (first["ok"] and repeated["ok"] and switched["ok"],
         "三次提交均通过"),
        (len(votes) == 1, f"当前票只有 {len(votes)} 张"),
        (result["counts"][ids[0]] == 0, "重复提交不增票"),
        (result["counts"][ids[1]] == 1, "改投覆盖原票"),
        (result["voter_ids"] == ["m01"], "投票人数不超四人"),
        (len(result["counts"]) == len(ids), "零票候选也在计数中"),
        (
            map_error(cast_vote(votes, vote, batch, frozen=True)[1]["code"])
            == "INVALID_PHASE",
            "冻结后改投映射到 INVALID_PHASE",
        ),
    ])


def _sc_09(ctx: Context) -> Check:
    """票数并列时先按已公布群体分，再按候选编号取推荐。"""
    batch = deepcopy(ctx["batch"])
    ids = _feasible_ids(batch)
    first, second = ids[0], ids[1]
    by_id = {item["candidate_id"]: item for item in batch["candidates"]}
    by_id[first]["mean_exact"] = "1"
    by_id[second]["mean_exact"] = "1/2"
    pairs = [
        ("m01", first), ("m02", first),
        ("m03", second), ("m04", second),
    ]
    weighted = tally(_votes(batch, pairs), batch)
    by_id[first]["mean_exact"] = "1/2"
    tied = tally(_votes(batch, pairs), batch)
    return _check([
        (weighted["counts"][first] == 2 and weighted["counts"][second] == 2,
         "票数二比二并列"),
        (weighted["recommended_candidate_id"] == first,
         "同票按已公布群体分取推荐"),
        (by_id[first]["mean_exact"] == by_id[second]["mean_exact"],
         "两条候选群体分相同"),
        (tied["recommended_candidate_id"] == min(first, second),
         "分数也相同时按候选编号升序"),
        (weighted["complete"] and tied["complete"], "四人均已投票"),
    ])


def _sc_10(ctx: Context) -> Check:
    """改预算并 reopen 后旧票被拒，新批次按最新四份输入生成。"""
    room, selection, first_verdict = _select_first(ctx["room"], ctx["batch"])
    reopened = reopen(room)
    changed = deepcopy(ctx["fixture"])
    for member in changed["members"]:
        if member["member_id"] == "m04":
            member["budget_cap"] = 2800
    new_batch = publish_batch(changed, ctx["dataset"], reopened)
    new_room = activate_batch(reopened, new_batch)
    old_vote = check_batch(ctx["batch"]["candidate_batch_id"], new_room)
    new_room, new_selection, second_verdict = _select_first(
        new_room, new_batch
    )
    old_confirmation = check_plan_version(
        {"candidate_id": selection["candidate_id"], "version": "v1"},
        new_room,
    )
    return _check([
        (first_verdict["ok"] and second_verdict["ok"], "两次选定均通过"),
        (selection["version"] == "v1", "首次选定为 v1"),
        (new_selection["version"] == "v2", "重规划后选定为 v2"),
        (
            new_batch["candidate_batch_id"]
            != ctx["batch"]["candidate_batch_id"],
            "批次编号不复用",
        ),
        (new_batch["input_hash"] != ctx["batch"]["input_hash"],
         "整体输入指纹随预算变化"),
        (
            new_batch["candidates"][0]["input_fingerprint"]
            != new_batch["input_hash"],
            "检测输入指纹未被整体输入指纹替换",
        ),
        (map_error(old_vote["code"]) == "STALE_CANDIDATE_BATCH",
         "旧批次票映射到 STALE_CANDIDATE_BATCH"),
        (map_error(old_confirmation["code"]) == "STALE_PLAN_VERSION",
         "旧版本确认映射到 STALE_PLAN_VERSION"),
        (
            len(_feasible_ids(new_batch)) <= len(_feasible_ids(ctx["batch"])),
            "新批次可行数按最新预算收敛",
        ),
    ])


def _sc_11(ctx: Context) -> Check:
    """偏好修订、数据版本与输入指纹变化都让晚到规划结果作废。"""
    batch = ctx["batch"]
    request = {
        "preference_revision": batch["preference_revision"],
        "dataset_version": batch["dataset_version"],
        "input_hash": batch["input_hash"],
    }
    current = check_plan_result(request, ctx["room"])
    revision = check_plan_result(
        dict(request, preference_revision=99), ctx["room"]
    )
    dataset = check_plan_result(
        dict(request, dataset_version="lzu-poi-1.0.0"), ctx["room"]
    )
    late = check_plan_result(dict(request, input_hash="late"), ctx["room"])
    room, selection, _ = _select_first(ctx["room"], batch)
    old = check_plan_version(
        {"candidate_id": selection["candidate_id"], "version": "v0"},
        room,
    )
    fresh = check_plan_version(
        {"candidate_id": selection["candidate_id"],
         "version": selection["version"]},
        room,
    )
    return _check([
        (current["ok"], "同版本的规划结果接收"),
        (
            all(map_error(item["code"]) == "STALE_PLANNING_INPUT"
                for item in (revision, dataset, late)),
            "三类晚到结果都映射到 STALE_PLANNING_INPUT",
        ),
        (map_error(old["code"]) == "STALE_PLAN_VERSION",
         "旧版本确认被拒绝"),
        (fresh["ok"], "当前版本确认通过"),
        (
            batch["candidates"][0]["input_fingerprint"]
            != batch["input_hash"],
            "五字段中两个指纹彼此独立",
        ),
    ])


def _sc_12(ctx: Context) -> Check:
    """少量候选与全部失败都按实际数量返回，票不会把不可行变可行。"""
    small = plan(ctx["fixture"], ctx["dataset"], max_routes=1)
    unknown = deepcopy(ctx["dataset"])
    for poi in unknown["pois"]:
        poi["opening_hours"] = None
    failed = plan(ctx["fixture"], unknown)
    failed_batch = publish_batch(ctx["fixture"], unknown, ctx["room"])
    empty_tally = tally([], failed_batch)
    first = failed_batch["candidates"][0]["candidate_id"]
    rejected = cast_vote(
        [],
        {
            "member_id": "m01",
            "candidate_batch_id": failed_batch["candidate_batch_id"],
            "candidate_id": first,
        },
        failed_batch,
    )
    return _check([
        (small["explored"] == 1, "枚举上限为一时只产生一条"),
        (len(small["top"]) == small["feasible"], "不复制路线凑数"),
        (
            any("少于" in text for text in small["shortage"]),
            "少量候选给出数量说明",
        ),
        (failed["feasible"] == 0, "全部失败时无可行候选"),
        (failed["scored"] == 0, "全部失败时不评分"),
        (any("待补字段" in text or "缺项" in text
             for text in failed["shortage"]), "失败原因指向待补字段"),
        (empty_tally["recommended_candidate_id"] is None,
         "无可行候选时推荐为空"),
        (
            map_error(rejected[1]["code"]) == "CANDIDATE_NOT_FEASIBLE",
            "缺项候选投票映射到 CANDIDATE_NOT_FEASIBLE",
        ),
    ])


SCENARIOS: tuple[ScenarioSpec, ...] = (
    {
        "scenario_id": "SC-01",
        "focus": "正常四人、三条以上可行路线",
        "expected": "三条以上不同可行候选，逐人费用与排序理由可核查",
        "run": _sc_01,
    },
    {
        "scenario_id": "SC-02",
        "focus": "共同窗不存在或返校时间不足",
        "expected": "实际无解，指出正确成员或节点",
        "run": _sc_02,
    },
    {
        "scenario_id": "SC-03",
        "focus": "预算等号与超一分",
        "expected": "临界通过，超一分报出成员与数值，原输入保留",
        "run": _sc_03,
    },
    {
        "scenario_id": "SC-04",
        "focus": "禁忌或交通冲突",
        "expected": "相关候选被过滤，别名与正式码一致",
        "run": _sc_04,
    },
    {
        "scenario_id": "SC-05",
        "focus": "缺返程、营业或价格未知",
        "expected": "补项而不虚构数据，结果可解释",
        "run": _sc_05,
    },
    {
        "scenario_id": "SC-06",
        "focus": "无兴趣与明显偏好差异",
        "expected": "中性 0.5、四人等权和分项一致",
        "run": _sc_06,
    },
    {
        "scenario_id": "SC-07",
        "focus": "候选评分同分、输入顺序改变",
        "expected": "并列结果确定，重复运行一致",
        "run": _sc_07,
    },
    {
        "scenario_id": "SC-08",
        "focus": "同一成员重试投票与改投",
        "expected": "总投票人数不超四，当前票替换",
        "run": _sc_08,
    },
    {
        "scenario_id": "SC-09",
        "focus": "票数并列",
        "expected": "已公布群体分再按编号得到相同推荐",
        "run": _sc_09,
    },
    {
        "scenario_id": "SC-10",
        "focus": "改预算并 reopen 重规划",
        "expected": "旧批票与选择拒绝，新批按最新四份输入生成",
        "run": _sc_10,
    },
    {
        "scenario_id": "SC-11",
        "focus": "规划晚到与旧版本确认",
        "expected": "输入修订不符的结果作废，旧确认不锁新版本",
        "run": _sc_11,
    },
    {
        "scenario_id": "SC-12",
        "focus": "全部失败或只有少量可行候选",
        "expected": "输出实际条数与原因，票不会把不可行变可行",
        "run": _sc_12,
    },
)


def regression_fingerprint(
    scenarios: Sequence[ScenarioResult], notes: Sequence[str]
) -> str:
    """只收版本、场景结论与边界说明，证明同输入同结果。"""
    return fingerprint({
        "regression_version": REGRESSION_VERSION,
        "contract_version": CONTRACT_VERSION,
        "planner_version": BASELINE_VERSION,
        "scoring_version": SCORING_VERSION,
        "decision_version": DECISION_VERSION,
        "scenarios": [
            {"scenario_id": item["scenario_id"], "ok": item["ok"]}
            for item in scenarios
        ],
        "notes": list(notes),
    })


def run_regression(*, data_root: str | Path | None = None) -> RegressionResult:
    """跑十二个固定场景；给了数据包根目录就附加核对结果。"""
    context = _context()
    results: list[ScenarioResult] = []
    for spec in SCENARIOS:
        check = spec["run"](context)
        results.append({
            "scenario_id": spec["scenario_id"],
            "focus": spec["focus"],
            "expected": spec["expected"],
            "ok": check["ok"],
            "evidence": check["evidence"],
        })
    notes = list(BOUNDARY_NOTES)
    package_version = "未提供"
    if data_root is not None:
        package = load_package(data_root)
        package_version = str(package["poi"]["data_version"])
        notes.extend(check_data_package(data_root))
    passed = sum(1 for item in results if item["ok"])
    return {
        "regression_version": REGRESSION_VERSION,
        "contract_version": CONTRACT_VERSION,
        "planner_version": BASELINE_VERSION,
        "scoring_version": SCORING_VERSION,
        "decision_version": DECISION_VERSION,
        "fixture_version": str(context["fixture"]["fixture_version"]),
        "dataset_version": context["result"]["dataset_version"],
        "package_version": package_version,
        "scenarios": results,
        "passed": passed,
        "failed": len(results) - passed,
        "notes": notes,
        "regression_fingerprint": regression_fingerprint(results, notes),
    }


def _print_result(result: RegressionResult) -> None:
    """把可复跑证据打印成报告可用的文本。"""
    print(
        f"回归版本 {result['regression_version']} | 契约 "
        f"{result['contract_version']} | 规划 {result['planner_version']} "
        f"| 评分 {result['scoring_version']} "
        f"| 决策 {result['decision_version']}"
    )
    print(
        f"固定样例 {result['fixture_version']} | 规划数据 "
        f"{result['dataset_version']} | 数据包 {result['package_version']}"
    )
    for item in result["scenarios"]:
        state = "PASS" if item["ok"] else "FAIL"
        print(
            f"[{state}] {item['scenario_id']} {item['focus']}"
        )
        for text in item["evidence"][:4]:
            print(f"    {text}")
    print(
        f"通过 {result['passed']}/{len(result['scenarios'])} | "
        f"指纹 {result['regression_fingerprint']}"
    )
    print("边界与待办：")
    for text in result["notes"]:
        print(f"  {text}")


def _parse_args(args: Sequence[str]) -> tuple[str | None, bool]:
    """只接受 --data-root 与 --json，其余参数直接报用法。"""
    data_root: str | None = None
    as_json = False
    index = 0
    while index < len(args):
        item = args[index]
        if item == "--json":
            as_json = True
        elif item == "--data-root" and index + 1 < len(args):
            data_root = args[index + 1]
            index += 1
        else:
            raise SystemExit(
                "用法：python -m algorithm.week3_regression "
                "[--data-root <仓库根目录>] [--json]"
            )
        index += 1
    return data_root, as_json


def main(argv: Sequence[str] | None = None) -> int:
    """可执行入口；全部场景通过返回 0，否则返回 1。"""
    args = list(sys.argv[1:] if argv is None else argv)
    data_root, as_json = _parse_args(args)
    result = run_regression(data_root=data_root)
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_result(result)
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
