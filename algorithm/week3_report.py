"""第三周规划与投票报告生成器。

用实际运行结果装配报告：环境版本、复跑命令、十二场景回归、候选样例、
逐人评分、投票推荐、失效流证据、错误码映射、覆盖边界与耗时。
输出为 Markdown 文本，同输入同输出，报告指纹可复核。
"""

from __future__ import annotations

import io
import json
import platform
import sys
import time
import unittest
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from typing import Any, Sequence, TypedDict

from algorithm.conflict_detector import fingerprint
from algorithm.decision import (
    CANDIDATE_BATCH_ID,
    CANDIDATE_ID,
    DATASET_VERSION,
    INPUT_HASH,
    PREFERENCE_REVISION,
    Batch,
    RoomState,
    Selection,
    Tally,
    Vote,
    activate_batch,
    cast_vote,
    confirm_candidate,
    decision_fingerprint,
    new_room,
    publish_batch,
    reopen,
    select_candidate,
    tally,
)
from algorithm.planner_baseline import (
    BASELINE_VERSION,
    SCORING_VERSION,
    Fixture,
    Trip,
    demo_dataset,
    plan,
    read_json,
)
from algorithm.week3_regression import (
    BOUNDARY_NOTES,
    CONTRACT_VERSION,
    ERROR_CODE_MAP,
    FIXTURE_PATH,
    REGRESSION_VERSION,
    RegressionResult,
    check_data_package,
    contract_batch,
    map_error,
    published,
    run_regression,
)

REPORT_VERSION = "week3-report-0.1"
REPORT_TITLE = "第三周规划与投票报告（B 岗算法证据）"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "reports" / "week3-planning-and-voting.md"
RERUN_COMMANDS = (
    'python -m unittest discover -s algorithm -p "test_*.py"',
    "python -m algorithm.planner_baseline",
    "python -m algorithm.decision",
    "python -m algorithm.week3_regression",
    "python -m algorithm.week3_regression --json",
    "python -m algorithm.week3_report",
)
M04_TIGHT_BUDGET = 2800
VOTE_PAIRS = (("m01", 0), ("m02", 0), ("m03", 1), ("m04", 1))
ERROR_NOTES = {
    "unknown_member": "未在房间登记的四人名单内投票",
    "stale_candidate_batch": "请求指向已失效的旧候选批次",
    "candidate_not_in_batch": "所投候选不在当前批次列表内",
    "candidate_not_feasible": "对缺项或非可行候选投票或选定",
    "votes_frozen": "选定后投票已锁定仍发起改投",
    "stale_preference_revision": "晚到结果携带的偏好修订不是当前值",
    "stale_dataset_version": "晚到结果携带的数据版本不是当前值",
    "stale_input_hash": "晚到结果对应的完整输入已被改动",
    "stale_plan_version": "确认请求的计划版本已被新版本取代",
    "votes_incomplete": "四人未全部投出当前票就要求推荐选定",
}


class UnitTestSummary(TypedDict):
    run: int
    failures: int
    errors: int


class NormalTrace(TypedDict):
    room: RoomState
    batch: Batch
    tally: Tally
    selection: Selection
    vote_codes: list[str]
    confirm_codes: list[str]
    decision_fp: str


class StaleTrace(TypedDict):
    revision: int
    new_batch: Batch
    rejected_vote_code: str
    rejected_vote_mapped: str
    rejected_confirm_code: str
    rejected_confirm_mapped: str
    new_tally: Tally
    new_selection: Selection


class TimingInfo(TypedDict):
    unit_ms: int
    regression_ms: int
    planning_ms: int
    render_ms: int


__all__ = [
    "REPORT_VERSION",
    "DEFAULT_OUT",
    "RERUN_COMMANDS",
    "UnitTestSummary",
    "NormalTrace",
    "StaleTrace",
    "TimingInfo",
    "run_unit_tests",
    "build_normal_trace",
    "build_stale_trace",
    "collect_environment",
    "report_fingerprint",
    "build_report",
    "write_report",
    "main",
]


def _cell(text: Any) -> str:
    """表格单元转义竖线并压掉换行，避免破坏 Markdown 表格。"""
    return str(text).replace("|", "\\|").replace("\n", " ")


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    """按表头和数据行渲染 Markdown 表格，三行以上结构固定。"""
    lines = ["| " + " | ".join(headers) + " |"]
    lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        lines.append("| " + " | ".join(_cell(item) for item in row) + " |")
    return lines


