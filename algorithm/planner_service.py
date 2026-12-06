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
from pathlib import Path
from typing import Any, TypedDict

from algorithm.conflict_detector import Status, fingerprint
from algorithm.planner_baseline import BASELINE_VERSION, plan
from algorithm.week3_regression import (
    adapt_dataset,
    contract_batch,
    load_package,
)

SERVICE_VERSION = "planner-service-0.1"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_ROOT = ROOT
PLAN_LIMITS = {"max_stops": 2, "max_routes": 24, "top_n": 3}
BATCH_HEAD = "service-batch-"
COLLECTION_ROUND = 1


class PlanningUnavailable(Exception):
    """数据包不可读、版本不一致或成员资料不完整时拒绝生成。"""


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
    if len(set(ids)) != 4:
        raise PlanningUnavailable("成员标识重复")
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
    """把房间偏好投影成检测器认识的 fixture，字段原样保留。"""
    return {
        "fixture_version": version,
        "timezone": timezone,
        "trip_date": trip_date,
        "members": deepcopy(list(members)),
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
            for row in result["candidates"]
        ],
        "shortage": list(result["shortage"]),
        "baseline_fingerprint": result["baseline_fingerprint"],
        "is_mock": bool(result["is_mock"]),
        "note": result["note"],
    }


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
    package = _package_of(pool, DEFAULT_DATA_ROOT)
    version = str(package["poi"]["data_version"])
    fixture = build_fixture(rows, trip_date, timezone, version)
    result = plan(fixture, adapt_dataset(package), **PLAN_LIMITS)
    feasible = result["feasible"]
    if feasible == 0 and not result["shortage"]:
        raise PlanningUnavailable("没有可行候选也没有缺口说明")
    batch = _make_batch(fixture, package, result)
    view = contract_batch(
        batch, result,
        collection_round=COLLECTION_ROUND,
        planner_version=BASELINE_VERSION,
    )
    if feasible >= 3:
        summary = None
    else:
        summary = f"当前有 {feasible} 个可行候选。"
        if result["shortage"]:
            summary += " ".join(result["shortage"])
    return deepcopy(view["candidates"]), summary


def build_service_result(
    request: Mapping[str, Any],
    *,
    data_root: str | Path = DEFAULT_DATA_ROOT,
) -> ServiceResult:
    """离线入口：接收完整请求，返回批次元数据和指纹供报告记录。"""
    check_members(request.get("members"))
    if not isinstance(request.get("trip_date"), str):
        raise PlanningUnavailable("出行日期缺失")
    if not isinstance(request.get("timezone"), str):
        raise PlanningUnavailable("时区缺失")
    package = load_package(data_root)
    fixture = build_fixture(
        request["members"], request["trip_date"], request["timezone"],
        str(package["poi"]["data_version"]))
    result = plan(fixture, adapt_dataset(package), **PLAN_LIMITS)
    batch = _make_batch(fixture, package, result)
    view = contract_batch(
        batch, result,
        collection_round=COLLECTION_ROUND,
        planner_version=BASELINE_VERSION,
    )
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
