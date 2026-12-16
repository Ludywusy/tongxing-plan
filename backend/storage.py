"""保存房间、候选批次、选票和各版本的成员确认。"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from algorithm.conflict_detector import REQUIRED_MEMBER_IDS
from algorithm.planner_service import PlanningUnavailable, generate_candidates
from backend.change_planner import preview_change
from backend.models import ChangePreview, PreferencesRequest
from backend.routes import freeze_route
from backend.rules_adapter import load_candidate_pool, project_members

_CAPACITY = len(REQUIRED_MEMBER_IDS)
_ORGANIZER = REQUIRED_MEMBER_IDS[0]
_RUNNING = ("executing", "change_pending")
_INVITE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS rooms (
        room_id TEXT PRIMARY KEY NOT NULL,
        invite_code TEXT NOT NULL UNIQUE,
        room_name TEXT NOT NULL,
        trip_date TEXT NOT NULL,
        timezone TEXT NOT NULL,
        phase TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS members (
        room_id TEXT NOT NULL REFERENCES rooms (room_id),
        member_id TEXT NOT NULL,
        display_name TEXT NOT NULL,
        token_hash TEXT NOT NULL UNIQUE,
        preferences TEXT,
        PRIMARY KEY (room_id, member_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS request_replays (
        operation TEXT NOT NULL,
        key_hash TEXT NOT NULL,
        request_hash TEXT NOT NULL,
        response TEXT NOT NULL,
        PRIMARY KEY (operation, key_hash)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS candidate_batches (
        batch_id TEXT PRIMARY KEY NOT NULL,
        room_id TEXT NOT NULL REFERENCES rooms (room_id),
        collection_round INTEGER NOT NULL,
        preference_revision INTEGER NOT NULL,
        input_hash TEXT NOT NULL,
        dataset_version TEXT NOT NULL,
        planner_version TEXT NOT NULL,
        candidates TEXT NOT NULL,
        summary_message TEXT,
        UNIQUE (room_id, collection_round)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS votes (
        batch_id TEXT NOT NULL REFERENCES candidate_batches (batch_id),
        member_id TEXT NOT NULL,
        candidate_id TEXT NOT NULL,
        PRIMARY KEY (batch_id, member_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS plans (
        room_id TEXT NOT NULL REFERENCES rooms (room_id),
        plan_number INTEGER NOT NULL,
        batch_id TEXT NOT NULL REFERENCES candidate_batches (batch_id),
        candidate_id TEXT NOT NULL,
        PRIMARY KEY (room_id, plan_number)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS confirmations (
        room_id TEXT NOT NULL,
        plan_number INTEGER NOT NULL,
        member_id TEXT NOT NULL,
        confirmed_at TEXT NOT NULL,
        PRIMARY KEY (room_id, plan_number, member_id),
        FOREIGN KEY (room_id, plan_number) REFERENCES plans (room_id, plan_number)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS trip_starts (
        room_id TEXT PRIMARY KEY NOT NULL,
        plan_number INTEGER NOT NULL,
        started_by TEXT NOT NULL,
        started_at TEXT NOT NULL,
        FOREIGN KEY (room_id, plan_number) REFERENCES plans (room_id, plan_number),
        FOREIGN KEY (room_id, started_by) REFERENCES members (room_id, member_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS plan_changes (
        preview_id TEXT PRIMARY KEY NOT NULL,
        room_id TEXT NOT NULL,
        base_number INTEGER NOT NULL,
        preview TEXT NOT NULL,
        previous_confirmation TEXT NOT NULL,
        basis_hash TEXT NOT NULL,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','cancelled','applied','invalidated')),
        decided_by TEXT,
        decided_at TEXT,
        result_number INTEGER,
        CHECK ((status = 'applied' AND result_number IS NOT NULL AND result_number = base_number + 1)
               OR (status <> 'applied' AND result_number IS NULL)),
        UNIQUE (room_id, result_number),
        FOREIGN KEY (room_id, base_number) REFERENCES plans (room_id, plan_number),
        FOREIGN KEY (room_id, result_number) REFERENCES plans (room_id, plan_number),
        FOREIGN KEY (room_id, created_by) REFERENCES members (room_id, member_id),
        FOREIGN KEY (room_id, decided_by) REFERENCES members (room_id, member_id)
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS one_pending_change ON plan_changes(room_id)
    WHERE status = 'pending'
    """,
)
_ROOM_MIGRATION = {
    "collection_round": 1,
    "preference_revision": 0,
}