def _fence(doc: Any) -> list[str]:
    """把对象序列化成等宽代码块，保留中文原文。"""
    body = json.dumps(doc, ensure_ascii=False, indent=2)
    return ["```json", body, "```"]


def _fmt_cents(value: int | None) -> str:
    """整数分换算成元并保留两位，缺项时如实标注。"""
    if value is None:
        return "未知"
    return f"{value / 100:.2f}"


def _fmt_window(trip: Trip | None) -> str:
    """取 ISO 时间窗的时分部分，缺项时如实标注。"""
    if not trip:
        return "无"
    start = trip["window"]["start"]
    end = trip["window"]["end"]
    return f"{start[11:16]}–{end[11:16]}"


def run_unit_tests() -> UnitTestSummary:
    """复跑第一周算法测试目录，只回计数不回详细输出。"""
    stream = io.StringIO()
    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "algorithm"),
                            pattern="test_*.py")
    result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
    return UnitTestSummary(
        run=result.testsRun,
        failures=len(result.failures),
        errors=len(result.errors),
    )


def _cast_all(vote_map: list[Vote], batch: Batch) -> list[str]:
    """按顺序投出一组票，逐张收集结果码供报告引用。"""
    votes: list[Vote] = []
    codes: list[str] = []
    for vote in vote_map:
        votes, verdict = cast_vote(votes, vote, batch)
        codes.append(verdict["code"] or "ok")
    return codes


def build_normal_trace(
    fixture: Fixture,
    dataset: dict[str, Any],
    top_ids: list[str],
) -> NormalTrace:
    """正常链路：发布批次、四人投票、按推荐选定、四人确认。"""
    room = new_room("week3-report", preference_revision=1)
    batch = publish_batch(fixture, dataset, room)
    room = activate_batch(room, batch)
    vote_map = [
        Vote(
            member_id=member_id,
            candidate_batch_id=batch[CANDIDATE_BATCH_ID],
            candidate_id=top_ids[index],
        )
        for member_id, index in VOTE_PAIRS
    ]
    vote_codes = _cast_all(vote_map, batch)
    counts = tally(vote_map, batch)
    room, selection, verdict = select_candidate(
        room, batch, counts, counts["recommended_candidate_id"])
    if selection is None:
        raise RuntimeError(f"正常链路选定失败：{verdict['message']}")
    confirm_codes: list[str] = []
    for member in sorted(fixture["members"],
                         key=lambda item: item["member_id"]):
        room, confirm = confirm_candidate(
            room, member["member_id"],
            selection[CANDIDATE_ID], selection["version"])
        confirm_codes.append(confirm["code"] or "ok")
    return NormalTrace(
        room=room,
        batch=batch,
        tally=counts,
        selection=selection,
        vote_codes=vote_codes,
        confirm_codes=confirm_codes,
        decision_fp=decision_fingerprint(batch, counts, selection),
    )


def build_stale_trace(
    fixture: Fixture,
    dataset: dict[str, Any],
    normal: NormalTrace,
) -> StaleTrace:
    """失效链路：reopen、收紧预算、重发布，旧票与旧确认被拒。"""
    room = reopen(normal["room"])
    revision = room[PREFERENCE_REVISION]
    changed = deepcopy(fixture)
    for member in changed["members"]:
        if member["member_id"] == "m04":
            member["budget_cap"] = M04_TIGHT_BUDGET
    new_batch = publish_batch(changed, dataset, room)
    room = activate_batch(room, new_batch)
    stale_vote = Vote(
        member_id="m01",
        candidate_batch_id=normal["batch"][CANDIDATE_BATCH_ID],
        candidate_id=normal["tally"]["ranking"][0][CANDIDATE_ID],
    )
    _, vote_verdict = cast_vote([], stale_vote, new_batch)
    _, confirm_verdict = confirm_candidate(
        room, "m01", normal["selection"][CANDIDATE_ID],
        normal["selection"]["version"])
    feasible = [
        item[CANDIDATE_ID] for item in new_batch["candidates"]
        if item["status"] == "feasible"
    ]
    vote_map = [
        Vote(
            member_id=member_id,
            candidate_batch_id=new_batch[CANDIDATE_BATCH_ID],
            candidate_id=feasible[0],
        )
        for member_id, _ in VOTE_PAIRS
    ]
    _cast_all(vote_map, new_batch)
    new_counts = tally(vote_map, new_batch)
    room, new_selection, verdict = select_candidate(
        room, new_batch, new_counts,
        new_counts["recommended_candidate_id"])
    if new_selection is None:
        raise RuntimeError(f"失效链路选定失败：{verdict['message']}")
    return StaleTrace(
        revision=revision,
        new_batch=new_batch,
        rejected_vote_code=vote_verdict["code"],
        rejected_vote_mapped=map_error(vote_verdict["code"]),
        rejected_confirm_code=confirm_verdict["code"],
        rejected_confirm_mapped=map_error(confirm_verdict["code"]),
        new_tally=new_counts,
        new_selection=new_selection,
    )


