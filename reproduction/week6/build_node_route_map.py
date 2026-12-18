"""节点到 poi_id 与路段 ID 的映射：对齐候选节点、路线段序与数据包。"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

POI_FILE = "data/poi.json"
TIMES_FILE = "data/travel_times.json"
ROUTES_FILE = "data/demo_routes.json"
SNAPSHOT_FILE = "reproduction/week6/week4-candidate-snapshots.json"
ROUTE_FIXTURE = "fixtures/week5-route-demo.json"
OUTPUT_FILE = "reproduction/week6/node-route-map.json"
MAP_VERSION = "node-route-map-1.0"
DATE = "2026-12-05"
ARROW = " → "


def load_json(rel: str) -> Any:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def minutes_between(start: str, end: str) -> int:
    left = datetime.fromisoformat(start)
    right = datetime.fromisoformat(end)
    return int((right - left).total_seconds() // 60)


def poi_index() -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    data = load_json(POI_FILE)
    places = [data["origin"], *data["pois"]]
    names = {p["name"]: p["id"] for p in places}
    by_id = {
        p["id"]: {"name": p["name"], "category": p.get("category"),
            "environment": p.get("environment")}
        for p in places
    }
    return names, by_id


def segment_index() -> dict[str, dict[str, Any]]:
    data = load_json(TIMES_FILE)
    return {
        s["id"]: {
            "from_id": s["from_id"],
            "to_id": s["to_id"],
            "mode": s["mode"],
            "minutes": s["demonstration"]["minutes"],
            "fare_cents": s["demonstration"]["fare_cents"],
            "valid_from": s["demonstration"]["valid_from"],
            "valid_until": s["demonstration"]["valid_until"],
        }
        for s in data["segments"]
    }


def split_label(label: str) -> tuple[str, str]:
    parts = label.split(ARROW)
    if len(parts) != 2:
        raise ValueError("显示名不是两段式: " + label)
    return parts[0], parts[1]


def match_segment(from_id: str | None, to_id: str | None,
    mode: str, minutes: int,
    segments: dict[str, dict[str, Any]]) -> str | None:
    hits = [key for key, seg in segments.items()
        if seg["from_id"] == from_id and seg["to_id"] == to_id
        and seg["mode"] == mode and seg["minutes"] == minutes]
    return hits[0] if len(hits) == 1 else None


def build_candidate_maps(names: dict[str, str],
    segments: dict[str, dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[str]]:
    snapshot = load_json(SNAPSHOT_FILE)
    rows = []
    failures = []
    for candidate in snapshot["candidates"]:
        previous = None
        for node in candidate["nodes"]:
            row = {
                "candidate_id": candidate["candidate_id"],
                "node_id": node["node_id"],
                "kind": node["kind"],
                "depends_on": previous,
                "start": node["start"],
                "end": node["end"],
                "minutes": minutes_between(node["start"], node["end"]),
            }
            if node["kind"] == "transit":
                from_name, to_name = split_label(node["display_name"])
                row["from_id"] = node.get("from_id")
                row["to_id"] = node.get("to_id")
                if (not row["from_id"] or not row["to_id"]
                        or (row["from_id"], row["to_id"]) != (names.get(from_name), names.get(to_name))):
                    failures.append(node["node_id"] + " 起终点 ID 缺失或与显示名不符")
                row["transport"] = node["transport"]
                row["segment_id"] = match_segment(
                    row["from_id"], row["to_id"], node["transport"],
                    row["minutes"], segments)
                if row["segment_id"] is None:
                    failures.append(node["node_id"] + " 路段未唯一命中")
            else:
                row["poi_id"] = node.get("place_id")
                row["place_tag"] = node.get("place_tag")
                row["indoor"] = node.get("indoor")
                if not row["poi_id"] or row["poi_id"] != names.get(node["display_name"]):
                    failures.append(node["node_id"] + " 地点 ID 缺失或与显示名不符")
            rows.append(row)
            previous = node["node_id"]
    return rows, failures


def build_route_rows() -> list[dict[str, Any]]:
    data = load_json(ROUTES_FILE)
    return [
        {"route_id": r["id"], "name": r["name"],
            "segment_ids": list(r["segment_ids"]),
            "alternative_for": r.get("alternative_for")}
        for r in data["routes"]
    ]


def build_timeline_rows(segments: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    fixture = load_json(ROUTE_FIXTURE)
    rows = []
    for entry in fixture["timeline"]:
        row = {"entry_id": entry["id"], "kind": entry["kind"],
            "start": entry["start"], "end": entry["end"],
            "minutes": entry["minutes"]}
        if entry["kind"] == "transport":
            row["segment_id"] = entry["id"]
            row["from_id"] = entry["from_id"]
            row["to_id"] = entry["to_id"]
            row["transport"] = entry["mode"]
        else:
            row["poi_id"] = entry["id"]
            row["opening_status"] = entry.get("opening_status")
        rows.append(row)
    return rows


def check_map(rows: list[dict[str, Any]],
    segments: dict[str, dict[str, Any]],
    pois: dict[str, dict[str, Any]]) -> list[str]:
    failures = []
    for row in rows:
        key = row.get("segment_id")
        if key is not None:
            if key not in segments:
                failures.append(row["node_id"] + " 路段不在数据包中")
                continue
            seg = segments[key]
            if seg["minutes"] != row["minutes"]:
                failures.append(row["node_id"] + " 分段分钟不符")
            if seg["valid_from"][:10] != DATE or seg["valid_until"][:10] != DATE:
                failures.append(row["node_id"] + " 有效窗日期不符")
            if seg["from_id"] != row["from_id"] or seg["to_id"] != row["to_id"]:
                failures.append(row["node_id"] + " 起终点不符")
        pid = row.get("poi_id")
        if pid is not None and pid not in pois:
            failures.append(row["node_id"] + " 地点不在数据包中")
    return failures


def main() -> int:
    names, pois = poi_index()
    segments = segment_index()
    rows, map_failures = build_candidate_maps(names, segments)
    failures = map_failures + check_map(rows, segments, pois)
    route_rows = build_route_rows()
    timeline_rows = build_timeline_rows(segments)
    print("候选节点:", len(rows))
    for row in rows:
        key = row.get("segment_id") or row.get("poi_id")
        print(" ", row["node_id"], row["kind"], key,
            "依赖=" + str(row["depends_on"]))
    print("模拟路线:", len(route_rows))
    for row in route_rows:
        print(" ", row["route_id"], "/".join(row["segment_ids"]))
    print("第五周时间线:", len(timeline_rows))
    print("失败项:", len(failures))
    for item in failures:
        print("  ", item)
    if failures:
        return 1
    payload = {
        "version": MAP_VERSION,
        "data_version": load_json(POI_FILE)["data_version"],
        "room_date": DATE,
        "timezone": "Asia/Shanghai",
        "candidate_nodes": rows,
        "routes": route_rows,
        "timeline": timeline_rows,
        "note": "节点依赖按原路线顺序；路段有效窗取自演示数据，不是实测导航。",
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    (ROOT / OUTPUT_FILE).write_text(text + "\n", encoding="utf-8", newline="\n")
    print("映射表:", OUTPUT_FILE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
