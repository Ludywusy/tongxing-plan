"""校验模型草稿，生成只读响应，不持有成员凭证或写入房间。"""

import json
import logging
import re
from copy import deepcopy
from pathlib import Path
from time import monotonic
from uuid import uuid4

from jsonschema import Draft202012Validator
from pydantic import ValidationError
from referencing import Registry, Resource
from starlette.concurrency import run_in_threadpool

from algorithm.draft_validator import (
    TRANSPORT_LIST_END, TRANSPORT_NAMES, explicit_transport_list, normalized_value, validate_draft,
)
from backend.extraction_provider import PROMPT_VERSION, ExtractionFailure, ExtractionProvider
from backend.models import PreferencesRequest
from backend.storage import RoomStore, StorageError

LOG = logging.getLogger(__name__)
SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
DRAFT_SCHEMA = json.loads((SCHEMAS / "preference-draft.schema.json").read_text(encoding="utf-8"))
RESPONSE_SCHEMA = json.loads((SCHEMAS / "preference-draft-response.schema.json").read_text(encoding="utf-8"))
DRAFT = Draft202012Validator(DRAFT_SCHEMA)
RESPONSE = Draft202012Validator(
    RESPONSE_SCHEMA,
    registry=Registry().with_resource(DRAFT_SCHEMA["$id"], Resource.from_contents(DRAFT_SCHEMA)),
)


# 这里的口语只用于核对原文。不会给用户添加交通选项，也不扩展可提交的代码表。
_MODE_WORDS = {**TRANSPORT_NAMES, "骑车": "bicycle", "单车": "bicycle",
               "走路": "walk", "出租车": "taxi", "公共汽车": "bus"}


def _mode_pattern(word: str) -> str:
    if word.isascii():
        return rf"(?<![a-zA-Z0-9_]){re.escape(word)}(?![a-zA-Z0-9_])"
    return r"步行(?!街)" if word == "步行" else re.escape(word)


_MODE_PATTERN = re.compile("|".join(map(_mode_pattern, _MODE_WORDS)))
_LIST_END = re.compile(TRANSPORT_LIST_END)
_NEGATED = re.compile(
    r"不(?:太)?(?:能|可|会|喜欢|愿|想|要|接受|行|考虑|允许|选|坐|乘|骑|搭|走|打车|步行|支持|方便|适合)"
    r"|别(?:坐|乘|骑|搭|走|打车|步行)|拒绝|排除|除了|除外|以外|禁止|无法|避免"
)


def _mentioned_modes(fragment: str) -> set[str]:
    return {_MODE_WORDS[m.group()] for m in _MODE_PATTERN.finditer(fragment)}


def _transport_supported(field: dict, text: str) -> bool:
    evidence = field.get("raw_text")
    modes = set(normalized_value("allowed_transport", field["value"] or []))
    if not evidence or not modes or _mentioned_modes(evidence) != modes:
        return False
    # 片段的边界不能把 business 中的 bus 或步行街中的步行变成独立选项。
    if not modes.issubset(_mentioned_modes(text)):
        return False
    # 若模型恰好截掉“这三种均可”等限定，仍按原文核对数量和分隔符。
    for match in re.finditer(re.escape(evidence), text):
        tail = _LIST_END.match(text, match.end())
        if tail and not explicit_transport_list(evidence + tail.group(), modes):
            return False
    # 模型可能只截取肯定的半句。核对本人原文中涉及这些方式的其他分句，
    # 不把其他字段的否定（例如“不去画廊”）当作交通限制。
    for clause in re.split(r"[，,。；;！？!?\n]|但是?|不过|然而|可是", text):
        mentioned = _mentioned_modes(clause)
        if _NEGATED.search(clause) and modes.intersection(mentioned):
            return False
        if (mentioned and mentioned != modes and clause not in evidence
                and re.search(r"只(?:接受|考虑|选|坐)", clause)):
            return False
    return True


