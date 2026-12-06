"""导出第三周固定场景集，供 A、B、C 共审与服务集成复跑。

场景编号与回归脚本的十二项断言一一对应。成员输入取自固定样例，
数据版本与批次取自真实运行结果，预期与拒绝原因按第三周契约填写。
涉及服务端阶段的断言只标注归属，不在本模块判定。
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from typing import Any, TypedDict

from algorithm.decision import BASELINE_VERSION as PLANNER_VERSION
from algorithm.week3_regression import (
    CONTRACT_VERSION,
    FIXTURE_PATH,
    REGRESSION_VERSION,
    SCENARIOS,
    run_regression,
)
from algorithm.planner_baseline import BASELINE_VERSION, read_json

SCENARIO_VERSION = "week3-scenarios-0.1"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "fixtures" / "week3-scenarios.json"


class ScenarioOperation(TypedDict):
    layer: str
    action: str
    detail: str
    owner: str


class ScenarioEntry(TypedDict):
    scenario_id: str
    focus: str
    expected: str
    fixture_version: str
    dataset_version: str
    planner_version: str
    input: dict[str, Any]
    operations: list[ScenarioOperation]
    expected_result: dict[str, Any]
    rejection_reason: str
    service_assertion: str
    ui_hint: str
    algorithm_assertion: bool
    evidence: list[str]


class ScenarioSet(TypedDict):
    scenario_set_version: str
    regression_version: str
    contract_version: str
    fixture_version: str
    dataset_version: str
    planner_version: str
    scoring_version: str
    decision_version: str
    regression_fingerprint: str
    passed: int
    failed: int
    scenarios: list[ScenarioEntry]
    review: dict[str, str]


__all__ = [
    "SCENARIO_VERSION",
    "DEFAULT_OUT",
    "ScenarioOperation",
    "ScenarioEntry",
    "ScenarioSet",
    "member_inputs",
    "operations_for",
    "expected_result_for",
    "rejection_reason_for",
    "service_assertion_for",
    "ui_hint_for",
    "build_scenarios",
    "write_scenarios",
    "scenario_fingerprint",
    "main",
]


def _member_inputs(members: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    keys = (
        "member_id", "display_name", "available_windows", "budget_cap",
        "budget_basis", "allowed_transport", "taboo_tags", "interest_tags",
        "interest_weight",
    )
    return [
        {key: deepcopy(member[key]) for key in keys if key in member}
        for member in members
    ]


def member_inputs() -> list[dict[str, Any]]:
    """固定四人的原始表单字段，不补默认值。"""
    fixture = read_json(FIXTURE_PATH)
    return _member_inputs(fixture["members"])


def operations_for(scenario_id: str) -> list[ScenarioOperation]:
    """把场景的实际操作拆成可复跑的步骤。"""
    base = "python -m algorithm.week3_regression"
    rows: dict[str, list[tuple[str, str, str, str]]] = {
        "SC-01": [
            ("algorithm", "plan", "固定四人输入，枚举整程路线并评分排序", "B"),
            ("contract", "project", "把候选投影成候选批次与逐人评分", "B"),
        ],
        "SC-02": [
            ("algorithm", "edit_input", "m01 可用窗改为 18:30–20:00，其余不变", "B"),
            ("algorithm", "plan", "共同窗为空时不枚举候选", "B"),
            ("algorithm", "edit_input", "四人窗统一压缩到 13:00–13:20", "B"),
            ("algorithm", "plan", "返校超出共同窗时按缺项输出", "B"),
        ],
        "SC-03": [
            ("algorithm", "edit_cost", "取可行候选，把 m01 承担额改成预算上限", "B"),
            ("algorithm", "detect", "等号预算应通过", "B"),
            ("algorithm", "edit_cost", "把同一承担额加一分", "B"),
            ("algorithm", "detect", "超一分报出成员与阈值，原输入不变", "B"),
        ],
        "SC-04": [
            ("algorithm", "edit_input", "m01 的交通方式只保留 walk", "B"),
            ("algorithm", "plan", "交通冲突候选全部过滤", "B"),
            ("algorithm", "edit_input", "m02 的禁忌改为 craft", "B"),
            ("algorithm", "plan", "只过滤命中路线", "B"),
            ("algorithm", "normalize", "bike 与 bicycle 归一结果一致", "B"),
        ],
        "SC-05": [
            ("algorithm", "edit_data", "首个 POI 营业时间置空", "B"),
            ("algorithm", "plan", "相关候选标缺项、不评分", "B"),
            ("algorithm", "edit_data", "首个 POI 价格置空", "B"),
            ("algorithm", "plan", "价格未知标缺项、不评分", "B"),
            ("algorithm", "edit_data", "删除所有回校边", "B"),
            ("algorithm", "plan", "无返程时整批无可行", "B"),
        ],
        "SC-06": [
            ("algorithm", "edit_input", "清空四人兴趣标签与权重", "B"),
            ("algorithm", "score", "全部候选按中性 0.5 评分", "B"),
            ("algorithm", "score", "固定样例四人等权与分项可核查", "B"),
        ],
        "SC-07": [
            ("algorithm", "edit_input", "复制首名候选并换成更大编号", "B"),
            ("algorithm", "sort", "同分按候选编号升序", "B"),
            ("algorithm", "edit_data", "POI 列表逆序", "B"),
            ("algorithm", "plan", "前三条与指纹不受输入顺序影响", "B"),
        ],
        "SC-08": [
            ("decision", "vote", "m01 对同一候选重复提交两次", "B"),
            ("decision", "vote", "m01 改投另一候选", "B"),
            ("decision", "tally", "当前票只保留一张", "B"),
            ("decision", "freeze", "冻结后改投拒绝", "A"),
        ],
        "SC-09": [
            ("decision", "edit_score", "构造 2:2 并列，两条候选群体分不同", "B"),
            ("decision", "recommend", "推荐群体分高者", "B"),
            ("decision", "edit_score", "两条候选群体分也相同", "B"),
            ("decision", "recommend", "按候选编号升序取推荐", "B"),
        ],
        "SC-10": [
            ("decision", "select", "四人投票并选定，得到 v1", "B"),
            ("decision", "reopen", "发起人开启新一轮收集", "A"),
            ("algorithm", "edit_input", "m04 预算改为 2800 分", "B"),
            ("algorithm", "plan", "用最新四份输入重新发布批次", "B"),
            ("decision", "reject", "旧批次票与旧版本确认被拒", "A"),
            ("decision", "select", "新批次选定为 v2", "A"),
        ],
        "SC-11": [
            ("decision", "check", "同版本规划结果接收", "B"),
            ("decision", "edit_meta", "分别改动偏好修订、数据版本、输入哈希", "B"),
            ("decision", "reject", "三类晚到结果作废", "A"),
            ("decision", "confirm", "旧版本确认拒绝、当前版本确认通过", "A"),
        ],
        "SC-12": [
            ("algorithm", "edit_data", "全部 POI 营业时间置空", "B"),
            ("algorithm", "plan", "全部候选失败、不评分、给出原因", "B"),
            ("decision", "tally", "推荐为空", "B"),
            ("decision", "reject", "投缺项候选被拒", "A"),
        ],
    }
    items = rows.get(scenario_id, [])
    result = [
        ScenarioOperation(
            layer=layer, action=action, detail=detail, owner=owner,
        )
        for layer, action, detail, owner in items
    ]
    result.append(ScenarioOperation(
        layer="rerun",
        action="regression",
        detail=f"{base}（全量）或 {base} --json（结构化出口）",
        owner="B",
    ))
    return result


def expected_result_for(scenario_id: str) -> dict[str, Any]:
    """可核查的预期，值来自回归断言而非估计。"""
    table: dict[str, dict[str, Any]] = {
        "SC-01": {
            "min_feasible": 3, "distinct_candidate_ids": True,
            "per_member_cost_covered": True, "comparison_available": True,
        },
        "SC-02": {
            "no_common_window": {"explored": 0, "feasible": 0},
            "short_return": {"feasible": 0, "incomplete_positive": True},
        },
        "SC-03": {
            "at_budget": "feasible", "over_by_one_cent": "R-BUD-01",
            "original_input_preserved": True,
        },
        "SC-04": {
            "transport_rule": "R-TRANS-01", "taboo_rule": "R-TABOO-01",
            "transport_alias": "bike=bicycle", "partial_filter": True,
        },
        "SC-05": {
            "unknown_opening": "incomplete", "unknown_price": "incomplete",
            "missing_return": "no_feasible", "no_fabricated_data": True,
        },
        "SC-06": {
            "neutral_score": 0.5, "equal_member_weight": True,
            "published_score_digits": 6,
        },
        "SC-07": {
            "tie_break": "candidate_id_asc", "order_free": True,
            "fingerprint_stable": True,
        },
        "SC-08": {
            "voter_count_at_most": 4, "current_vote_count": 1,
            "zero_vote_candidates_kept": True, "frozen_change_rejected": True,
        },
        "SC-09": {
            "tie_by_votes": True, "then_published_score": True,
            "then_candidate_id": True,
        },
        "SC-10": {
            "old_batch_rejected": True, "old_plan_version_rejected": True,
            "new_batch_by_latest_input": True, "versions": ["v1", "v2"],
        },
        "SC-11": {
            "stale_planning_input_rejected": True,
            "three_metadata_independent": True,
            "old_confirmation_rejected": True,
        },
        "SC-12": {
            "report_actual_count": True, "recommendation_empty": True,
            "infeasible_cannot_become_feasible": True,
        },
    }
    return table.get(scenario_id, {})


def rejection_reason_for(scenario_id: str) -> str:
    reasons = {
        "SC-01": "候选不足三条时如实给出条数与缺项，不用复制路线凑数。",
        "SC-02": "共同窗为空或返校超时属真实无解，返回成员编号与前置校验码。",
        "SC-03": "预算按整数分比较，超一分命中 R-BUD-01 并报出成员与阈值。",
        "SC-04": "交通或禁忌冲突只过滤命中候选，交通旧码按别名表归一。",
        "SC-05": "营业、价格、返程未知时标 incomplete 并列出待补字段，不按全天营业或零费用处理。",
        "SC-06": "未填兴趣按中性 0.5 计，四人等权，不因缺标签淘汰候选。",
        "SC-07": "同分按候选编号升序，输入顺序不改变 top 与指纹。",
        "SC-08": "同一成员每批只有一张当前票，重复提交覆盖不累加；冻结后改投报 INVALID_PHASE。",
        "SC-09": "票数并列先比已公布群体分，再比候选编号，推荐与实际选定分别展示。",
        "SC-10": "旧批次票报 STALE_CANDIDATE_BATCH，旧版本确认报 STALE_PLAN_VERSION，版本递增不复用。",
        "SC-11": "偏好修订、数据版本或输入哈希任一不符报 STALE_PLANNING_INPUT，旧确认不锁新版本。",
        "SC-12": "投给不可行候选报 CANDIDATE_NOT_FEASIBLE，票数不能把不可行变成可行。",
    }
    return reasons.get(scenario_id, "")


def service_assertion_for(scenario_id: str) -> str:
    table = {
        "SC-08": "冻结阶段拒绝改投，返回 INVALID_PHASE。",
        "SC-10": "reopen 后旧批次票、旧版本确认均被拒；新批次按最新四份偏好生成。",
        "SC-11": "晚到规划结果按三个元数据分别作废；确认只锁当前版本。",
        "SC-12": "投票接口拒绝不可行候选，页面显示拒绝原因。",
    }
    return table.get(scenario_id, "纯算法断言，不涉及服务端阶段。")


def ui_hint_for(scenario_id: str) -> str:
    table = {
        "SC-02": "无解时显示缺共同窗或返校超时，并标出相关成员。",
        "SC-03": "预算超一分时显示成员、阈值与实际承担额。",
        "SC-04": "交通或禁忌冲突显示命中的规则与地点。",
        "SC-05": "缺项候选显示待补字段，不与不可行混淆。",
        "SC-08": "改投提示当前票已覆盖，冻结后提示投票已结束。",
        "SC-10": "重开后提示旧批次与旧版本已失效。",
        "SC-11": "晚到结果显示输入版本不符，旧确认提示版本已更新。",
        "SC-12": "候选不足时显示实际条数与原因，不隐藏不可行候选。",
    }
    return table.get(scenario_id, "正常展示候选比较理由与逐人费用。")


def scenario_fingerprint(result: Mapping[str, Any]) -> str:
    from algorithm.conflict_detector import fingerprint
    payload = {
        "version": result["scenario_set_version"],
        "regression": result["regression_fingerprint"],
        "ids": [row["scenario_id"] for row in result["scenarios"]],
        "reasons": [row["rejection_reason"] for row in result["scenarios"]],
    }
    return fingerprint(payload)


def build_scenarios(
    *, data_root: str | Path | None = None,
) -> tuple[ScenarioSet, str]:
    """从真实回归结果导出完整场景集，附稳定指纹。"""
    regression = run_regression(data_root=data_root)
    fixture = read_json(FIXTURE_PATH)
    version = str(fixture.get("fixture_version", ""))
    inputs = member_inputs()
    entries: list[ScenarioEntry] = []
    by_id = {row["scenario_id"]: row for row in regression["scenarios"]}
    for spec in SCENARIOS:
        sid = str(spec["scenario_id"])
        actual = by_id.get(sid)
        entries.append(ScenarioEntry(
            scenario_id=sid,
            focus=str(spec["focus"]),
            expected=str(spec["expected"]),
            fixture_version=version,
            dataset_version=str(regression["dataset_version"]),
            planner_version=str(regression["planner_version"]),
            input={
                "fixture_version": version,
                "members": deepcopy(inputs),
                "planner_limits": {
                    "max_stops": 2, "max_routes": 24, "top_n": 3,
                },
            },
            operations=operations_for(sid),
            expected_result=expected_result_for(sid),
            rejection_reason=rejection_reason_for(sid),
            service_assertion=service_assertion_for(sid),
            ui_hint=ui_hint_for(sid),
            algorithm_assertion=bool(actual and actual["ok"]),
            evidence=list(actual["evidence"]) if actual else [],
        ))
    result = ScenarioSet(
        scenario_set_version=SCENARIO_VERSION,
        regression_version=str(regression["regression_version"]),
        contract_version=str(regression["contract_version"]),
        fixture_version=version,
        dataset_version=str(regression["dataset_version"]),
        planner_version=str(regression["planner_version"]),
        scoring_version=str(regression["scoring_version"]),
        decision_version=str(regression["decision_version"]),
        regression_fingerprint=str(regression["regression_fingerprint"]),
        passed=int(regression["passed"]),
        failed=int(regression["failed"]),
        scenarios=entries,
        review={
            "algorithm": "B 落地十二项断言并复跑",
            "service": "A 在集成测试中验证阶段、权限与持久化",
            "ui": "C 提供对应界面提示",
        },
    )
    return result, scenario_fingerprint(result)


def write_scenarios(
    result: Mapping[str, Any],
    fingerprint: str,
    path: str | Path = DEFAULT_OUT,
) -> Path:
    """写到指定路径，指纹作为顶层字段，UTF-8 保留中文。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = dict(result)
    doc["scenario_fingerprint"] = fingerprint
    target.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def _parse_args(args: Sequence[str]) -> tuple[str | None, str | None]:
    out: str | None = None
    data_root: str | None = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--out", "--data-root"):
            if index + 1 >= len(args):
                raise ValueError(f"{arg} 缺少路径参数")
            if arg == "--out":
                out = args[index + 1]
            else:
                data_root = args[index + 1]
            index += 2
            continue
        raise ValueError(f"未知参数: {arg}")
    return out, data_root


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:]) if argv is None else list(argv)
    try:
        out, data_root = _parse_args(args)
    except ValueError as exc:
        print(f"用法: python -m algorithm.week3_scenarios "
              f"[--out PATH] [--data-root PATH]", file=sys.stderr)
        print(str(exc), file=sys.stderr)
        return 2
    result, fingerprint = build_scenarios(data_root=data_root)
    path = write_scenarios(result, fingerprint, out or DEFAULT_OUT)
    print(f"场景集已写入 {path}")
    print(f"场景数 {len(result['scenarios'])}，"
          f"通过 {result['passed']}，失败 {result['failed']}")
    print(f"场景指纹 {fingerprint}")
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
