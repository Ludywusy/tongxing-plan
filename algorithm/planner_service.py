"""规划服务入口：把房间四份偏好与数据包转成可发布的候选列表。

A 的服务端可把 generate_candidates 的导入换到本模块，签名与返回
与 backend.rules_adapter 一致。候选字段按 docs/api-contract.md 第 2.7 节
投影，rule_result 六字段来自检测器，不被整体规划 hash 替换。
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

from algorithm.conflict_detector import REQUIRED_MEMBER_IDS, Status, fingerprint, parse_time
from algorithm.planner_baseline import BASELINE_VERSION, BaselineResult, CandidateRow, plan
from algorithm.week3_regression import (
    adapt_dataset,
    contract_batch,
    load_package,
    published,
)

SERVICE_VERSION = "planner-service-0.1"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_ROOT = ROOT
PLAN_LIMITS = {"max_stops": 2, "max_routes": 144, "top_n": 3}
BATCH_HEAD = "service-batch-"
COLLECTION_ROUND = 1


class PlanningUnavailable(Exception):
    """数据包不可读、版本不一致或成员资料不完整时拒绝生成。"""


class _UnsupportedDemoDate(PlanningUnavailable):
    """房间出行日期没有对应的模拟交通数据。"""


class ServiceRequest(TypedDict):
    trip_date: str
    timezone: str
    members: list[dict[str, Any]]


class ServiceResult(TypedDict):
    candidate_batch: dict[str, Any]
    candidates: list[dict[str, Any]]
    planner_version: str
    service_version: str
    baseline_fingerprint: str
    service_fingerprint: str
    note: str


__all__ = [
    "SERVICE_VERSION",
    "DEFAULT_DATA_ROOT",
    "PLAN_LIMITS",
    "PlanningUnavailable",
    "ServiceRequest",
    "ServiceResult",
    "check_members",
    "build_fixture",
    "generate_candidates",
    "build_service_result",
    "service_fingerprint",
    "load_request",
    "main",
]


def check_members(members: Any) -> list[dict[str, Any]]:
    """校验四份已提交偏好；只检查形状，不替成员补任何字段。"""
    if not isinstance(members, Sequence) or isinstance(members, str):
        raise PlanningUnavailable("成员资料不是列表")
    rows = list(members)
    if len(rows) != 4:
        raise PlanningUnavailable("需要四份已提交偏好")
    ids = [
        row.get("member_id") if isinstance(row, Mapping) else None
        for row in rows
    ]
    if any(not isinstance(mid, str) or not mid for mid in ids):
        raise PlanningUnavailable("成员标识缺失")
    if set(ids) != set(REQUIRED_MEMBER_IDS):
        raise PlanningUnavailable("需要四个不同的房间成员标识")
    return deepcopy(rows)


def _package_of(pool: Any, data_root: str | Path) -> Mapping[str, Any]:
    """优先用已载入的数据包；裸字典、CandidatePool 或缺省都能接。"""
    if isinstance(pool, Mapping):
        inner = pool.get("package")
        if isinstance(inner, Mapping):
            return inner
        if "poi" in pool and "travel_times" in pool:
            return pool
        if not pool:
            return load_package(data_root)
    else:
        inner = getattr(pool, "package", None)
        if isinstance(inner, Mapping):
            return inner
        if pool is None:
            return load_package(data_root)
    raise PlanningUnavailable("数据包不可读")


def build_fixture(
    members: Sequence[Mapping[str, Any]],
    trip_date: str,
    timezone: str,
    version: str,
) -> dict[str, Any]:
    """把房间偏好投影成检测器认识的 fixture。"""
    rows = [deepcopy(dict(member)) for member in members]
    for row in rows:
        weights = {tag: 1 for tag in row.get("interest_tags", [])}
        weights.update(row.get("interest_weight", {}))
        row["interest_weight"] = weights
    return {
        "fixture_version": version,
        "timezone": timezone,
        "trip_date": trip_date,
        "members": rows,
    }


def _batch_id(fixture: Mapping[str, Any], package: Mapping[str, Any]) -> str:
    """批次标识按输入指纹派生，偏好修订与数据版本都不参与。"""
    payload = json.dumps(
        [fixture, package["poi"]["data_version"]],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return BATCH_HEAD + fingerprint(payload)[:8]


def _make_batch(
    fixture: Mapping[str, Any],
    package: Mapping[str, Any],
    result: Mapping[str, Any],
    candidates: Sequence[CandidateRow],
) -> dict[str, Any]:
    """按规划结果构造批次；外部投影只取这里组装好的候选。"""
    version = str(package["poi"]["data_version"])
    return {
        "candidate_batch_id": _batch_id(fixture, package),
        "preference_revision": COLLECTION_ROUND,
        "input_hash": fingerprint([fixture, package]),
        "dataset_version": version,
        "fixture_version": version,
        "planning_version": BASELINE_VERSION,
        "publish_seq": COLLECTION_ROUND,
        "candidates": [
            {
                "candidate_id": row["candidate_id"],
                "status": row["status"],
                "mean_exact": row["score"]["mean_exact"]
                if row["score"] else None,
                "min_exact": row["score"]["min_exact"]
                if row["score"] else None,
                "input_fingerprint": row["detection"]["input_fingerprint"]
                if isinstance(row["detection"], Mapping) else "",
            }
            for row in candidates
        ],
        "shortage": list(result["shortage"]),
        "baseline_fingerprint": result["baseline_fingerprint"],
        "is_mock": bool(result["is_mock"]),
        "note": result["note"],
    }


def _prepare_candidates(
    candidates: list[dict[str, Any]],
    rows: Sequence[CandidateRow],
    poi: Mapping[str, Any],
    zone: ZoneInfo,
) -> None:
    origin = poi["origin"]
    names = {place["id"]: place["name"] for place in [origin, *poi["pois"]]}
    public_tags = {place[key] for place in poi["pois"] for key in ("category", "environment")}
    reviewed_at = datetime.fromisoformat(poi["reviewed_on"]).replace(tzinfo=zone).isoformat()
    for candidate, row in zip(candidates, rows, strict=True):
        route_names = [names[pid] for pid in row["route"]]
        candidate["display_name"] = " → ".join(route_names)
        source = candidate["source"]
        source["retrieved_at"] = reviewed_at
        if candidate["nodes"]:
            labels = []
            previous = origin["name"]
            for stop in route_names:
                labels.extend([f"{previous} → {stop}", stop])
                previous = stop
            labels.append(f"{previous} → {origin['name']}")
            for node, label in zip(candidate["nodes"], labels, strict=True):
                node.update(display_name=label, source=source)
            # 使用枚举器的原始 ID，端上无需从中文展示名反推地点和有向路段。
            stops = [origin["id"], *row["route"], origin["id"]]
            for index, node in enumerate(candidate["nodes"]):
                leg = index // 2
                if node["kind"] == "transit":
                    node.update(from_id=stops[leg], to_id=stops[leg + 1])
                else:
                    node["place_id"] = stops[leg + 1]
        if candidate["score"]:
            for member_score in candidate["score"]["members"].values():
                for field in ("matched_tags", "unmatched_tags"):
                    member_score[field] = [tag for tag in member_score[field] if tag in public_tags]


def _published_order(row: CandidateRow) -> tuple:
    score = row["score"]
    if score is None:
        return 1, row["status"] != Status.INFEASIBLE.value, row["candidate_id"]
    return (
        0, -published(Fraction(score["mean_exact"])), -published(Fraction(score["min_exact"])),
        score["duration_minutes"], score["total_cost_cents"], row["candidate_id"],
    )


def _plan_batch(
    package: Mapping[str, Any],
    trip_date: str,
    timezone: str,
    members: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        scenario = package["demo_routes"]
        scenario_date = scenario["scenario_date"]
        if trip_date != scenario_date:
            raise _UnsupportedDemoDate(f"模拟交通数据仅适用于 {scenario_date}。")
        version = str(package["poi"]["data_version"])
        if any(document["data_version"] != version for document in package.values()):
            raise PlanningUnavailable("规划数据包版本不一致")
        zone = ZoneInfo(timezone)
        start, end = (
            parse_time(scenario[field]).astimezone(zone) for field in ("start", "return_by")
        )
        if str(start.date()) != scenario_date or str(end.date()) != scenario_date or start >= end:
            raise PlanningUnavailable("模拟交通数据有效时段不合法")
        fixture = build_fixture(members, trip_date, timezone, version)
        dataset = adapt_dataset(package, include_group_fares=True)
        result: BaselineResult = plan(fixture, dataset, **PLAN_LIMITS, planning_window=(start, end))
        chosen = sorted(result["candidates"], key=_published_order)[:PLAN_LIMITS["top_n"]]
        batch = _make_batch(fixture, package, result, chosen)
        view = contract_batch(
            batch, result, collection_round=COLLECTION_ROUND, planner_version=BASELINE_VERSION,
        )
        _prepare_candidates(view["candidates"], chosen, package["poi"], zone)
        view["summary_message"] = None
        if result["feasible"] < PLAN_LIMITS["top_n"]:
            view["summary_message"] = " ".join([
                f"当前有 {result['feasible']} 个可行候选。", *result["shortage"],
            ])
        return batch, view
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        raise PlanningUnavailable("规划数据或房间偏好格式不合法") from exc


def generate_candidates(
    pool: Any,
    trip_date: str,
    timezone: str,
    members: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], str | None]:
    """与 A 的同签名入口：返回候选列表和候选不足说明。"""
    rows = check_members(members)
    if not isinstance(trip_date, str) or not trip_date:
        raise PlanningUnavailable("出行日期缺失")
    if not isinstance(timezone, str) or not timezone:
        raise PlanningUnavailable("时区缺失")
    try:
        package = _package_of(pool, DEFAULT_DATA_ROOT)
        _, view = _plan_batch(package, trip_date, timezone, rows)
    except _UnsupportedDemoDate as exc:
        return [], f"当前有 0 个可行候选。{exc}"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PlanningUnavailable("规划数据包不可读") from exc
    return view["candidates"], view["summary_message"]


def build_service_result(
    request: Mapping[str, Any],
    *,
    data_root: str | Path = DEFAULT_DATA_ROOT,
) -> ServiceResult:
    """离线入口：接收完整请求，返回批次元数据和指纹供报告记录。"""
    rows = check_members(request.get("members"))
    if not isinstance(request.get("trip_date"), str):
        raise PlanningUnavailable("出行日期缺失")
    if not isinstance(request.get("timezone"), str):
        raise PlanningUnavailable("时区缺失")
    package = load_package(data_root)
    batch, view = _plan_batch(package, request["trip_date"], request["timezone"], rows)
    result = ServiceResult(
        candidate_batch=view,
        candidates=deepcopy(view["candidates"]),
        planner_version=BASELINE_VERSION,
        service_version=SERVICE_VERSION,
        baseline_fingerprint=batch["baseline_fingerprint"],
        service_fingerprint="",
        note="纯计算入口，权限、阶段与写入由服务端负责。",
    )
    result["service_fingerprint"] = service_fingerprint(result)
    return result


def service_fingerprint(result: Mapping[str, Any]) -> str:
    """对版本、批次标识、输入指纹、可行数与缺口取指纹。"""
    batch = result["candidate_batch"]
    payload = {
        "service_version": result["service_version"],
        "batch_id": batch["candidate_batch_id"],
        "input_hash": batch["input_hash"],
        "dataset_version": batch["dataset_version"],
        "baseline_fingerprint": result["baseline_fingerprint"],
        "feasible": batch["feasible_count"],
        "shortage": batch["shortage"],
    }
    return fingerprint(payload)


def load_request(path: str | Path) -> ServiceRequest:
    """从 JSON 文件读出 trip_date、timezone 与 members。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    check_members(raw.get("members"))
    return ServiceRequest(
        trip_date=raw["trip_date"],
        timezone=raw["timezone"],
        members=deepcopy(list(raw["members"])),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """命令行入口：python -m algorithm.planner_service request.json。"""
    args = list(sys.argv[1:]) if argv is None else list(argv)
    data_root: str | Path = DEFAULT_DATA_ROOT
    if "--data-root" in args:
        index = args.index("--data-root")
        if index + 1 >= len(args):
            print("用法: python -m algorithm.planner_service "
                  "[--data-root PATH] request.json", file=sys.stderr)
            return 2
        data_root = args[index + 1]
        del args[index:index + 2]
    if len(args) != 1:
        print("用法: python -m algorithm.planner_service "
              "[--data-root PATH] request.json", file=sys.stderr)
        return 2
    try:
        request = load_request(args[0])
        result = build_service_result(request, data_root=data_root)
    except (OSError, ValueError, KeyError, TypeError,
            PlanningUnavailable) as exc:
        print(f"规划失败: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