def checked_fields(raw: dict, text: str, trip_date: str) -> dict:
    if not DRAFT.is_valid(raw):
        raise ExtractionFailure("invalid_output")
    fields = deepcopy(raw["fields"])
    for item in fields.values():
        evidence = item.get("raw_text")
        if not evidence or evidence not in text:
            item["raw_text"] = None

    transport = fields["allowed_transport"]
    if not (transport.get("raw_text") or "").strip():
        transport["raw_text"] = None
    if transport["state"] == "resolved" and not _transport_supported(transport, text):
        transport["state"] = "ambiguous"

    # 空禁忌只接受原文有依据的明确回答，未提及不能默认为无限制。
    taboo = fields["taboo_tags"]
    if taboo["state"] == "resolved" and taboo["value"] == [] and not taboo["raw_text"]:
        taboo.update(state="missing", value=None)
    issues = validate_draft({"fields": fields}, trip_date)["issues"]
    for issue in issues:
        name = issue["field"].split("/")[2]
        field = fields[name]
        if issue["code"] in ("TIME_REVERSED", "DATE_CONFLICT", "TABOO_CONFLICT"):
            field["state"] = "conflict"
        elif field["state"] == "resolved":
            field["state"] = "ambiguous"
        if issue["code"] == "BUDGET_SCOPE_UNCLEAR" and fields["budget_basis"]["state"] == "resolved":
            fields["budget_basis"]["state"] = "ambiguous"
        if issue["code"] == "TABOO_CONFLICT" and fields.get("must_visit_tags", {}).get("value"):
            fields["must_visit_tags"]["state"] = "conflict"

    # 仅暴露校验通过的规范值。保留倒置时间窗，便于按子路径纠正。
    public = {}
    draft = {}
    for name, field in fields.items():
        state, value = field["state"], field["value"]
        public[name] = {"state": state}
        if state == "resolved":
            public[name]["value"] = draft[name] = normalized_value(name, value)
        elif name == "available_windows" and value and state != "missing":
            public[name]["value"] = value

    try:
        PreferencesRequest.model_validate(draft)
    except ValidationError as exc:
        if not issues or any(err["type"] != "missing" or len(err["loc"]) != 1 for err in exc.errors()):
            raise ExtractionFailure("invalid_output") from None
    return {"status": "needs_clarification" if issues else "ready",
            "fields": public, "draft": draft, "issues": issues}


async def extract_preferences(store: RoomStore, provider: ExtractionProvider,
                              room_id: str, token: str, text: str) -> dict:
    context = await run_in_threadpool(store.extraction_context, room_id, token)
    request_id = f"extract-{uuid4().hex}"
    started = monotonic()
    prompt_version = getattr(provider, "prompt_version", PROMPT_VERSION)
    outcome = "error"
    try:
        raw = await provider.extract(text, context["trip_date"], context["timezone"])
        result = checked_fields(raw, text, context["trip_date"])
        response = {
            "request_id": request_id, "schema_version": "preference-draft-v1",
            "context": context, "extraction": {
                "mode": provider.mode, "model_version": provider.model, "prompt_version": prompt_version,
            },
            **result,
        }
        if not RESPONSE.is_valid(response):
            raise ExtractionFailure("invalid_output")
        current = await run_in_threadpool(store.extraction_context, room_id, token)
        if current["collection_round"] != context["collection_round"]:
            raise StorageError(409, "STALE_COLLECTION_ROUND", "房间已进入新的收集轮次，请刷新后重新抽取。", {
                "request_id": request_id, "requested_collection_round": context["collection_round"],
                "current_collection_round": current["collection_round"],
            })
        outcome = result["status"]
        return response
    except ExtractionFailure as exc:
        outcome = str(exc)
        raise StorageError(503, "EXTRACTION_UNAVAILABLE", "暂时无法抽取，请稍后重试或手动填写。",
                           {"request_id": request_id, "reason": outcome}) from None
    except StorageError as exc:
        outcome = exc.code
        raise
    finally:
        LOG.info("request_id=%s mode=%s model=%s prompt=%s outcome=%s elapsed_ms=%d",
                 request_id, provider.mode, provider.model, prompt_version, outcome, (monotonic() - started) * 1000)
