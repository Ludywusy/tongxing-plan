"""校验模型草稿，生成只读响应，不持有成员凭证或写入房间。"""

import json
import logging
from copy import deepcopy
from pathlib import Path
from time import monotonic
from uuid import uuid4

from jsonschema import Draft202012Validator
from pydantic import ValidationError
from referencing import Registry, Resource
from starlette.concurrency import run_in_threadpool

from algorithm.draft_validator import normalized_value, validate_draft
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


def checked_fields(raw: dict, text: str, trip_date: str) -> dict:
    if not DRAFT.is_valid(raw):
        raise ExtractionFailure("invalid_output")
    fields = deepcopy(raw["fields"])
    for item in fields.values():
        evidence = item.get("raw_text")
        if not evidence or evidence not in text:
            item["raw_text"] = None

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
    outcome = "error"
    try:
        raw = await provider.extract(text, context["trip_date"], context["timezone"])
        result = checked_fields(raw, text, context["trip_date"])
        response = {
            "request_id": request_id, "schema_version": "preference-draft-v1",
            "context": context, "extraction": {
                "mode": provider.mode, "model_version": provider.model, "prompt_version": PROMPT_VERSION,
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
                 request_id, provider.mode, provider.model, PROMPT_VERSION, outcome, (monotonic() - started) * 1000)