def collect_environment(
    fixture: Fixture,
    dataset: dict[str, Any],
    regression: RegressionResult,
) -> list[list[str]]:
    """汇总报告头里的版本与环境行，全部来自实际运行对象。"""
    return [
        ["Python", platform.python_version()],
        ["规划器版本", BASELINE_VERSION],
        ["评分口径", SCORING_VERSION],
        ["决策算法版本", regression["decision_version"]],
        ["回归版本", regression["regression_version"]],
        ["对齐契约版本", CONTRACT_VERSION],
        ["报告生成器版本", REPORT_VERSION],
        ["固定样例版本", regression["fixture_version"]],
        ["数据版本", regression["dataset_version"]],
        ["数据性质", "模拟数据 is_mock=true" if dataset["is_mock"]
         else "真实数据"],
    ]


def _regression_section(regression: RegressionResult) -> list[str]:
    """渲染十二场景回归汇总表，证据截取前两条。"""
    lines = [
        "## 3. 十二场景回归结果",
        "",
        f"- 通过 {regression['passed']} / "
        f"{len(regression['scenarios'])}，失败 {regression['failed']}",
        f"- 回归指纹 `{regression['regression_fingerprint']}`",
        "",
    ]
    rows = []
    for item in regression["scenarios"]:
        evidence = "；".join(item["evidence"][:2])
        mark = "通过" if item["ok"] else "未通过"
        rows.append([item["scenario_id"], item["focus"],
                     item["expected"], mark, evidence])
    lines += _table(["编号", "验证重点", "预期", "结果", "关键证据"], rows)
    return lines


def _candidates_section(
    result: Any,
    batch_view: Any,
) -> list[str]:
    """渲染候选样例：批次外壳字段、前三候选表与完整契约样例。"""
    top_id = result["top"][0]["candidate_id"]
    sample = next(
        item for item in batch_view["candidates"]
        if item["candidate_id"] == top_id)
    lines = ["## 4. 候选样例与契约投影", ""]
    shell_rows = [[key, batch_view[key]] for key in (
        CANDIDATE_BATCH_ID, PREFERENCE_REVISION, INPUT_HASH,
        DATASET_VERSION, "planner_version", "collection_round",
        "feasible_count", "summary_message")]
    lines += ["### 4.1 发布批次字段", ""]
    lines += _table(["字段", "取值"], shell_rows)
    lines += ["", f"候选总数 {len(batch_view['candidates'])}。", ""]
    lines += ["### 4.2 前三候选", ""]
    rows = []
    for row in result["top"]:
        detail = row["score"]
        comp = row["comparison"]
        rows.append([
            row["candidate_id"],
            _fmt_window(row["trip"]),
            f"{comp['duration_minutes']} 分钟",
            _fmt_cents(comp["total_cost_cents"]),
            f"{published(detail['mean_exact']):.6f}",
            f"{published(detail['min_exact']):.6f}",
            ",".join(comp["satisfied_members"]),
            ",".join(comp["sacrificed"]),
            "；".join(comp["flags"]),
        ])
    lines += _table(
        ["候选", "时间窗", "耗时", "团队总费用(元)", "群体分",
         "最低分", "满足", "牺牲", "标记"], rows)
    lines += ["", f"### 4.3 契约候选样例（{top_id}）", ""]
    lines += _fence(sample)
    return lines