class StorageError(Exception):
    """由 HTTP 层转换为契约中的错误响应。"""

    def __init__(
        self, status_code: int, code: str, message: str, details: dict | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details if details is not None else {}


def _canonical_json(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _planning_hash(room, members, pool) -> str:
    return _digest(_canonical_json({
        "trip_date": room["trip_date"], "timezone": room["timezone"], "members": members,
        "dataset_version": pool.dataset_version, "planner_version": pool.planner_version,
        "dataset_digest": pool.digest,
    }))


def _member(member_id: str, display_name: str) -> dict:
    return {
        "member_id": member_id,
        "display_name": display_name,
        "role": "organizer" if member_id == _ORGANIZER else "member",
    }


class RoomStore:
    """每个操作使用独立连接，确保线程之间不共享事务。"""

    def __init__(self, path: str | Path) -> None:
        if str(path) == ":memory:":
            raise ValueError("RoomStore requires a file-backed database.")
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction(write=True) as connection:
            for statement in _SCHEMA:
                connection.execute(statement)
            existing_columns = {row["name"] for row in connection.execute("PRAGMA table_info(rooms)")}
            for column, initial in _ROOM_MIGRATION.items():
                if column not in existing_columns:
                    connection.execute(f"ALTER TABLE rooms ADD COLUMN {column} INTEGER NOT NULL DEFAULT {initial}")

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            try:
                # 写入先锁定名额或偏好记录所处的数据库，避免先读再争夺写锁。
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield connection
                connection.commit()
            except sqlite3.OperationalError as exc:
                connection.rollback()
                code = getattr(exc, "sqlite_errorcode", 0) & 0xff
                if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise StorageError(503, "STORAGE_BUSY", "房间正在保存，请稍后重试。") from exc
                raise
            except BaseException:
                connection.rollback()
                raise

    @staticmethod
    def _replay(
        connection: sqlite3.Connection, operation: str, key_hash: str, request_hash: str
    ) -> dict | None:
        row = connection.execute(
            "SELECT request_hash, response FROM request_replays WHERE operation = ? AND key_hash = ?",
            (operation, key_hash),
        ).fetchone()
        if row is None:
            return None
        if row["request_hash"] != request_hash:
            raise StorageError(409, "IDEMPOTENCY_CONFLICT", "同一个请求键已用于另一份请求。")
        return json.loads(row["response"])

    @staticmethod
    def _remember(
        connection: sqlite3.Connection, operation: str, key_hash: str, request_hash: str,
        response: dict,
    ) -> None:
        # 重试需要原凭证，此响应随数据库留在团队受限目录。鉴权表仅保存凭证哈希。
        connection.execute(
            "INSERT INTO request_replays (operation, key_hash, request_hash, response) VALUES (?, ?, ?, ?)",
            (operation, key_hash, request_hash, _canonical_json(response)),
        )

    @staticmethod
    def _add_member(
        connection: sqlite3.Connection, room_id: str, member_id: str, display_name: str
    ) -> str:
        token = secrets.token_urlsafe(32)
        connection.execute(
            "INSERT INTO members (room_id, member_id, display_name, token_hash) VALUES (?, ?, ?, ?)",
            (room_id, member_id, display_name, _digest(token)),
        )
        return token

    @staticmethod
    def _invite_code(connection: sqlite3.Connection) -> str:
        while True:
            code = "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(8))
            if connection.execute(
                "SELECT 1 FROM rooms WHERE invite_code = ?", (code,)
            ).fetchone() is None:
                return code

    @staticmethod
    def _authorize(
        connection: sqlite3.Connection, room_id: str, token: str
    ) -> tuple[sqlite3.Row, str]:
        member = connection.execute(
            "SELECT room_id, member_id FROM members WHERE token_hash = ?", (_digest(token),)
        ).fetchone()
        if member is None:
            raise StorageError(401, "MEMBER_TOKEN_INVALID", "成员凭证无效，请重新确认本机身份。")
        room = connection.execute(
            """
            SELECT room_id, room_name, trip_date, timezone, phase, collection_round, preference_revision
            FROM rooms WHERE room_id = ?
            """,
            (room_id,),
        ).fetchone()
        if room is None:
            raise StorageError(404, "ROOM_NOT_FOUND", "找不到该房间，请刷新后重试。")
        if member["room_id"] != room_id:
            raise StorageError(403, "FORBIDDEN", "此成员凭证不能访问该房间。")
        return room, member["member_id"]

    @staticmethod
    def _require_collecting(room: sqlite3.Row) -> None:
        if room["phase"] != "collecting":
            raise StorageError(
                409, "INVALID_PHASE", "当前阶段不能加入房间或提交偏好。",
                {"phase": room["phase"]},
            )

    def create_room(self, payload: dict, idempotency_key: str) -> dict:
        key_hash = _digest(idempotency_key)
        request_hash = _digest(_canonical_json(payload))
        with self._transaction(write=True) as connection:
            replay = self._replay(connection, "create", key_hash, request_hash)
            if replay is not None:
                return replay
            room_id = f"r-{uuid4().hex}"
            invite_code = self._invite_code(connection)
            connection.execute(
                """
                INSERT INTO rooms (room_id, invite_code, room_name, trip_date, timezone, phase)
                VALUES (?, ?, ?, ?, ?, 'collecting')
                """,
                (room_id, invite_code, payload["room_name"], payload["trip_date"], payload["timezone"]),
            )
            name = payload["display_name"]
            token = self._add_member(connection, room_id, _ORGANIZER, name)
            response = {
                "room_id": room_id,
                "invite_code": invite_code,
                "phase": "collecting",
                "capacity": _CAPACITY,
                "member": _member(_ORGANIZER, name),
                "member_token": token,
            }
            self._remember(connection, "create", key_hash, request_hash, response)
            return response

    def join_room(self, payload: dict, idempotency_key: str) -> dict:
        payload = {**payload, "invite_code": payload["invite_code"].strip().upper()}
        key_hash = _digest(idempotency_key)
        request_hash = _digest(_canonical_json(payload))
        with self._transaction(write=True) as connection:
            replay = self._replay(connection, "join", key_hash, request_hash)
            if replay is not None:
                return replay
            room = connection.execute(
                "SELECT room_id, phase FROM rooms WHERE invite_code = ?", (payload["invite_code"],)
            ).fetchone()
            if room is None:
                raise StorageError(404, "INVITE_NOT_FOUND", "邀请码无效，请检查后重试。")
            self._require_collecting(room)
            room_id = room["room_id"]
            reserved = {
                member["member_id"] for member in connection.execute(
                    "SELECT member_id FROM members WHERE room_id = ?", (room_id,)
                )
            }
            member_id = next((member for member in REQUIRED_MEMBER_IDS if member not in reserved), None)
            if member_id is None:
                raise StorageError(
                    409, "ROOM_FULL", "房间人数已满。",
                    {"member_count": len(reserved), "capacity": _CAPACITY},
                )
            name = payload["display_name"]
            token = self._add_member(connection, room_id, member_id, name)
            response = {
                "room_id": room_id,
                "phase": room["phase"],
                "member": _member(member_id, name),
                "member_token": token,
            }
            self._remember(connection, "join", key_hash, request_hash, response)
            return response

    def extraction_context(self, room_id: str, token: str) -> dict:
        # 模型调用前后分别读取，网络等待期间不占用 SQLite 事务。
        with self._transaction() as connection:
            room, member_id = self._authorize(connection, room_id, token)
            self._require_collecting(room)
            return {
                "room_id": room_id, "member_id": member_id, "trip_date": room["trip_date"],
                "timezone": room["timezone"], "collection_round": room["collection_round"],
            }

    def save_preferences(self, room_id: str, token: str, payload: dict) -> dict:
        preferences = _canonical_json(PreferencesRequest.model_validate(payload).model_dump(mode="json"))
        with self._transaction(write=True) as connection:
            room, member_id = self._authorize(connection, room_id, token)
            self._require_collecting(room)
            prior = connection.execute(
                "SELECT preferences FROM members WHERE room_id = ? AND member_id = ?",
                (room_id, member_id),
            ).fetchone()["preferences"]
            revision = room["preference_revision"]
            if prior is not None:
                prior = _canonical_json(PreferencesRequest.model_validate_json(prior).model_dump(mode="json"))
            if preferences != prior:
                revision += 1
                connection.execute(
                    "UPDATE members SET preferences = ? WHERE room_id = ? AND member_id = ?",
                    (preferences, room_id, member_id),
                )
                connection.execute(
                    "UPDATE rooms SET preference_revision = ? WHERE room_id = ?", (revision, room_id)
                )
            count = connection.execute(
                "SELECT COUNT(*) FROM members WHERE room_id = ? AND preferences IS NOT NULL",
                (room_id,),
            ).fetchone()[0]
            return {
                "room_id": room_id,
                "member_id": member_id,
                "submission_status": "submitted",
                "submission_progress": {"submitted_count": count, "required_count": _CAPACITY},
                "preference_revision": revision,
            }

    def get_snapshot(self, room_id: str, token: str) -> dict:
        with self._transaction() as connection:
            room, member_id = self._authorize(connection, room_id, token)
            return self._snapshot(connection, room, member_id)

    def route_context(self, room_id: str, token: str) -> str:
        with self._transaction() as connection:
            room, _ = self._authorize(connection, room_id, token)
            return room["trip_date"]

    @staticmethod
    def _roster(connection: sqlite3.Connection, room_id: str) -> list[dict]:
        rows = connection.execute(
            "SELECT member_id, display_name, preferences FROM members WHERE room_id = ? ORDER BY member_id",
            (room_id,),
        )
        return [
            {
                **_member(row["member_id"], row["display_name"]),
                "preferences": json.loads(row["preferences"]) if row["preferences"] is not None else None,
            }
            for row in rows
        ]

    @staticmethod
    def _batch(connection: sqlite3.Connection, room: sqlite3.Row) -> sqlite3.Row | None:
        return connection.execute(
            "SELECT * FROM candidate_batches WHERE room_id = ? AND collection_round = ?",
            (room["room_id"], room["collection_round"]),
        ).fetchone()

    @staticmethod
    def _require_organizer(member_id: str) -> None:
        if member_id != _ORGANIZER:
            raise StorageError(403, "FORBIDDEN", "这个操作需要发起人执行。")

    @staticmethod
    def _require_batch(batch: sqlite3.Row | None, requested: str) -> sqlite3.Row:
        current = batch["batch_id"] if batch is not None else None
        if batch is None or requested != current:
            raise StorageError(
                409, "STALE_CANDIDATE_BATCH", "候选批次已更新，请刷新房间。",
                {"requested_candidate_batch_id": requested, "current_candidate_batch_id": current},
            )
        return batch

    @staticmethod
    def _require_candidate(candidates: list[dict], candidate_id: str) -> None:
        candidate = next((item for item in candidates if item["candidate_id"] == candidate_id), None)
        if candidate is None:
            raise StorageError(404, "CANDIDATE_NOT_FOUND", "当前批次中找不到该候选。")
        result = candidate["rule_result"]
        if result["status"] != "feasible":
            raise StorageError(409, "CANDIDATE_NOT_FEASIBLE", "该候选未通过约束校验。", {"rule_result": result})

    @staticmethod
    def _votes(connection: sqlite3.Connection, batch: sqlite3.Row) -> dict[str, str]:
        return {
            row["member_id"]: row["candidate_id"]
            for row in connection.execute(
                "SELECT member_id, candidate_id FROM votes WHERE batch_id = ?", (batch["batch_id"],)
            )
        }

    @staticmethod
    def _plan(connection: sqlite3.Connection, batch: sqlite3.Row | None) -> dict | None:
        if batch is None:
            return None
        row = connection.execute(
            """
            SELECT plan_number, candidate_id FROM plans WHERE room_id = ? AND batch_id = ?
            ORDER BY plan_number DESC LIMIT 1
            """,
            (batch["room_id"], batch["batch_id"]),
        ).fetchone()
        if row is None:
            return None
        return {"candidate_id": row["candidate_id"], "version": f"v{row['plan_number']}"}

    @staticmethod
    def _plan_state(connection: sqlite3.Connection, room_id: str, plan: dict | None) -> dict:
        locked = progress = None
        if plan is not None:
            approved = connection.execute(
                "SELECT 1 FROM plan_changes WHERE room_id = ? AND result_number = ? AND status = 'applied'",
                (room_id, int(plan["version"][1:])),
            ).fetchone()
            if approved:
                return {"selected_plan": plan, "locked_plan": plan, "confirmation_progress": {
                    "mode": "organizer_change", "confirmed_member_ids": [], "required_count": 0,
                }}
            confirmed = [
                row["member_id"] for row in connection.execute(
                    "SELECT member_id FROM confirmations WHERE room_id = ? AND plan_number = ? ORDER BY member_id",
                    (room_id, int(plan["version"][1:])),
                )
            ]
            progress = {
                "mode": "member_confirmation", "confirmed_member_ids": confirmed, "required_count": _CAPACITY,
            }
            # 读同一个事务内的确认记录，最后一个确认与锁定结果同时可见。
            if set(confirmed) == set(REQUIRED_MEMBER_IDS):
                locked = plan
        return {"selected_plan": plan, "locked_plan": locked, "confirmation_progress": progress}

    @staticmethod
    def _materialize(batch: sqlite3.Row, plan: dict, candidates: list[dict]) -> dict:
        # 只从不可变的发布批次读取。旧库没有分段时仍保留原节点，不以最新报价补写。
        candidate = next((c for c in candidates if c["candidate_id"] == plan["candidate_id"]), None)
        if not candidate or candidate["rule_result"]["status"] != "feasible":
            raise StorageError(409, "CANDIDATE_NOT_FEASIBLE", "所选计划不再可用，请刷新房间。")
        return {
            **plan, "candidate_batch_id": batch["batch_id"], "dataset_version": batch["dataset_version"],
            **{k: candidate[k] for k in ("display_name", "window", "cost_per_member", "team_cost",
                                         "nodes", "source")},
            "route": candidate.get("route"),
        }

    @staticmethod
    def _require_pre_start(room: sqlite3.Row) -> None:
        if room["phase"] not in ("collecting", "candidates", "confirming"):
            raise StorageError(409, "INVALID_PHASE", "行程已开始，请刷新执行页。", {"phase": room["phase"]})

    def _locked(self, connection: sqlite3.Connection, room: sqlite3.Row, requested: dict) -> dict:
        batch = self._batch(connection, room)
        current = self._plan(connection, batch)
        if requested != current:
            raise self._stale_plan(requested, current)
        state = self._plan_state(connection, room["room_id"], current)
        if state["locked_plan"] is None:
            raise StorageError(409, "CONFIRMATIONS_PENDING", "请等待四位成员确认同一版计划。",
                               state["confirmation_progress"])
        return self._materialize(batch, current, json.loads(batch["candidates"]))

    def _execution(self, connection, room, batch, plan, candidates):
        """重放每次决定的冻结快照。读房间和导出都不重查报价或调用规划器。"""
        room_id = room["room_id"]
        start = connection.execute(
            "SELECT plan_number, started_by, started_at FROM trip_starts WHERE room_id = ?", (room_id,),
        ).fetchone()
        inconsistent = StorageError(409, "INVALID_PHASE", "执行记录与当前计划不一致，请核查房间。")
        if not start or not plan:
            raise inconsistent
        number = start["plan_number"]
        active = {
            **self._materialize(batch, {**plan, "version": f"v{number}"}, candidates),
            "started_by": start["started_by"], "started_at": start["started_at"],
        }
        pending, history = None, []
        for row in connection.execute("SELECT * FROM plan_changes WHERE room_id = ? ORDER BY rowid", (room_id,)):
            preview = json.loads(row["preview"])
            if (row["base_number"] != number or preview["candidate_id"] != plan["candidate_id"]
                    or preview["base_version"] != active["version"] or pending is not None):
                raise inconsistent
            if row["status"] == "pending":
                pending = preview
                continue
            if row["status"] == "applied":
                number = row["result_number"]
                active.update({key: preview["replacement"][key] for key in (
                    "display_name", "window", "nodes", "cost_per_member", "team_cost", "route"
                )})
                active["version"] = f"v{number}"
            history.append({
                "preview_id": row["preview_id"], "candidate_id": plan["candidate_id"],
                "base_version": preview["base_version"], "result_version": active["version"],
                "status": row["status"], "event": preview["event"],
                "reason": preview["reason"] if row["status"] != "invalidated" else "变更依据已更新，请重新预览。",
                "decided_by": row["decided_by"], "decided_at": row["decided_at"],
                "previous_confirmation": json.loads(row["previous_confirmation"]),
                "changed_node_ids": preview["changed_node_ids"] if row["status"] == "applied" else [],
            })
        if active["version"] != plan["version"] or (pending is not None) != (room["phase"] == "change_pending"):
            raise inconsistent
        return {"active_plan": active, "pending_change": pending, "change_history": history}

    def _snapshot(self, connection: sqlite3.Connection, room: sqlite3.Row, member_id: str) -> dict:
        batch = self._batch(connection, room)
        plan = self._plan(connection, batch)
        candidates = []
        metadata = voting = None
        if batch is not None:
            candidates = json.loads(batch["candidates"])
            scores = {
                item["candidate_id"]: item["score"]["group_score"]
                for item in candidates if item["rule_result"]["status"] == "feasible"
            }
            votes = self._votes(connection, batch)
            counts = dict.fromkeys(scores, 0)
            for choice in votes.values():
                counts[choice] += 1
            recommendation = None
            if len(votes) == _CAPACITY:
                recommendation = min(counts, key=lambda candidate_id: (
                    -counts[candidate_id], -scores[candidate_id], candidate_id,
                ))
            metadata = {
                "candidate_batch_id": batch["batch_id"],
                "preference_revision": batch["preference_revision"],
                "input_hash": batch["input_hash"],
                "dataset_version": batch["dataset_version"],
                "planner_version": batch["planner_version"],
                "feasible_count": len(scores),
                "summary_message": batch["summary_message"],
            }
            voting = {
                "status": "frozen" if plan else "open" if scores else "unavailable",
                "voted_count": len(votes),
                "required_count": _CAPACITY,
                "counts": counts,
                "my_candidate_id": votes.get(member_id),
                "recommended_candidate_id": recommendation,
            }
        execution = {"active_plan": None, "pending_change": None, "change_history": []}
        if room["phase"] in _RUNNING:
            execution = self._execution(connection, room, batch, plan, candidates)
        return {
            **dict(room),
            **execution,
            "capacity": _CAPACITY,
            "organizer_member_id": _ORGANIZER,
            "viewer_member_id": member_id,
            "members": self._roster(connection, room["room_id"]),
            "candidate_batch": metadata,
            "candidates": candidates,
            "voting": voting,
            **self._plan_state(connection, room["room_id"], plan),
        }

    @staticmethod
    def _planning_input(room: sqlite3.Row) -> dict[str, int]:
        return {key: room[key] for key in ("collection_round", "preference_revision")}

    @classmethod
    def _require_planning_input(cls, room: sqlite3.Row, requested: dict, *, changed_pool: bool = False) -> None:
        current = cls._planning_input(room)
        if current != requested or changed_pool:
            raise StorageError(
                409, "STALE_PLANNING_INPUT", "规划输入已更新，请刷新房间后重新发布。",
                {"requested": requested, "current": current},
            )

    def publish_candidates(self, room_id: str, token: str, requested: dict) -> dict:
        with self._transaction() as connection:
            room, member_id = self._authorize(connection, room_id, token)
            self._require_organizer(member_id)
            self._require_planning_input(room, requested)
            if self._batch(connection, room) is not None:
                return self._snapshot(connection, room, member_id)
            self._require_collecting(room)
            roster = self._roster(connection, room_id)
            members = project_members(roster)
            if len(members) != _CAPACITY:
                raise StorageError(
                    409, "MEMBERS_PENDING", "需要四名成员提交偏好后才能发布。",
                    {"member_count": len(roster), "submitted_count": len(members), "required_count": _CAPACITY},
                )
            trip_date, time_zone = room["trip_date"], room["timezone"]

        try:
            pool = load_candidate_pool()
            input_hash = _planning_hash(room, members, pool)
            candidates, summary = generate_candidates(pool, trip_date, time_zone, members)
            for candidate in candidates:
                if candidate["rule_result"]["status"] == "feasible":
                    candidate["route"] = freeze_route(candidate, pool)
        except PlanningUnavailable as exc:
            raise StorageError(503, "PLANNING_UNAVAILABLE", "候选规划暂不可用，请稍后重试。") from exc

        with self._transaction(write=True) as connection:
            room, member_id = self._authorize(connection, room_id, token)
            self._require_planning_input(room, requested)
            if self._batch(connection, room) is not None:
                return self._snapshot(connection, room, member_id)
            self._require_collecting(room)
            try:
                changed_pool = load_candidate_pool().digest != pool.digest
            except PlanningUnavailable as exc:
                raise StorageError(503, "PLANNING_UNAVAILABLE", "候选规划暂不可用，请稍后重试。") from exc
            self._require_planning_input(room, requested, changed_pool=changed_pool)
            connection.execute(
                """
                INSERT INTO candidate_batches (
                    batch_id, room_id, collection_round, preference_revision, input_hash,
                    dataset_version, planner_version, candidates, summary_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"b-{uuid4().hex}", room_id, room["collection_round"], room["preference_revision"],
                 input_hash, pool.dataset_version, pool.planner_version, _canonical_json(candidates), summary),
            )
            return self._transition(connection, room_id, token, "candidates")

    def _transition(self, connection: sqlite3.Connection, room_id: str, token: str, phase: str) -> dict:
        connection.execute("UPDATE rooms SET phase = ? WHERE room_id = ?", (phase, room_id))
        room, member_id = self._authorize(connection, room_id, token)
        return self._snapshot(connection, room, member_id)

    def vote(self, room_id: str, token: str, batch_id: str, candidate_id: str) -> dict:
        with self._transaction(write=True) as connection:
            room, member_id = self._authorize(connection, room_id, token)
            batch = self._require_batch(self._batch(connection, room), batch_id)
            votes = self._votes(connection, batch)
            if votes.get(member_id) == candidate_id:
                return self._snapshot(connection, room, member_id)
            if room["phase"] != "candidates":
                raise StorageError(409, "INVALID_PHASE", "本轮投票已冻结。", {"phase": room["phase"]})
            self._require_candidate(json.loads(batch["candidates"]), candidate_id)
            connection.execute(
                """
                INSERT INTO votes (batch_id, member_id, candidate_id) VALUES (?, ?, ?)
                ON CONFLICT (batch_id, member_id) DO UPDATE SET candidate_id = excluded.candidate_id
                """,
                (batch_id, member_id, candidate_id),
            )
            return self._snapshot(connection, room, member_id)

    @staticmethod
    def _stale_plan(requested: dict, current: dict | None) -> StorageError:
        return StorageError(
            409, "STALE_PLAN_VERSION", "计划已经更新，请刷新房间后查看当前版本。",
            {"requested": requested, "current": current},
        )

    def select(
        self, room_id: str, token: str, batch_id: str, candidate_id: str, expected_version: str | None,
    ) -> dict:
        with self._transaction(write=True) as connection:
            room, member_id = self._authorize(connection, room_id, token)
            self._require_organizer(member_id)
            self._require_pre_start(room)
            batch = self._require_batch(self._batch(connection, room), batch_id)
            current = self._plan(connection, batch)
            if current is not None and current["candidate_id"] == candidate_id:
                return {"room_id": room_id, "phase": room["phase"], **self._plan_state(connection, room_id, current)}
            if expected_version != (current["version"] if current is not None else None):
                raise self._stale_plan({"candidate_id": candidate_id, "version": expected_version}, current)
            self._require_candidate(json.loads(batch["candidates"]), candidate_id)
            voted = len(self._votes(connection, batch))
            if voted != _CAPACITY:
                raise StorageError(
                    409, "VOTES_PENDING", "全员投票后才能选定。",
                    {"voted_count": voted, "required_count": _CAPACITY},
                )
            next_number = connection.execute(
                "SELECT COALESCE(MAX(plan_number), 0) + 1 FROM plans WHERE room_id = ?", (room_id,)
            ).fetchone()[0]
            connection.execute(
                "INSERT INTO plans (room_id, plan_number, batch_id, candidate_id) VALUES (?, ?, ?, ?)",
                (room_id, next_number, batch_id, candidate_id),
            )
            connection.execute("UPDATE rooms SET phase = 'confirming' WHERE room_id = ?", (room_id,))
            plan = {"candidate_id": candidate_id, "version": f"v{next_number}"}
            return {"room_id": room_id, "phase": "confirming", **self._plan_state(connection, room_id, plan)}

    def confirm(self, room_id: str, token: str, requested: dict) -> dict:
        with self._transaction(write=True) as connection:
            room, member_id = self._authorize(connection, room_id, token)
            current = self._plan(connection, self._batch(connection, room))
            if current is None or requested != current:
                raise self._stale_plan(requested, current)
            if room["phase"] != "confirming":
                state = self._plan_state(connection, room_id, current)
                if member_id in state["confirmation_progress"]["confirmed_member_ids"]:
                    return {"room_id": room_id, "phase": room["phase"], "accepted_new": False, **state}
                raise StorageError(409, "INVALID_PHASE", "当前阶段不能新增确认。", {"phase": room["phase"]})
            saved = connection.execute(
                """
                INSERT INTO confirmations (room_id, plan_number, member_id, confirmed_at) VALUES (?, ?, ?, ?)
                ON CONFLICT (room_id, plan_number, member_id) DO NOTHING
                """,
                (room_id, int(current["version"][1:]), member_id, datetime.now(timezone.utc).isoformat()),
            )
            return {
                "room_id": room_id, "phase": room["phase"], "accepted_new": saved.rowcount == 1,
                **self._plan_state(connection, room_id, current),
            }

    def _change_context(self, connection, room_id, token, base_version):
        room, actor = self._authorize(connection, room_id, token)
        self._require_organizer(actor)
        if room["phase"] not in _RUNNING:
            raise StorageError(409, "INVALID_PHASE", "请先开始行程。", {"phase": room["phase"]})
        state = self._snapshot(connection, room, actor)
        current = state["selected_plan"]
        if base_version != current["version"]:
            raise self._stale_plan({**current, "version": base_version}, current)
        return state, actor

    @staticmethod
    def _review(state, event, preview_id):
        # 仅核对本机发布时的同一份数据包。持有写锁期间不请求地图或模型。
        members = project_members(state["members"])
        try:
            pool = load_candidate_pool()
            if _planning_hash(state, members, pool) != state["candidate_batch"]["input_hash"]:
                pool = None
        except PlanningUnavailable:
            pool = None
        draft = preview_change(state, pool, event, members)
        if draft["can_apply"]:
            draft["preview_id"] = preview_id
        return ChangePreview.model_validate(draft).model_dump()

    @staticmethod
    def _change_hash(state, draft):
        return _digest(_canonical_json({
            "room_id": state["room_id"], "plan": state["active_plan"], "draft": draft,
            "input_hash": state["candidate_batch"]["input_hash"],
            "confirmation": state["confirmation_progress"],
        }))

    def preview_plan_change(self, room_id: str, token: str, base_version: str, event: dict) -> dict:
        with self._transaction(write=True) as connection:
            state, actor = self._change_context(connection, room_id, token, base_version)
            if state["pending_change"]:
                raise StorageError(409, "CHANGE_PENDING", "请先取消或批准当前预览。")
            draft = self._review(state, event, f"p-{uuid4().hex}")
            if not draft["can_apply"]:
                return {"room_id": room_id, "phase": "executing", "preview": draft}
            connection.execute(
                """
                INSERT INTO plan_changes (
                    preview_id, room_id, base_number, preview, previous_confirmation, basis_hash,
                    created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (draft["preview_id"], room_id, int(base_version[1:]), _canonical_json(draft),
                 _canonical_json(state["confirmation_progress"]), self._change_hash(state, draft),
                 actor, datetime.now(timezone.utc).isoformat()),
            )
            connection.execute("UPDATE rooms SET phase = 'change_pending' WHERE room_id = ?", (room_id,))
            return {"room_id": room_id, "phase": "change_pending", "preview": draft}

    def decide_change(self, room_id: str, token: str, preview_id: str, base_version: str, *, apply: bool) -> dict:
        with self._transaction(write=True) as connection:
            state, actor = self._change_context(connection, room_id, token, base_version)
            current = state["selected_plan"]
            inactive = StorageError(
                409, "PREVIEW_INACTIVE", "此预览已经取消或失效，请按当前计划重新预览。",
                {"preview_id": preview_id, "base_version": base_version, "current": current},
            )
            draft = state["pending_change"]
            row = connection.execute(
                """SELECT basis_hash FROM plan_changes
                   WHERE room_id = ? AND preview_id = ? AND status = 'pending' AND base_number = ?""",
                (room_id, preview_id, int(base_version[1:])),
            ).fetchone()
            if row is None or draft is None or draft["preview_id"] != preview_id:
                raise inactive

            number = None
            status = "cancelled"
            if apply:
                # 同一写事务内复检。以原快照和整份替代为准，旧客户端不能提交或覆盖节点。
                fresh = self._review(state, draft["event"], preview_id)
                if (not fresh["can_apply"] or fresh != draft or fresh["rule_result"]["status"] != "feasible"
                        or self._change_hash(state, fresh) != row["basis_hash"]):
                    status = "invalidated"
                else:
                    number = int(base_version[1:]) + 1
                    connection.execute(
                        "INSERT INTO plans (room_id, plan_number, batch_id, candidate_id) VALUES (?, ?, ?, ?)",
                        (room_id, number, state["candidate_batch"]["candidate_batch_id"], current["candidate_id"]),
                    )
                    status = "applied"

            connection.execute(
                """UPDATE plan_changes SET status = ?, decided_by = ?, decided_at = ?, result_number = ?
                   WHERE room_id = ? AND preview_id = ? AND status = 'pending'""",
                (status, actor, datetime.now(timezone.utc).isoformat(), number, room_id, preview_id),
            )
            connection.execute("UPDATE rooms SET phase = 'executing' WHERE room_id = ?", (room_id,))
            result = {"room_id": room_id, "phase": "executing", "pending_change": None}
            if status == "cancelled":
                return {**result, "retained_plan": current}
            if status == "applied":
                changed = draft["changed_node_ids"]
                old_ids = {n["node_id"] for n in state["active_plan"]["nodes"]}
                return {
                    **result, "applied_plan": {**current, "version": f"v{number}"},
                    "replaced_node_ids": changed,
                    "replacement_node_ids": [n["node_id"] for n in draft["replacement"]["nodes"]
                                             if n["node_id"] not in old_ids],
                }
        # 依据发生变化时提交失效记录，释放未决状态；未写入新计划。
        raise inactive

    def export_source(self, room_id: str, token: str, requested: dict) -> tuple[str, str, dict]:
        # 两次读取都使用同一个只读事务内的身份、版本和内容，不在房间中保存授权。
        with self._transaction() as connection:
            room, member_id = self._authorize(connection, room_id, token)
            if room["phase"] in _RUNNING:
                plan = self._snapshot(connection, room, member_id)["active_plan"]
                current = {key: plan[key] for key in ("candidate_id", "version")}
                if requested != current:
                    raise self._stale_plan(requested, current)
            else:
                plan = self._locked(connection, room, requested)
            return member_id, room["timezone"], plan

    def start_trip(self, room_id: str, token: str, requested: dict) -> dict:
        with self._transaction(write=True) as connection:
            room, member_id = self._authorize(connection, room_id, token)
            self._require_organizer(member_id)
            if room["phase"] in _RUNNING:
                state = self._snapshot(connection, room, member_id)
                current = {key: state["active_plan"][key] for key in ("candidate_id", "version")}
                if requested != current:
                    raise self._stale_plan(requested, current)
                return state
            plan = self._locked(connection, room, requested)
            if room["phase"] != "confirming":
                raise StorageError(409, "INVALID_PHASE", "当前阶段不能开始行程。", {"phase": room["phase"]})
            connection.execute(
                "INSERT INTO trip_starts (room_id, plan_number, started_by, started_at) VALUES (?, ?, ?, ?)",
                (room_id, int(plan["version"][1:]), member_id, datetime.now(timezone.utc).isoformat()),
            )
            return self._transition(connection, room_id, token, "executing")

    def reopen(self, room_id: str, token: str, batch_id: str) -> dict:
        with self._transaction(write=True) as connection:
            room, member_id = self._authorize(connection, room_id, token)
            self._require_organizer(member_id)
            self._require_pre_start(room)
            batch = self._batch(connection, room)
            if room["phase"] == "collecting":
                prior = connection.execute(
                    "SELECT batch_id FROM candidate_batches WHERE room_id = ? AND collection_round = ?",
                    (room_id, room["collection_round"] - 1),
                ).fetchone()
                if prior is not None and prior["batch_id"] == batch_id:
                    return self._snapshot(connection, room, member_id)
            self._require_batch(batch, batch_id)
            connection.execute("UPDATE rooms SET collection_round = collection_round + 1 WHERE room_id = ?", (room_id,))
            return self._transition(connection, room_id, token, "collecting")
