"""FastAPI 共用房间入口，SQLite 负责保存已加入身份与提交状态。"""

import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import StringConstraints
from starlette.exceptions import HTTPException

from algorithm.planner_service import PlanningUnavailable
from backend.exports import confirmed_payload, export_preview
from backend.extraction import extract_preferences
from backend.extraction_provider import ExtractionProvider
from backend.models import (
    AppliedChange, CancelledChange, ChangeDecision, ChangeRequest, PreviewResult,
    BatchRequest, ConfirmationRequest, ConfirmationResult, CreateRoomRequest, CreatedRoom, ErrorResponse,
    ExportConfirmation, ExportRequest, ExtractionRequest, JoinRoomRequest, Membership, PreferencesRequest,
    PublishCandidatesRequest,
    RoomSnapshot, RouteRequest, SavedPreferences, SelectionRequest, SelectionResult, VoteRequest,
)
from backend.routes import RouteProvider
from backend.rules_adapter import load_candidate_pool, project_members, summarize_preferences
from backend.storage import RoomStore, StorageError


API_PREFIX = "/api/v0.1"
DEFAULT_DB = Path(__file__).resolve().parents[1] / "tmp" / "rooms.sqlite3"
IdempotencyKey = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=128),
    Header(alias="Idempotency-Key"),
]
bearer = HTTPBearer(auto_error=False, scheme_name="MemberToken")


def require_member_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    if credentials is None or not credentials.credentials or len(credentials.credentials) > 256:
        raise StorageError(401, "MEMBER_TOKEN_INVALID", "请提供有效的房间成员凭证。")
    return credentials.credentials


def get_store(request: Request) -> RoomStore:
    return request.app.state.room_store


MemberToken = Annotated[str, Depends(require_member_token)]
Store = Annotated[RoomStore, Depends(get_store)]


def error_response(status: int, code: str, message: str, details: dict | None = None) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    if code in {"STORAGE_BUSY", "STORAGE_UNAVAILABLE"}:
        headers["Retry-After"] = "1"
    return JSONResponse(
        status_code=status, headers=headers,
        content={"error": {"code": code, "message": message, "details": details or {}}},
    )


def validation_field(error: dict) -> dict[str, str]:
    source, *parts = error["loc"]
    field = ".".join(str(part) for part in parts) if parts else str(source)
    kind = error["type"]
    if kind == "json_invalid":
        return {"field": "body", "message": "请发送有效的 JSON 内容。"}
    if source == "header" and field.lower() == "idempotency-key":
        return {"field": "Idempotency-Key", "message": "请提供 1–128 字符的操作重试键。"}

    if kind == "extra_forbidden":
        message = "此字段不允许由客户端传入。"
    elif field == "text":
        message = "请填写 1–2000 个字符的出行偏好。"
    elif field == "allowed_transport":
        message = "请至少选择一种可接受的交通方式。"
    elif field == "taboo_tags":
        message = "请填写禁忌标签。明确没有禁忌时请传空列表。"
    elif field == "budget_cap":
        message = "请填写非负整数分的个人预算。"
    elif field == "budget_basis" or field.startswith("budget_basis."):
        message = "请使用含往返交通的个人预算口径。"
    elif kind == "value_error" and field.startswith("available_windows."):
        message = str(error["ctx"]["error"])
    elif field == "available_windows":
        message = "请填写至少一段带时区的可用时间。"
    elif field == "trip_date":
        message = "请填写有效日期，格式为 YYYY-MM-DD。"
    elif kind == "missing":
        message = "请填写此字段。"
    else:
        message = "字段格式或取值不正确。"
    return {"field": field, "message": message}


