"""只生成已复核的日历或通知内容。文件、剪贴板和发送均由客户端掌控。"""

import hashlib
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from algorithm.conflict_detector import parse_time
from backend.storage import StorageError


def _identifier(*parts: object) -> str:
    data = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def _escape(value: str) -> str:
    return (value.replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n")
            .replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;"))


def _fold(line: str) -> str:
    """每行最多 75 个 UTF-8 字节，续行前导空格也参与计数。"""
    lines, chunk, size = [], "", 0
    for ch in line:
        width = len(ch.encode())
        if size + width > 75:
            lines.append(chunk)
            chunk, size = " ", 1
        chunk += ch
        size += width
    return "\r\n".join([*lines, chunk])


def _utc(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def calendar(room_id: str, preview: dict) -> str:
    uid = _identifier(room_id, preview["candidate_id"], preview["version"]) + "@tongxing-plan.local"
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Tongxing Plan//Trip//ZH", "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT", "UID:" + uid, "DTSTAMP:" + _utc(datetime.now(timezone.utc)),
        "DTSTART:" + _utc(parse_time(preview["start"])), "DTEND:" + _utc(parse_time(preview["end"])),
        "SUMMARY:" + _escape(preview["title"]), "LOCATION:" + _escape(preview["meeting_point"]),
        "DESCRIPTION:" + _escape(preview["route_summary"] + "\n版本 " + preview["version"]),
        "END:VEVENT", "END:VCALENDAR",
    ]
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def notification(preview: dict) -> str:
    start, end = parse_time(preview["start"]), parse_time(preview["end"])
    return (f"{preview['title']}（{preview['version']}）\n"
            f"北京时间 {start:%Y-%m-%d %H:%M}–{end:%H:%M}\n"
            f"集合地点：{preview['meeting_point']}\n{preview['route_summary']}")


def export_preview(room_id: str, member_id: str, zone: str, plan: dict, kind: str) -> dict:
    route = plan.get("route") or {}
    # 升级前的批次可能只有第一段的展示名，没有结构化集合地点。
    first = plan["nodes"][0].get("display_name", "") if plan["nodes"] else ""
    location = route.get("meeting_point") or (first.split(" → ")[0] if " → " in first else "")
    if not location:
        raise StorageError(409, "EXPORT_INCOMPLETE", "缺少集合地点，请核对原计划后重新提议。")
    local = ZoneInfo(zone)
    text = " → ".join([location, plan["display_name"], location])
    if plan["source"].get("is_mock"):
        text += "（模拟路线，非实测导航）"
    preview = {
        "candidate_id": plan["candidate_id"], "version": plan["version"], "kind": kind,
        "title": "同行计划 · " + plan["display_name"], "timezone": zone,
        "start": parse_time(plan["window"]["start"]).astimezone(local).isoformat(),
        "end": parse_time(plan["window"]["end"]).astimezone(local).isoformat(),
        "meeting_point": location, "route_summary": text,
    }
    # 仅作内容、成员、用途的一致性校验。每次调用仍独立鉴权和查询当前版本。
    return {**preview, "preview_id": _identifier(room_id, member_id, preview)}


def confirmed_payload(room_id: str, preview: dict, preview_id: str) -> dict:
    if preview_id != preview["preview_id"]:
        raise StorageError(409, "EXPORT_PREVIEW_MISMATCH", "请由当前成员重新预览本次操作。")
    is_calendar = preview["kind"] == "calendar"
    return {**preview, "media_type": "text/calendar; charset=utf-8" if is_calendar else "text/plain; charset=utf-8",
            "content": calendar(room_id, preview) if is_calendar else notification(preview)}