def _per_member_section(top_row: Any) -> list[str]:
    """渲染第一名候选的逐人覆盖分表与评分备注。"""
    detail = top_row["score"]
    lines = [f"## 5. 逐人评分（{top_row['candidate_id']}）", ""]
    rows = []
    for member_id in sorted(detail["per_member"]):
        item = detail["per_member"][member_id]
        if item["neutral"]:
            coverage = "0.500000（中性）"
        else:
            exact = Fraction(item["hit_weight"], item["total_weight"])
            coverage = f"{published(exact):.6f}"
        rows.append([
            member_id,
            coverage,
            ",".join(item["hit"]) or "无",
            ",".join(item["miss"]) or "无",
            "是" if item["neutral"] else "否",
        ])
    lines += _table(
        ["成员", "覆盖分", "命中标签", "未命中标签", "未填兴趣"], rows)
    lines += ["", "评分备注：", ""]
    for note in detail["notes"]:
        lines.append(f"- {note}")
    return lines


def _normal_section(
    fixture: Fixture,
    normal: NormalTrace,
    top_ids: list[str],
) -> list[str]:
    """渲染正常链路的输入、计票推荐、选定与确认证据。"""
    lines = ["## 6. 投票、推荐与选定（正常链路）", ""]
    lines += ["### 6.1 输入", ""]
    rows = [[member_id, top_ids[index]]
            for member_id, index in VOTE_PAIRS]
    lines += _table(["成员", "所投候选"], rows)
    lines.append(
        f"批次 `{normal['batch'][CANDIDATE_BATCH_ID]}`，"
        f"偏好修订 r{normal['batch'][PREFERENCE_REVISION]}，"
        f"投票受理结果：{', '.join(normal['vote_codes'])}。")
    lines += ["", "### 6.2 计票与推荐", ""]
    ranking = normal["tally"]["ranking"]
    rows = []
    for rank, item in enumerate(ranking[:5], start=1):
        rows.append([
            rank,
            item[CANDIDATE_ID],
            item["votes"],
            f"{published(item['mean_exact']):.6f}",
            item["reason"],
        ])
    lines += _table(
        ["名次", "候选", "票数", "已公布群体分", "说明"], rows)
    if len(ranking) > 5:
        lines.append(
            f"其余 {len(ranking) - 5} 条候选均为 "
            f"{ranking[5]['votes']} 票，完整排序见 JSON 出口。")
    selection = normal["selection"]
    lines += [
        "",
        f"- 推荐候选 `{selection['recommended_candidate_id']}`，"
        f"实际选定 `{selection[CANDIDATE_ID]}`，"
        f"是否偏离推荐：{'是' if selection['differs_from_recommendation'] else '否'}",
        f"- 产生计划版本 `{selection['version']}`，"
        f"投票锁定：{'是' if selection['votes_frozen'] else '否'}",
        f"- 决策指纹 `{normal['decision_fp']}`",
        "",
        "### 6.3 四人同版本确认",
        "",
    ]
    rows = [[member_id, code] for member_id, code in zip(
        sorted(item["member_id"] for item in fixture["members"]),
        normal["confirm_codes"])]
    lines += _table(["成员", "确认结果"], rows)
    lines.append(
        f"锁定状态：{'已锁定' if normal['room']['locked'] else '未锁定'}。")
    return lines


