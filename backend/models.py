"""共享房间接口的请求校验和公开响应。"""

from datetime import date
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationInfo, field_validator

from algorithm.conflict_detector import parse_time
from core.transport_codes import CANONICAL, normalize_transports


NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
NonNegativeInt = Annotated[int, Field(ge=0)]
RoomRole = Literal["organizer", "member"]
RoomPhase = Literal["collecting", "candidates", "confirming", "executing"]
PlanVersion = Annotated[str, StringConstraints(pattern=r"^v[1-9][0-9]*$")]
Declaration = Literal["must", "prefer", "none", "unsure"]


class RequestModel(BaseModel):
    # 凭证决定操作者。拒绝额外的 member_id、actor_id、role 等字段。
    model_config = ConfigDict(strict=True, extra="forbid")


class CreateRoomRequest(RequestModel):
    room_name: NonBlank
    display_name: NonBlank
    trip_date: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    timezone: Literal["Asia/Shanghai"]

    @field_validator("trip_date")
    @classmethod
    def valid_calendar_date(cls, value: str) -> str:
        date.fromisoformat(value)
        return value


class JoinRoomRequest(RequestModel):
    invite_code: NonBlank
    display_name: NonBlank

    @field_validator("invite_code")
    @classmethod
    def normalize_invite_code(cls, value: str) -> str:
        return value.upper()


