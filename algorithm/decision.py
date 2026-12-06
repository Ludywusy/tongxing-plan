"""群体决策纯计算：计票、推荐、批次与版本失效的确定性判定。"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from copy import deepcopy
from fractions import Fraction
from typing import Any, TypedDict

from algorithm.conflict_detector import REQUIRED_MEMBER_IDS, Status, fingerprint
from algorithm.planner_baseline import (
    BASELINE_VERSION,
    CandidateRow,
    demo_dataset,
    load_dataset,
    plan,
    read_json,
)


DECISION_VERSION = "decision-draft-0.1"
BATCH_HEAD = "w3-batch-"
TOP_N = 3
OK_CODE = ""

VOTE_UNKNOWN_MEMBER = "unknown_member"
VOTE_STALE_BATCH = "stale_candidate_batch"
VOTE_NOT_IN_BATCH = "candidate_not_in_batch"
VOTE_NOT_FEASIBLE = "candidate_not_feasible"
VOTE_FROZEN = "votes_frozen"
PLAN_STALE_REVISION = "stale_preference_revision"
PLAN_STALE_DATASET = "stale_dataset_version"
PLAN_STALE_INPUT = "stale_input_hash"
PLAN_STALE_VERSION = "stale_plan_version"
PLAN_INCOMPLETE_VOTES = "votes_incomplete"

MEMBER_ID = "member_id"
CANDIDATE_BATCH_ID = "candidate_batch_id"
CANDIDATE_ID = "candidate_id"
PREFERENCE_REVISION = "preference_revision"
INPUT_HASH = "input_hash"
DATASET_VERSION = "dataset_version"
PLAN_VERSION = "version"

Fixture = dict[str, Any]
Dataset = dict[str, Any]


class BatchCandidate(TypedDict):
    """本批一条候选的视图；状态与群体分在发布时固定。"""

    candidate_id: str
    status: str
    mean_exact: str
    min_exact: str
    input_fingerprint: str


class Batch(TypedDict):
    """一批已发布候选及其四个独立版本字段。"""

    candidate_batch_id: str
    preference_revision: int
    input_hash: str
    dataset_version: str
    fixture_version: str
    planning_version: str
    publish_seq: int
    candidates: list[BatchCandidate]
    shortage: list[str]
    baseline_fingerprint: str
    is_mock: bool
    note: str


class Vote(TypedDict):
    """一张当前票；操作者由服务端确定，聚合只按成员编号。"""

    member_id: str
    candidate_batch_id: str
    candidate_id: str


class RankedCandidate(TypedDict):
    """一条候选的票数与推荐排序理由。"""

    candidate_id: str
    votes: int
    mean_exact: str
    reason: str


class Tally(TypedDict):
    """计票汇总与推荐；推荐与实际选定分别展示。"""

    candidate_batch_id: str
    voter_ids: list[str]
    complete: bool
    counts: dict[str, int]
    ranking: list[RankedCandidate]
    recommended_candidate_id: str | None
    notes: list[str]


class PlanRef(TypedDict):
    """成员确认绑定的候选编号与房间内递增的计划版本。"""

    candidate_id: str
    version: str


class Verdict(TypedDict):
    """一次请求的纯计算判定；通过时错误码为空。"""

    ok: bool
    code: str
    message: str


class RoomState(TypedDict):
    """服务端当前状态快照；本模块只读，写入由服务端执行。"""

    room_id: str
    preference_revision: int
    dataset_version: str
    input_hash: str
    candidate_batch_id: str
    publish_seq: int
    plan_version: int
    votes: list[Vote]
    selected: PlanRef | None
    confirmations: list[str]
    locked: PlanRef | None
    superseded_batch_ids: list[str]


class Selection(TypedDict):
    """选定结果：推荐与实际选定分开记录。"""

    candidate_batch_id: str
    candidate_id: str
    recommended_candidate_id: str | None
    differs_from_recommendation: bool
    version: str
    votes_frozen: bool


__all__ = [
    "BatchCandidate", "Batch", "Vote", "RankedCandidate", "Tally",
    "PlanRef", "Verdict", "RoomState", "Selection",
    "new_room", "input_hash", "same_preferences", "candidate_batch_id",
    "publish_batch", "activate_batch", "check_batch", "check_plan_result",
    "check_plan_version", "cast_vote", "tally", "select_candidate",
    "confirm_candidate", "reopen", "decision_fingerprint", "main",
]


def _ok(message: str = "") -> Verdict:
    """构造一次通过判定。"""
    return {"ok": True, "code": OK_CODE, "message": message}


def _reject(code: str, message: str) -> Verdict:
    """构造一次业务拒绝；拒绝不抛异常，由服务端映射状态码。"""
    return {"ok": False, "code": code, "message": message}


def _preference_payload(fixture: Fixture) -> list[dict[str, Any]]:
    """按固定名单整理四份完整提交，顺序与录入顺序无关。"""
    members = fixture.get("members")
    if not isinstance(members, list):
        raise ValueError("fixture 缺成员名单，不能计算输入指纹")
    by_id: dict[str, dict[str, Any]] = {}
    for member in members:
        if (
            not isinstance(member, Mapping)
            or not isinstance(member.get(MEMBER_ID), str)
        ):
            raise ValueError("成员资料格式非法，不能计算输入指纹")
        if member[MEMBER_ID] in by_id:
            raise ValueError(f"成员 {member[MEMBER_ID]} 重复，不能计算输入指纹")
        by_id[member[MEMBER_ID]] = dict(member)
    if set(by_id) != set(REQUIRED_MEMBER_IDS):
        raise ValueError("成员名单不是固定四人，不能计算输入指纹")
    return [by_id[mid] for mid in REQUIRED_MEMBER_IDS]


def _input_payload(
    fixture: Fixture,
    dataset: Dataset,
    limits: Mapping[str, int],
) -> dict[str, Any]:
    """整体规划输入的指纹载荷；与检测输入指纹分开计算。"""
    return {
        "members": _preference_payload(fixture),
        "fixture_version": str(fixture.get("fixture_version", "unversioned")),
        "dataset_version": str(dataset.get("version", "unversioned")),
        "origin": dataset.get("origin", {}),
        "pois": dataset.get("pois", []),
        "edges": dataset.get("edges", []),
        "limits": dict(limits),
        "planning_version": BASELINE_VERSION,
    }


def _candidate_from_row(row: CandidateRow) -> BatchCandidate:
    """把规划候选压成投票视图；检测输入指纹原样保留。"""
    detail = row["score"]
    detection = row["detection"] or {}
    return {
        CANDIDATE_ID: row["candidate_id"],
        "status": row["status"],
        "mean_exact": detail["mean_exact"] if detail else "0/1",
        "min_exact": detail["min_exact"] if detail else "0/1",
        "input_fingerprint": str(detection.get("input_fingerprint", "")),
    }


def _check_batch_candidates(candidates: Sequence[BatchCandidate]) -> None:
    """发布时校验可行候选的精确分数可解析，坏数据不带进投票。"""
    for item in candidates:
        if item["status"] != Status.FEASIBLE.value:
            continue
        try:
            Fraction(item["mean_exact"])
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError(
                f"候选 {item[CANDIDATE_ID]} 群体分不是合法分数"
            ) from exc


def _vote_key(item: RankedCandidate) -> tuple[int, Fraction, str]:
    """票数降序、已公布群体分降序、候选编号升序。"""
    return (-item["votes"], -Fraction(item["mean_exact"]), item[CANDIDATE_ID])


def _rank_reason(votes: int, mean_exact: str) -> str:
    """把并列规则写成可读理由。"""
    return f"票数 {votes}；同票按已公布群体分 {mean_exact} 降序，再按候选编号升序。"


def new_room(room_id: str, *, preference_revision: int = 1) -> RoomState:
    """构造一份初始房间状态快照。"""
    return {
        "room_id": room_id,
        PREFERENCE_REVISION: preference_revision,
        DATASET_VERSION: "",
        INPUT_HASH: "",
        CANDIDATE_BATCH_ID: "",
        "publish_seq": 0,
        "plan_version": 0,
        "votes": [],
        "selected": None,
        "confirmations": [],
        "locked": None,
        "superseded_batch_ids": [],
    }


def input_hash(
    fixture: Fixture,
    dataset: Dataset,
    limits: Mapping[str, int],
) -> str:
    """整体规划完整输入的独立指纹，不替换检测输入指纹。"""
    return fingerprint(_input_payload(fixture, dataset, limits))


def same_preferences(old: Fixture, new: Fixture) -> bool:
    """四份完整提交内容一致时返回真；相同内容重试不递增修订号。"""
    return (
        fingerprint(_preference_payload(old))
        == fingerprint(_preference_payload(new))
    )


def candidate_batch_id(
    *,
    input_hash_value: str,
    preference_revision: int,
    dataset_version: str,
    planning_version: str,
    publish_seq: int,
) -> str:
    """一次候选发布的稳定编号；同一发布序号与输入得到同一编号。"""
    return BATCH_HEAD + fingerprint({
        "input_hash": input_hash_value,
        "preference_revision": preference_revision,
        "dataset_version": dataset_version,
        "planning_version": planning_version,
        "publish_seq": publish_seq,
    })


def publish_batch(
    fixture: Fixture,
    dataset: Dataset,
    room: RoomState,
    *,
    max_stops: int = 2,
    max_routes: int = 24,
    top_n: int = TOP_N,
) -> Batch:
    """生成一批候选并算四个独立版本字段；不修改服务端状态。"""
    limits = {"max_stops": max_stops, "max_routes": max_routes, "top_n": top_n}
    result = plan(
        fixture, dataset,
        max_stops=max_stops,
        max_routes=max_routes,
        top_n=top_n,
    )
    digest = input_hash(fixture, dataset, limits)
    version = str(dataset.get("version", "unversioned"))
    seq = room["publish_seq"] + 1
    candidates = [_candidate_from_row(row) for row in result["candidates"]]
    _check_batch_candidates(candidates)
    return {
        CANDIDATE_BATCH_ID: candidate_batch_id(
            input_hash_value=digest,
            preference_revision=room[PREFERENCE_REVISION],
            dataset_version=version,
            planning_version=BASELINE_VERSION,
            publish_seq=seq,
        ),
        PREFERENCE_REVISION: room[PREFERENCE_REVISION],
        INPUT_HASH: digest,
        DATASET_VERSION: version,
        "fixture_version": str(fixture.get("fixture_version", "unversioned")),
        "planning_version": BASELINE_VERSION,
        "publish_seq": seq,
        "candidates": candidates,
        "shortage": list(result["shortage"]),
        "baseline_fingerprint": result["baseline_fingerprint"],
        "is_mock": result["is_mock"],
        "note": result["note"],
    }


def activate_batch(room: RoomState, batch: Batch) -> RoomState:
    """把新批次写入状态快照；旧批次留进历史，当前票与确认清空。"""
    updated = deepcopy(room)
    old = room[CANDIDATE_BATCH_ID]
    if (
        old
        and old != batch[CANDIDATE_BATCH_ID]
        and old not in updated["superseded_batch_ids"]
    ):
        updated["superseded_batch_ids"] = sorted(
            [*room["superseded_batch_ids"], old]
        )
    updated[CANDIDATE_BATCH_ID] = batch[CANDIDATE_BATCH_ID]
    updated[INPUT_HASH] = batch[INPUT_HASH]
    updated[DATASET_VERSION] = batch[DATASET_VERSION]
    updated[PREFERENCE_REVISION] = batch[PREFERENCE_REVISION]
    updated["publish_seq"] = batch["publish_seq"]
    updated["votes"] = []
    updated["selected"] = None
    updated["confirmations"] = []
    updated["locked"] = None
    return updated


def check_batch(batch_id: str, room: RoomState) -> Verdict:
    """旧批次的票与选择请求一律拒绝并提示刷新。"""
    current = room[CANDIDATE_BATCH_ID]
    if not isinstance(batch_id, str) or batch_id != current:
        return _reject(
            VOTE_STALE_BATCH,
            f"候选批次已失效，当前为 {current or '未发布'}，请刷新后重试。",
        )
    return _ok()


def check_plan_result(request: Mapping[str, Any], room: RoomState) -> Verdict:
    """晚到规划结果按偏好修订、数据版本与输入指纹作废。"""
    if request.get(PREFERENCE_REVISION) != room[PREFERENCE_REVISION]:
        return _reject(PLAN_STALE_REVISION, "偏好已修订，晚到结果作废，请刷新重试。")
    if request.get(DATASET_VERSION) != room[DATASET_VERSION]:
        return _reject(PLAN_STALE_DATASET, "数据版本已更新，晚到结果作废，请刷新重试。")
    if request.get(INPUT_HASH) != room[INPUT_HASH]:
        return _reject(PLAN_STALE_INPUT, "规划输入已变化，晚到结果作废，请刷新重试。")
    return _ok()


def check_plan_version(plan_ref: PlanRef, room: RoomState) -> Verdict:
    """确认与开始行程必须绑定当前候选编号与计划版本。"""
    current = room["selected"]
    if current is None:
        return _reject(PLAN_STALE_VERSION, "当前没有已选定的计划版本。")
    if (
        plan_ref[CANDIDATE_ID] != current[CANDIDATE_ID]
        or plan_ref[PLAN_VERSION] != current[PLAN_VERSION]
    ):
        return _reject(
            PLAN_STALE_VERSION,
            f"计划版本已失效，当前为 {current[CANDIDATE_ID]}/{current[PLAN_VERSION]}。",
        )
    return _ok()


def cast_vote(
    votes: Sequence[Vote],
    vote: Vote,
    batch: Batch,
    *,
    frozen: bool = False,
) -> tuple[list[Vote], Verdict]:
    """投一张当前票；改投覆盖、重复不增票，只接受本批可行候选。"""
    if frozen:
        return list(votes), _reject(VOTE_FROZEN, "已选定并冻结本批投票，不能投或改投。")
    mid = vote.get(MEMBER_ID)
    if mid not in REQUIRED_MEMBER_IDS:
        return list(votes), _reject(VOTE_UNKNOWN_MEMBER, f"投票人 {mid} 不在固定四人名单。")
    if vote.get(CANDIDATE_BATCH_ID) != batch[CANDIDATE_BATCH_ID]:
        return list(votes), _reject(VOTE_STALE_BATCH, "票指向的批次不是当前批次，请刷新重试。")
    cid = vote.get(CANDIDATE_ID)
    found = {item[CANDIDATE_ID]: item for item in batch["candidates"]}
    if cid not in found:
        return list(votes), _reject(VOTE_NOT_IN_BATCH, f"候选 {cid} 不在当前批次。")
    if found[cid]["status"] != Status.FEASIBLE.value:
        return list(votes), _reject(
            VOTE_NOT_FEASIBLE,
            f"候选 {cid} 为 {found[cid]['status']}，不可投票。",
        )
    kept = [item for item in votes if item[MEMBER_ID] != mid]
    kept.append({
        MEMBER_ID: mid,
        CANDIDATE_BATCH_ID: batch[CANDIDATE_BATCH_ID],
        CANDIDATE_ID: cid,
    })
    return sorted(kept, key=lambda item: item[MEMBER_ID]), _ok()


def tally(votes: Sequence[Vote], batch: Batch) -> Tally:
    """按当前票聚合；票数、已公布群体分、候选编号逐层给推荐。"""
    by_candidate = {item[CANDIDATE_ID]: item for item in batch["candidates"]}
    feasible = [
        item for item in batch["candidates"]
        if item["status"] == Status.FEASIBLE.value
    ]
    current: dict[str, str] = {}
    for vote in votes:
        mid = vote.get(MEMBER_ID)
        cid = vote.get(CANDIDATE_ID)
        if (
            mid in REQUIRED_MEMBER_IDS
            and vote.get(CANDIDATE_BATCH_ID) == batch[CANDIDATE_BATCH_ID]
            and cid in by_candidate
            and by_candidate[cid]["status"] == Status.FEASIBLE.value
        ):
            current[mid] = cid
    counts = {item[CANDIDATE_ID]: 0 for item in feasible}
    for cid in current.values():
        counts[cid] += 1
    ranking = [
        {
            CANDIDATE_ID: item[CANDIDATE_ID],
            "votes": counts[item[CANDIDATE_ID]],
            "mean_exact": item["mean_exact"],
            "reason": _rank_reason(counts[item[CANDIDATE_ID]], item["mean_exact"]),
        }
        for item in feasible
    ]
    ranking.sort(key=_vote_key)
    voter_ids = [mid for mid in REQUIRED_MEMBER_IDS if mid in current]
    notes = [
        "推荐先按票数降序，同票按本批次已公布群体分降序，再按候选编号升序。",
        "仅当前批次可行候选参与推荐，缺项与不可行候选不因投票变为可行。",
        "检测输入指纹与整体输入指纹分别计算，不互相替换。",
    ]
    if not feasible:
        notes.append("本批没有可行候选，推荐为空。")
    if len(voter_ids) < len(REQUIRED_MEMBER_IDS):
        notes.append(f"已投票 {len(voter_ids)}/4，推荐在全员投票前不作为选定依据。")
    return {
        CANDIDATE_BATCH_ID: batch[CANDIDATE_BATCH_ID],
        "voter_ids": voter_ids,
        "complete": len(voter_ids) == len(REQUIRED_MEMBER_IDS),
        "counts": counts,
        "ranking": ranking,
        "recommended_candidate_id": (
            ranking[0][CANDIDATE_ID] if ranking else None
        ),
        "notes": notes,
    }


def select_candidate(
    room: RoomState,
    batch: Batch,
    result: Tally,
    candidate_id: str,
) -> tuple[RoomState, Selection | None, Verdict]:
    """发起人选定；推荐与实际选定分别记录，版本房间内递增。"""
    verdict = check_batch(batch[CANDIDATE_BATCH_ID], room)
    if not verdict["ok"]:
        return room, None, verdict
    if not result["complete"]:
        number = len(result["voter_ids"])
        return room, None, _reject(
            PLAN_INCOMPLETE_VOTES,
            f"投票 {number}/4，全员投票后才可选定。",
        )
    found = {item[CANDIDATE_ID]: item for item in batch["candidates"]}
    if (
        candidate_id not in found
        or found[candidate_id]["status"] != Status.FEASIBLE.value
    ):
        return room, None, _reject(
            VOTE_NOT_FEASIBLE,
            f"候选 {candidate_id} 不是当前批次的可行候选。",
        )
    current = room["selected"]
    if current is not None and current[CANDIDATE_ID] == candidate_id:
        repeated = {
            CANDIDATE_BATCH_ID: batch[CANDIDATE_BATCH_ID],
            CANDIDATE_ID: candidate_id,
            "recommended_candidate_id": result["recommended_candidate_id"],
            "differs_from_recommendation": (
                candidate_id != result["recommended_candidate_id"]
            ),
            PLAN_VERSION: current[PLAN_VERSION],
            "votes_frozen": True,
        }
        return room, repeated, _ok("重复选定同一当前方案，版本与确认保持不变。")
    number = room["plan_version"] + 1
    version = f"v{number}"
    updated = deepcopy(room)
    updated["plan_version"] = number
    updated["selected"] = {CANDIDATE_ID: candidate_id, PLAN_VERSION: version}
    updated["locked"] = None
    updated["confirmations"] = []
    selection = {
        CANDIDATE_BATCH_ID: batch[CANDIDATE_BATCH_ID],
        CANDIDATE_ID: candidate_id,
        "recommended_candidate_id": result["recommended_candidate_id"],
        "differs_from_recommendation": (
            candidate_id != result["recommended_candidate_id"]
        ),
        PLAN_VERSION: version,
        "votes_frozen": True,
    }
    return updated, selection, _ok()


def confirm_candidate(
    room: RoomState,
    member_id: str,
    candidate_id: str,
    version: str,
) -> tuple[RoomState, Verdict]:
    """确认当前候选编号与版本；重复不增人数，四人齐则锁定。"""
    if member_id not in REQUIRED_MEMBER_IDS:
        return room, _reject(VOTE_UNKNOWN_MEMBER, f"确认人 {member_id} 不在固定四人名单。")
    verdict = check_plan_version(
        {CANDIDATE_ID: candidate_id, PLAN_VERSION: version}, room
    )
    if not verdict["ok"]:
        return room, verdict
    if member_id in room["confirmations"]:
        return room, _ok("重复确认不增加人数。")
    updated = deepcopy(room)
    updated["confirmations"] = sorted([*room["confirmations"], member_id])
    if len(updated["confirmations"]) == len(REQUIRED_MEMBER_IDS):
        updated["locked"] = deepcopy(room["selected"])
    return updated, _ok()


def reopen(room: RoomState, *, revision_bumped: bool = True) -> RoomState:
    """回到收集阶段：旧批次、票与当前确认失效，计划版本计数保留。"""
    updated = deepcopy(room)
    old = room[CANDIDATE_BATCH_ID]
    if old and old not in updated["superseded_batch_ids"]:
        updated["superseded_batch_ids"] = sorted(
            [*room["superseded_batch_ids"], old]
        )
    if revision_bumped:
        updated[PREFERENCE_REVISION] = room[PREFERENCE_REVISION] + 1
    updated[CANDIDATE_BATCH_ID] = ""
    updated[INPUT_HASH] = ""
    updated["votes"] = []
    updated["selected"] = None
    updated["confirmations"] = []
    updated["locked"] = None
    return updated


def decision_fingerprint(
    batch: Batch,
    result: Tally,
    selection: Selection | None,
) -> str:
    """只收会影响结论的字段，用来证明同输入同结果。"""
    return fingerprint({
        "decision_version": DECISION_VERSION,
        "candidate_batch_id": batch[CANDIDATE_BATCH_ID],
        "preference_revision": batch[PREFERENCE_REVISION],
        "input_hash": batch[INPUT_HASH],
        "dataset_version": batch[DATASET_VERSION],
        "voter_ids": result["voter_ids"],
        "counts": result["counts"],
        "top_ids": [item[CANDIDATE_ID] for item in result["ranking"]],
        "recommended": result["recommended_candidate_id"],
        "selected": None if selection is None else selection[CANDIDATE_ID],
        "version": None if selection is None else selection[PLAN_VERSION],
    })


def _vote_and_select(
    room: RoomState,
    batch: Batch,
    vote_map: Mapping[str, str],
    choose: str,
) -> tuple[RoomState, Tally, Selection | None, Verdict]:
    """按给定票型投完四票并选定，供演示链路复用。"""
    votes: list[Vote] = []
    for mid in REQUIRED_MEMBER_IDS:
        votes, verdict = cast_vote(votes, {
            MEMBER_ID: mid,
            CANDIDATE_BATCH_ID: batch[CANDIDATE_BATCH_ID],
            CANDIDATE_ID: vote_map[mid],
        }, batch)
        if not verdict["ok"]:
            return room, tally(votes, batch), None, verdict
    result = tally(votes, batch)
    updated = deepcopy(room)
    updated["votes"] = votes
    selected_room, selection, verdict = select_candidate(
        updated, batch, result, choose
    )
    return selected_room, result, selection, verdict


def _scenario_normal(
    fixture: Fixture,
    dataset: Dataset,
) -> tuple[RoomState, Batch, str]:
    """正常链路：发布、平票、改投、重复、选定、确认与锁定。"""
    room = new_room("room-w3-demo")
    batch = publish_batch(fixture, dataset, room)
    room = activate_batch(room, batch)

    print("场景一 正常链路")
    print(
        f"  输入：fixture={batch['fixture_version']} "
        f"data={batch[DATASET_VERSION]} is_mock={batch['is_mock']} "
        f"候选={len(batch['candidates'])}"
    )
    print(
        f"  发布：批次={batch[CANDIDATE_BATCH_ID]} "
        f"修订={batch[PREFERENCE_REVISION]} 输入指纹={batch[INPUT_HASH]}"
    )

    feasible = [
        item for item in batch["candidates"]
        if item["status"] == Status.FEASIBLE.value
    ]
    if len(feasible) < 2:
        raise ValueError("正常链路需要至少两条可行候选")
    by_score = sorted(feasible, key=lambda item: -Fraction(item["mean_exact"]))
    high = by_score[0][CANDIDATE_ID]
    low = by_score[-1][CANDIDATE_ID]

    votes: list[Vote] = []
    for mid, cid in (
        ("m01", high), ("m02", high), ("m03", low), ("m04", low),
    ):
        votes, verdict = cast_vote(votes, {
            MEMBER_ID: mid,
            CANDIDATE_BATCH_ID: batch[CANDIDATE_BATCH_ID],
            CANDIDATE_ID: cid,
        }, batch)
        if not verdict["ok"]:
            raise ValueError(f"场景一投票被拒：{verdict['code']}")
    parallel = tally(votes, batch)
    print(
        f"  平票输入：{parallel['counts'][high]} 票 {high} / "
        f"{parallel['counts'][low]} 票 {low}"
    )
    print(
        f"  平票输出：推荐={parallel['recommended_candidate_id']} "
        f"依据=已公布群体分降序后按候选编号升序"
    )

    before = len(votes)
    votes, changed = cast_vote(votes, {
        MEMBER_ID: "m02",
        CANDIDATE_BATCH_ID: batch[CANDIDATE_BATCH_ID],
        CANDIDATE_ID: low,
    }, batch)
    votes, repeated = cast_vote(votes, {
        MEMBER_ID: "m02",
        CANDIDATE_BATCH_ID: batch[CANDIDATE_BATCH_ID],
        CANDIDATE_ID: low,
    }, batch)
    print(
        f"  改投与重复：改投={changed['ok']} 重复={repeated['ok']} "
        f"总人数 {before} -> {len(votes)}（不增票）"
    )

    result = tally(votes, batch)
    room["votes"] = votes
    recommended = result["recommended_candidate_id"]
    chosen = high if recommended != high else low
    selected_room, selection, verdict = select_candidate(
        room, batch, result, chosen
    )
    if selection is None or not verdict["ok"]:
        raise ValueError(f"场景一选定被拒：{verdict['code']}")
    version = selection[PLAN_VERSION]
    print(
        f"  选定输入：全员投票={result['complete']} "
        f"推荐={recommended} 发起人选定={chosen}"
    )
    print(
        f"  选定输出：推荐={selection['recommended_candidate_id']} "
        f"实际选定={selection[CANDIDATE_ID]} "
        f"不同于推荐={selection['differs_from_recommendation']} "
        f"版本={version} 冻结投票={selection['votes_frozen']}"
    )

    for mid in REQUIRED_MEMBER_IDS:
        selected_room, verdict = confirm_candidate(
            selected_room, mid, chosen, version
        )
        if not verdict["ok"]:
            raise ValueError(f"场景一确认被拒：{verdict['code']}")
    selected_room, duplicate = confirm_candidate(
        selected_room, "m01", chosen, version
    )
    _, stale = confirm_candidate(selected_room, "m02", chosen, "v0")
    print(
        f"  确认输出：{len(selected_room['confirmations'])}/4 "
        f"锁定={selected_room['locked'] is not None} "
        f"重复确认={duplicate['ok']} 旧版本拒绝={stale['code']}"
    )
    _, frozen = cast_vote(votes, {
        MEMBER_ID: "m03",
        CANDIDATE_BATCH_ID: batch[CANDIDATE_BATCH_ID],
        CANDIDATE_ID: high,
    }, batch, frozen=True)
    print(
        f"  冻结输入：选定后再投 m03 -> 输出："
        f"拒绝 {frozen['code']}"
    )
    print(
        f"  指纹：{decision_fingerprint(batch, result, selection)}"
    )
    return selected_room, batch, version


def _scenario_reopen(
    fixture: Fixture,
    dataset: Dataset,
    room: RoomState,
    old_batch: Batch,
    old_version: str,
) -> None:
    """改预算后重规划：旧批次、旧修订与旧版本分别被拒。"""
    old_batch_id = old_batch[CANDIDATE_BATCH_ID]
    old_revision = old_batch[PREFERENCE_REVISION]
    old_input_hash = old_batch[INPUT_HASH]

    changed = deepcopy(fixture)
    for member in changed["members"]:
        if member[MEMBER_ID] == "m04":
            member["budget_cap"] = 2800
    room = reopen(room)
    batch = publish_batch(changed, dataset, room)
    room = activate_batch(room, batch)

    print("场景二 改预算后旧票被拒")
    print(
        f"  输入：m04 预算 12000 -> 2800，reopen 后修订 "
        f"{old_revision} -> {room[PREFERENCE_REVISION]}"
    )
    print(
        f"  修订判定：同内容重试={same_preferences(fixture, deepcopy(fixture))} "
        f"改预算后内容变化={not same_preferences(fixture, changed)}"
    )
    print(
        f"  新批次：{batch[CANDIDATE_BATCH_ID]} "
        f"输入指纹 {old_input_hash} -> {batch[INPUT_HASH]}"
    )
    feasible_count = sum(
        1 for item in batch["candidates"]
        if item["status"] == Status.FEASIBLE.value
    )
    print(f"  新批候选：{len(batch['candidates'])} 条，可行 {feasible_count} 条")

    old_vote = {
        MEMBER_ID: "m01",
        CANDIDATE_BATCH_ID: old_batch_id,
        CANDIDATE_ID: old_batch["candidates"][0][CANDIDATE_ID],
    }
    _, stale_batch = cast_vote([], old_vote, batch)
    late_result = {
        PREFERENCE_REVISION: old_revision,
        DATASET_VERSION: old_batch[DATASET_VERSION],
        INPUT_HASH: old_input_hash,
    }
    stale_plan = check_plan_result(late_result, room)
    print(
        f"  旧票输入：批次={old_batch_id} -> 输出："
        f"拒绝 {stale_batch['code']}｜{stale_batch['message']}"
    )
    print(
        f"  晚到结果输入：修订={old_revision} -> 输出："
        f"拒绝 {stale_plan['code']}｜{stale_plan['message']}"
    )
    input_only = {
        PREFERENCE_REVISION: room[PREFERENCE_REVISION],
        DATASET_VERSION: batch[DATASET_VERSION],
        INPUT_HASH: old_input_hash,
    }
    stale_input = check_plan_result(input_only, room)
    print(
        f"  旧指纹输入：修订={room[PREFERENCE_REVISION]} "
        f"指纹={old_input_hash} -> 输出：拒绝 {stale_input['code']}"
    )

    feasible = [
        item for item in batch["candidates"]
        if item["status"] == Status.FEASIBLE.value
    ]
    if feasible:
        pick = sorted(feasible, key=lambda item: -Fraction(item["mean_exact"]))[0]
        chosen = pick[CANDIDATE_ID]
        vote_map = {mid: chosen for mid in REQUIRED_MEMBER_IDS}
        room, result, selection, verdict = _vote_and_select(
            room, batch, vote_map, chosen
        )
        if selection is None or not verdict["ok"]:
            raise ValueError(f"场景二选定被拒：{verdict['code']}")
        stale_version = check_plan_version(
            {CANDIDATE_ID: chosen, PLAN_VERSION: old_version}, room
        )
        print(
            f"  新批选定：版本={selection[PLAN_VERSION]} "
            f"（旧版本 {old_version} 未复用）"
            f" 指纹={decision_fingerprint(batch, result, selection)}"
        )
        print(
            f"  旧确认输入：candidate/version={chosen}/{old_version} -> 输出："
            f"拒绝 {stale_version['code']}｜{stale_version['message']}"
        )
    else:
        print("  新批无可行候选，旧票、晚到结果与旧确认均不得应用。")
    print(f"  历史批次：{room['superseded_batch_ids']}")


def main(argv: Sequence[str] | None = None) -> None:
    """无参数跑模拟样例；给三个路径则读真实数据，打印两条链路。"""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) == 3:
        fixture = read_json(args[0])
        dataset = load_dataset(args[1], args[2])
    elif args:
        raise SystemExit(
            "用法：python -m algorithm.decision [fixture poi travel]"
        )
    else:
        fixture = read_json("fixtures/demo-trip.json")
        dataset = demo_dataset()
    room, batch, version = _scenario_normal(fixture, dataset)
    _scenario_reopen(fixture, dataset, room, batch, version)


if __name__ == "__main__":
    main()