def _stale_section(normal: NormalTrace, stale: StaleTrace) -> list[str]:
    """渲染改预算后的失效链路证据：旧票旧确认被拒、新版本不复用。"""
    old_batch = normal["batch"]
    new_batch = stale["new_batch"]
    lines = ["## 7. 改预算后旧票被拒（失效链路）", ""]
    lines += ["### 7.1 操作序列", ""]
    lines += [
        f"1. 发起人对房间执行 reopen，偏好修订推进到 r{stale['revision']}",
        f"2. m04 预算由 12000 收紧为 {M04_TIGHT_BUDGET} 分",
        f"3. 用新输入重新发布批次 `{new_batch[CANDIDATE_BATCH_ID]}`",
        "",
        "### 7.2 批次字段对照",
        "",
    ]
    old_feasible = sum(
        1 for item in old_batch["candidates"]
        if item["status"] == "feasible")
    new_feasible = sum(
        1 for item in new_batch["candidates"]
        if item["status"] == "feasible")
    lines += _table(["字段", "旧批次", "新批次"], [
        [CANDIDATE_BATCH_ID, old_batch[CANDIDATE_BATCH_ID],
         new_batch[CANDIDATE_BATCH_ID]],
        [PREFERENCE_REVISION,
         f"r{old_batch[PREFERENCE_REVISION]}",
         f"r{new_batch[PREFERENCE_REVISION]}"],
        [INPUT_HASH, old_batch[INPUT_HASH], new_batch[INPUT_HASH]],
        [DATASET_VERSION, old_batch[DATASET_VERSION],
         new_batch[DATASET_VERSION]],
        ["可行候选数", old_feasible, new_feasible],
    ])
    lines += [
        "",
        "数据版本未变、批次标识与输入指纹均已变化，"
        "符合五字段相互独立的约定。",
        "",
        "### 7.3 被拒请求",
        "",
    ]
    lines += _table(["请求", "算法错误码", "契约错误码"], [
        ["对旧批次候选投票", stale["rejected_vote_code"],
         f"`{stale['rejected_vote_mapped']}`"],
        ["用旧计划版本确认", stale["rejected_confirm_code"],
         f"`{stale['rejected_confirm_mapped']}`"],
    ])
    selection = stale["new_selection"]
    lines += [
        "",
        "### 7.4 新批次计票与选定",
        "",
        f"- 新批次四人改投可行候选 "
        f"`{stale['new_tally']['recommended_candidate_id']}`，"
        f"实际选定 `{selection[CANDIDATE_ID]}`",
        f"- 新计划版本 `{selection['version']}`，"
        f"与旧版本 `{normal['selection']['version']}` 不复用",
        "",
    ]
    return lines


def _error_section() -> list[str]:
    """渲染草稿错误码到契约错误码的完整映射表，空码不列出。"""
    lines = ["## 8. 失效规则与错误码映射", ""]
    rows = [[code, f"`{mapped}`", ERROR_NOTES.get(code, "")]
            for code, mapped in ERROR_CODE_MAP.items() if code]
    lines += _table(["算法错误码", "契约错误码", "触发场景"], rows)
    return lines


def _package_section(root: Path | None) -> list[str]:
    """渲染 D 数据包核对行，未提供数据根目录时如实标注。"""
    lines = ["## 9. 数据包核对", ""]
    if root is None:
        lines.append("- 本次生成未提供数据根目录，数据包核对未执行。")
        return lines
    for line in check_data_package(root):
        lines.append(f"- {line}")
    return lines


def _boundary_section(regression: RegressionResult) -> list[str]:
    """渲染覆盖边界与待办，取自回归脚本的边界说明。"""
    lines = ["## 10. 覆盖边界与待办", ""]
    for index, note in enumerate(regression["notes"], start=1):
        lines.append(f"{index}. {note}")
    return lines


def _timing_section(timing: TimingInfo) -> list[str]:
    """渲染耗时参考值，注明不进入报告指纹。"""
    return [
        "## 11. 耗时（参考值，不入指纹）",
        "",
        f"- 第一周算法测试 {timing['unit_ms']} ms",
        f"- 十二场景回归 {timing['regression_ms']} ms",
        f"- 单次完整规划 {timing['planning_ms']} ms",
        f"- 报告装配 {timing['render_ms']} ms",
    ]


def report_fingerprint(payload: dict[str, Any]) -> str:
    """对确定性内容取指纹，耗时与数据核对行不参与。"""
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return fingerprint(text)