def public_snapshot(state: dict) -> dict:
    roster = state["members"]
    submitted = project_members(roster)
    # 公开对象只列成员身份和提交标记。整个偏好表留在存储层。
    return {
        "room_id": state["room_id"],
        "room_name": state["room_name"],
        "trip_date": state["trip_date"],
        "timezone": state["timezone"],
        "phase": state["phase"],
        "capacity": state["capacity"],
        "organizer_member_id": state["organizer_member_id"],
        "viewer_member_id": state["viewer_member_id"],
        "members": [
            {"member_id": member["member_id"], "display_name": member["display_name"],
             "role": member["role"], "submission_status":
                 "submitted" if member["preferences"] is not None else "pending"}
            for member in roster
        ],
        "submission_progress": {"submitted_count": len(submitted), "required_count": state["capacity"]},
        "summary": (summarize_preferences(submitted, state["timezone"])
                    if len(submitted) == state["capacity"] else None),
        "collection_round": state["collection_round"],
        "preference_revision": state["preference_revision"],
        "candidate_batch": state["candidate_batch"],
        "candidates": state["candidates"],
        "voting": state["voting"],
        "selected_plan": state["selected_plan"],
        "locked_plan": state["locked_plan"],
        "active_plan": state["active_plan"],
        "confirmation_progress": state["confirmation_progress"],
        "pending_change": state["pending_change"],
        "change_history": state["change_history"],
    }