class ExtractionRequest(RequestModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class TimeWindow(RequestModel):
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def require_offset(cls, value: str) -> str:
        if "T" not in value:
            raise ValueError("请填写带时区偏移的 ISO 8601 时间。")
        try:
            # 此时也检查该时刻能否转换成快照使用的房间时区。
            parse_time(value).astimezone(ZoneInfo("Asia/Shanghai"))
        except (ValueError, OverflowError) as exc:
            raise ValueError("请填写带时区偏移的 ISO 8601 时间。") from exc
        return value

    @field_validator("end")
    @classmethod
    def end_after_start(cls, value: str, info: ValidationInfo) -> str:
        start = info.data.get("start")
        if start is not None and parse_time(value) <= parse_time(start):
            raise ValueError("结束时间必须晚于开始时间。")
        return value


class RouteRequest(RequestModel):
    from_id: NonBlank
    to_id: NonBlank
    departure: str
    mode: NonBlank
    dataset_version: NonBlank

    @field_validator("departure")
    @classmethod
    def require_offset(cls, value: str) -> str:
        return TimeWindow.require_offset(value)

    @field_validator("mode")
    @classmethod
    def require_mode(cls, value: str) -> str:
        if value not in CANONICAL:
            raise ValueError("请选择规范交通方式。")
        return value


class BudgetBasis(RequestModel):
    includes_transport: Literal[True]
    scope: Literal["per_person"]
    share_rule: None = None

    @field_validator("includes_transport", mode="before")
    @classmethod
    def require_boolean_true(cls, value: object) -> object:
        # Literal[True] 会把整数 1 当作相等，接口只接受 JSON 布尔值 true。
        if value is not True:
            raise ValueError("请确认预算包含往返交通。")
        return value


class PreferencesRequest(RequestModel):
    available_windows: Annotated[list[TimeWindow], Field(min_length=1)]
    budget_cap: NonNegativeInt
    budget_basis: BudgetBasis
    allowed_transport: Annotated[list[NonBlank], Field(min_length=1)]
    taboo_tags: list[NonBlank]
    must_visit_tags: list[NonBlank] = Field(default_factory=list)
    interest_tags: list[NonBlank] = Field(default_factory=list)
    interest_weight: dict[NonBlank, NonNegativeInt] = Field(default_factory=dict)
    walk_tolerance: NonNegativeInt = 0
    declared_level: dict[NonBlank, Declaration] = Field(default_factory=dict)

    @field_validator("allowed_transport")
    @classmethod
    def require_concrete_transport(cls, values: list[str]) -> list[str]:
        normalized = normalize_transports(values)
        if any(value not in CANONICAL for value in normalized):
            raise ValueError("请选择地铁、公交、打车、步行或自行车，交通码区分大小写。")
        return normalized


class Member(BaseModel):
    member_id: str
    display_name: str
    role: RoomRole


class PublishCandidatesRequest(RequestModel):
    collection_round: Annotated[int, Field(ge=1)]
    preference_revision: NonNegativeInt


class BatchRequest(RequestModel):
    candidate_batch_id: NonBlank


class VoteRequest(BatchRequest):
    candidate_id: NonBlank


class SelectionRequest(VoteRequest):
    expected_plan_version: PlanVersion | None


class ConfirmationRequest(RequestModel):
    candidate_id: NonBlank
    version: PlanVersion


class ExportRequest(ConfirmationRequest):
    kind: Literal["calendar", "notification"]


class ExportConfirmation(ExportRequest):
    preview_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    confirmed: bool

    @field_validator("confirmed")
    @classmethod
    def explicit_consent(cls, value: bool) -> bool:
        if not value:
            raise ValueError("该操作需要本人明确确认。")
        return value


class Membership(BaseModel):
    room_id: str
    phase: Literal["collecting"]
    member: Member
    member_token: str


class CreatedRoom(Membership):
    invite_code: str
    capacity: int


class SubmissionProgress(BaseModel):
    submitted_count: int
    required_count: int


class SavedPreferences(BaseModel):
    room_id: str
    member_id: str
    submission_status: Literal["submitted"]
    submission_progress: SubmissionProgress
    preference_revision: int


class SnapshotMember(Member):
    submission_status: Literal["pending", "submitted"]


class RoomSummary(BaseModel):
    common_windows: list[TimeWindow]
    common_allowed_transport: list[str]
    min_budget_cap: int


class PlanReference(BaseModel):
    candidate_id: str
    version: PlanVersion


class ConfirmationProgress(BaseModel):
    mode: Literal["member_confirmation"]
    confirmed_member_ids: list[str]
    required_count: int


class SelectionResult(BaseModel):
    room_id: str
    phase: Literal["confirming"]
    selected_plan: PlanReference
    locked_plan: PlanReference | None
    confirmation_progress: ConfirmationProgress


class ConfirmationResult(SelectionResult):
    phase: Literal["confirming", "executing"]
    accepted_new: bool


class CandidateBatch(BaseModel):
    candidate_batch_id: str
    preference_revision: int
    input_hash: str
    dataset_version: str
    planner_version: str
    feasible_count: int
    summary_message: str | None


class VotingProgress(BaseModel):
    status: Literal["open", "frozen", "unavailable"]
    voted_count: int
    required_count: int
    counts: dict[str, int]
    my_candidate_id: str | None
    recommended_candidate_id: str | None


class PublishedPlan(PlanReference):
    candidate_batch_id: str
    dataset_version: str
    display_name: str
    window: TimeWindow
    cost_per_member: dict[str, int]
    team_cost: int
    nodes: list[dict]
    source: dict
    route: dict | None


class ActivePlan(PublishedPlan):
    started_by: str
    started_at: str


class RoomSnapshot(BaseModel):
    room_id: str
    room_name: str
    trip_date: str
    timezone: str
    phase: RoomPhase
    capacity: int
    organizer_member_id: str
    viewer_member_id: str
    members: list[SnapshotMember]
    submission_progress: SubmissionProgress
    summary: RoomSummary | None
    collection_round: int
    preference_revision: int
    candidate_batch: CandidateBatch | None
    voting: VotingProgress | None
    candidates: list[dict] = Field(default_factory=list)
    selected_plan: PlanReference | None = None
    locked_plan: PlanReference | None = None
    active_plan: ActivePlan | None = None
    confirmation_progress: ConfirmationProgress | None = None
    pending_change: None = None


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict


class ErrorResponse(BaseModel):
    error: ErrorDetail