def build_report(
    *,
    data_root: Path | None = None,
) -> tuple[str, str]:
    """运行全部链路并装配完整报告，返回文本与报告指纹。"""
    fixture = read_json(FIXTURE_PATH)
    started = time.perf_counter()
    unit_tick = time.perf_counter()
    unit = run_unit_tests()
    unit_ms = int((time.perf_counter() - unit_tick) * 1000)
    regression_tick = time.perf_counter()
    if data_root:
        regression = run_regression(data_root=data_root)
    else:
        regression = run_regression()
    regression_ms = int((time.perf_counter() - regression_tick) * 1000)
    planning_tick = time.perf_counter()
    dataset = demo_dataset()
    result = plan(fixture, dataset)
    planning_ms = int((time.perf_counter() - planning_tick) * 1000)
    top_ids = [row["candidate_id"] for row in result["top"]]
    batch = publish_batch(fixture, dataset, new_room("preview"))
    batch_view = contract_batch(batch, result)
    normal = build_normal_trace(fixture, dataset, top_ids)
    stale = build_stale_trace(fixture, dataset, normal)
    env_rows = collect_environment(fixture, dataset, regression)
    fingerprint_payload = {
        "python": platform.python_version(),
        "unit": unit,
        "regression": regression["regression_fingerprint"],
        "normal_fp": normal["decision_fp"],
        "normal_selection": normal["selection"]["version"],
        "stale_batch": stale["new_batch"][CANDIDATE_BATCH_ID],
        "stale_selection": stale["new_selection"]["version"],
        "stale_codes": [stale["rejected_vote_mapped"],
                        stale["rejected_confirm_mapped"]],
        "top": [[row["candidate_id"], row["score"]["mean_exact"],
                 row["score"]["min_exact"]] for row in result["top"]],
        "batch_view": {key: batch_view[key] for key in (
            CANDIDATE_BATCH_ID, PREFERENCE_REVISION, INPUT_HASH,
            DATASET_VERSION, "planner_version", "collection_round",
            "feasible_count", "summary_message")},
        "error_map": ERROR_CODE_MAP,
        "notes": BOUNDARY_NOTES,
    }
    report_fp = report_fingerprint(fingerprint_payload)
    render_tick = time.perf_counter()
    lines: list[str] = [
        f"# {REPORT_TITLE}",
        "",
        f"> 生成器版本 `{REPORT_VERSION}`，"
        f"报告指纹 `{report_fp}`。"
        f"除第 11 节耗时外，全部内容可由命令复现。",
        "",
        "## 1. 版本与环境",
        "",
    ]
    lines += _table(["项", "值"], env_rows)
    lines += [
        "",
        "## 2. 复跑命令",
        "",
        "```powershell",
        *RERUN_COMMANDS,
        "```",
        "",
        f"第一周算法测试：执行 {unit['run']} 项，"
        f"失败 {unit['failures']}，错误 {unit['errors']}。",
        "",
    ]
    lines += _regression_section(regression)
    lines += ["", ""]
    lines += _candidates_section(result, batch_view)
    lines += ["", ""]
    lines += _per_member_section(result["top"][0])
    lines += ["", ""]
    lines += _normal_section(fixture, normal, top_ids)
    lines += ["", ""]
    lines += _stale_section(normal, stale)
    lines += ["", ""]
    lines += _error_section()
    lines += ["", ""]
    lines += _package_section(data_root)
    lines += ["", ""]
    lines += _boundary_section(regression)
    timing = TimingInfo(
        unit_ms=unit_ms,
        regression_ms=regression_ms,
        planning_ms=planning_ms,
        render_ms=int((time.perf_counter() - render_tick) * 1000),
    )
    lines += ["", ""]
    lines += _timing_section(timing)
    lines.append("")
    total_ms = int((time.perf_counter() - started) * 1000)
    lines.append(f"生成总耗时约 {total_ms} ms。")
    lines.append("")
    return "\n".join(lines), report_fp


def write_report(
    text: str,
    out: str | Path = DEFAULT_OUT,
) -> Path:
    """把报告写到目标路径并返回路径，调用方决定写到哪里。"""
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n", encoding="utf-8")
    return path


def _parse_args(args: Sequence[str]) -> tuple[Path | None, str | None, bool]:
    """解析命令行：数据根目录、输出路径与仅打印开关。"""
    data_root: Path | None = None
    out: str | None = None
    to_stdout = False
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--data-root" and index + 1 < len(args):
            data_root = Path(args[index + 1])
            index += 2
        elif arg == "--out" and index + 1 < len(args):
            out = args[index + 1]
            index += 2
        elif arg == "--print":
            to_stdout = True
            index += 1
        else:
            raise SystemExit(
                "用法: python -m algorithm.week3_report "
                "[--data-root PATH] [--out PATH] [--print]")
    return data_root, out, to_stdout


def main(argv: Sequence[str] | None = None) -> int:
    """报告入口：装配、落盘或打印，并回显指纹。"""
    data_root, out, to_stdout = _parse_args(
        list(sys.argv[1:]) if argv is None else list(argv))
    text, report_fp = build_report(data_root=data_root)
    if to_stdout:
        print(text)
    else:
        path = write_report(text, out or DEFAULT_OUT)
        print(f"报告已写入 {path}")
    print(f"报告指纹 {report_fp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