def create_app(db_path: str | Path | None = None, *, extractor: ExtractionProvider | None = None,
               routes: RouteProvider | None = None) -> FastAPI:
    """测试可传独立文件路径。正常启动从 TONGXING_ROOM_DB 读取空间。"""
    path = Path(db_path if db_path is not None else os.environ.get("TONGXING_ROOM_DB", DEFAULT_DB))
    provider = extractor or ExtractionProvider()
    route_provider = routes or RouteProvider()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.room_store = RoomStore(path)
        yield

    application = FastAPI(
        title="同行计划共享房间", version="2.0.0", lifespan=lifespan,
        responses={422: {"model": ErrorResponse, "description": "请求字段缺失或无效"}},
    )

    @application.exception_handler(StorageError)
    async def storage_error(_request: Request, exc: StorageError) -> JSONResponse:
        return error_response(exc.status_code, exc.code, exc.message, exc.details)

    @application.exception_handler(sqlite3.DatabaseError)
    async def database_error(_request: Request, _exc: sqlite3.DatabaseError) -> JSONResponse:
        # 存储层已经回滚。客户端先刷新，数据库内部错误与路径不进入响应。
        return error_response(503, "STORAGE_UNAVAILABLE", "房间暂时无法保存或读取，请稍后刷新核对。")

    @application.exception_handler(RequestValidationError)
    async def request_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [validation_field(error) for error in exc.errors()]
        return error_response(422, "INVALID_INPUT", "请核对请求字段后重新提交。", {"fields": fields})

    @application.exception_handler(HTTPException)
    async def routing_error(_request: Request, exc: HTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return error_response(404, "ROUTE_NOT_FOUND", "该接口尚未开放或地址有误。")
        if exc.status_code == 405:
            response = error_response(405, "METHOD_NOT_ALLOWED", "该接口不支持此操作方式。")
            if exc.headers:
                response.headers.update(exc.headers)
            return response
        return error_response(exc.status_code, "HTTP_ERROR", "请求未完成。")

    @application.post(f"{API_PREFIX}/rooms", status_code=201, response_model=CreatedRoom)
    def create_room(payload: CreateRoomRequest, key: IdempotencyKey,
                    store: Annotated[RoomStore, Depends(get_store)]) -> dict:
        return store.create_room(payload.model_dump(mode="json"), key)

    @application.post(f"{API_PREFIX}/rooms/join", status_code=201, response_model=Membership)
    def join_room(payload: JoinRoomRequest, key: IdempotencyKey,
                  store: Annotated[RoomStore, Depends(get_store)]) -> dict:
        return store.join_room(payload.model_dump(mode="json"), key)

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/preferences/me/extract",
                      responses={503: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
    async def extract(room_id: str, payload: ExtractionRequest, token: MemberToken, store: Store) -> dict:
        return await extract_preferences(store, provider, room_id, token, payload.text)

    @application.put(f"{API_PREFIX}/rooms/{{room_id}}/preferences/me", response_model=SavedPreferences)
    def save_preferences(room_id: str, payload: PreferencesRequest, token: MemberToken, store: Store) -> dict:
        return store.save_preferences(room_id, token, payload.model_dump(mode="json"))

    @application.get(f"{API_PREFIX}/rooms/{{room_id}}", response_model=RoomSnapshot)
    def get_snapshot(room_id: str, token: MemberToken, store: Store) -> dict:
        return public_snapshot(store.get_snapshot(room_id, token))

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/routes/lookup")
    def lookup_route(room_id: str, payload: RouteRequest, token: MemberToken, store: Store) -> dict:
        trip_date = store.route_context(room_id, token)
        try:
            return route_provider.lookup(payload, load_candidate_pool(), trip_date)
        except PlanningUnavailable as exc:
            raise StorageError(503, "PLANNING_UNAVAILABLE", "路线数据暂不可用，请稍后重试。") from exc

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/candidates/publish", response_model=RoomSnapshot)
    def publish_candidates(room_id: str, payload: PublishCandidatesRequest, token: MemberToken, store: Store) -> dict:
        return public_snapshot(store.publish_candidates(room_id, token, payload.model_dump()))

    @application.put(f"{API_PREFIX}/rooms/{{room_id}}/votes/me", response_model=RoomSnapshot)
    def vote(room_id: str, payload: VoteRequest, token: MemberToken, store: Store) -> dict:
        return public_snapshot(store.vote(room_id, token, payload.candidate_batch_id, payload.candidate_id))

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/selection", response_model=SelectionResult)
    def select(room_id: str, payload: SelectionRequest, token: MemberToken, store: Store) -> dict:
        return store.select(room_id, token, payload.candidate_batch_id, payload.candidate_id, payload.expected_plan_version)

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/confirmations", response_model=ConfirmationResult)
    def confirm(room_id: str, payload: ConfirmationRequest, token: MemberToken, store: Store) -> dict:
        return store.confirm(room_id, token, payload.model_dump())

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/start", response_model=RoomSnapshot)
    def start(room_id: str, payload: ConfirmationRequest, token: MemberToken, store: Store) -> dict:
        return public_snapshot(store.start_trip(room_id, token, payload.model_dump()))

    change_errors = {code: {"model": ErrorResponse} for code in (401, 403, 409, 503)}

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/changes/preview",
                      response_model=PreviewResult, responses=change_errors)
    def preview_change(room_id: str, payload: ChangeRequest, token: MemberToken, store: Store) -> dict:
        return store.preview_plan_change(room_id, token, payload.base_version, payload.event.model_dump())

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/changes/cancel",
                      response_model=CancelledChange, responses=change_errors)
    def cancel_change(room_id: str, payload: ChangeDecision, token: MemberToken, store: Store) -> dict:
        return store.decide_change(room_id, token, payload.preview_id, payload.base_version, apply=False)

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/changes/apply",
                      response_model=AppliedChange, responses=change_errors)
    def apply_change(room_id: str, payload: ChangeDecision, token: MemberToken, store: Store) -> dict:
        return store.decide_change(room_id, token, payload.preview_id, payload.base_version, apply=True)

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/exports/preview")
    def preview(room_id: str, payload: ExportRequest, token: MemberToken, store: Store) -> dict:
        reference = payload.model_dump(include={"candidate_id", "version"})
        member, zone, plan = store.export_source(room_id, token, reference)
        return export_preview(room_id, member, zone, plan, payload.kind)

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/exports/confirm")
    def confirm_export(room_id: str, payload: ExportConfirmation, token: MemberToken, store: Store) -> dict:
        draft = preview(room_id, payload, token, store)
        return confirmed_payload(room_id, draft, payload.preview_id)

    @application.post(f"{API_PREFIX}/rooms/{{room_id}}/reopen", response_model=RoomSnapshot)
    def reopen(room_id: str, payload: BatchRequest, token: MemberToken, store: Store) -> dict:
        return public_snapshot(store.reopen(room_id, token, payload.candidate_batch_id))

    return application


app = create_app()
