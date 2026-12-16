"""模拟数据包上的局部变更适配器。只产生建议，不分配预览号或修改房间。"""

from datetime import timedelta

from algorithm.conflict_detector import REQUIRED_MEMBER_IDS, detect_resolved, parse_time
from algorithm.planner_service import PlanningUnavailable, build_fixture
from algorithm.week3_regression import split_cost
from backend.models import RouteRequest
from backend.routes import ZONE, activity_details, offline_segment
from backend.rules_adapter import CandidatePool
from core.change_impact import analyze_rain


class Rejected(Exception):
    def __init__(self, code, reason, rule=None):
        super().__init__(reason)
        self.code, self.rule = code, rule


def _overlap(left, right):
    return max(parse_time(left["start"]), parse_time(right["start"])) < min(
        parse_time(left["end"]), parse_time(right["end"])
    )


def _affected(plan, event, fixture):
    if event["type"] == "rain":
        # 沿用原先的正时长交集语义，多段调整由下游处理。
        return list(analyze_rain(plan, event, fixture).affected_node_ids)
    key = "place_id" if event["type"] == "closure" else "segment_id"
    kind = "activity" if key == "place_id" else "transit"
    return [row["node_id"] for row in plan["route"]["timeline"]
            if row["kind"] == kind and row[key] == event[key] and _overlap(row, event["window"])]


def _leg(pool, record, start, retrieved):
    query = RouteRequest(from_id=record["from_id"], to_id=record["to_id"], mode=record["mode"],
                         departure=start.isoformat(), dataset_version=pool.dataset_version)
    piece = offline_segment(query, pool, retrieved)
    if not piece or piece["segment_id"] != record["id"]:
        raise Rejected("NO_COVERAGE", f"路段 {record['id']} 没有覆盖该时段的正向报价。")
    return piece


def _alternatives(pool, plan, before, after, indoor_only):
    """仅枚举能连接两个相邻端点的有向路段组合。保留其余地点顺序。"""
    poi = pool.package["poi"]
    used = {node.get("place_id") for node in plan["nodes"]}
    edges = [edge for edge in pool.package["travel_times"]["segments"]
             if (edge.get("demonstration") or {}).get("status") == "simulated"]
    for place in poi["pois"]:
        if place["id"] in used or not place.get("demonstration"):
            continue
        if place.get("environment") not in ("indoor", "outdoor"):
            continue
        if indoor_only and place["environment"] != "indoor":
            continue
        for incoming in edges:
            if (incoming["from_id"], incoming["to_id"]) != (before["from_id"], place["id"]):
                continue
            for outgoing in edges:
                if (outgoing["from_id"], outgoing["to_id"]) == (place["id"], after["to_id"]):
                    yield incoming, place, outgoing


def _substitute(pool, plan, index, option, retrieved):
    incoming, place, outgoing = option
    poi = pool.package["poi"]
    names = {item["id"]: item["name"] for item in [poi["origin"], *poi["pois"]]}
    start = parse_time(plan["nodes"][index - 1]["start"])
    first = _leg(pool, incoming, start, retrieved)
    stop = activity_details(place, poi["reviewed_on"], retrieved)
    depart = parse_time(first["end"]) + timedelta(minutes=stop["duration_minutes"])
    last = _leg(pool, outgoing, depart, retrieved)
    stop_node = {"kind": "activity", "place_id": place["id"], "display_name": place["name"],
                 "place_tag": place["category"], "indoor": place["environment"] == "indoor",
                 "source": plan["source"]}

    def transit(row):
        name = names[row["from_id"]] + " → " + names[row["to_id"]]
        return ({"kind": "transit", "transport": row["mode"], "from_id": row["from_id"],
                 "to_id": row["to_id"], "display_name": name, "source": plan["source"]}, row)

    return {index - 1: transit(first), index: (stop_node, stop), index + 1: transit(last)}


def _schedule(plan, revisions, event):
    """按原时间轴推进，已有等候优先吸收延误，提前到达时显式列出等候。"""
    nodes, timeline, mapping, added = [], [], {}, []
    suffix = "-v" + str(int(plan["version"][1:]) + 1)
    cursor = parse_time(plan["window"]["start"])
    now = parse_time(event["source"]["retrieved_at"])

    def append(node, row, node_id):
        nonlocal cursor
        end = cursor + timedelta(minutes=row["duration_minutes"])
        common = {"node_id": node_id, "kind": node["kind"], "display_name": node["display_name"],
                  "start": cursor.isoformat(), "end": end.isoformat()}
        nodes.append({**node, **common})
        timeline.append({**row, **common})
        cursor = end

    for i, old in enumerate(plan["nodes"]):
        old_id = old["node_id"]
        node, row = revisions.get(i, (old, plan["route"]["timeline"][i]))
        previous = parse_time(old["start"])
        if i not in revisions and cursor == previous:
            append(node, row, old_id)
            continue
        if previous < now or cursor < now:
            raise Rejected("ALREADY_STARTED", "受影响的活动或相邻路段已经开始，不能回写已执行部分。")
        if node["kind"] == "wait":
            minutes = int((parse_time(old["end"]) - cursor).total_seconds() // 60)
            if minutes <= 0:
                mapping[old_id] = None
                continue
            row = {**row, "duration_minutes": minutes}
        if i not in revisions and node["kind"] == "activity" and cursor < previous:
            wait_id = old_id + "-wait" + suffix
            duration = int((previous - cursor).total_seconds() // 60)
            wait = {"kind": "wait", "place_id": node["place_id"],
                    "display_name": node["display_name"] + "等候", "source": plan["source"]}
            append(wait, {
                "place_id": node["place_id"], "duration_minutes": duration, "amount_cents": 0,
                "basis": "per_person", "cost_per_member": dict.fromkeys(REQUIRED_MEMBER_IDS, 0),
                "actual_cost_status": "not_applicable", "actual_cost_cents": None,
                "source": row["source"], "event_id": event["event_id"],
            }, wait_id)
            added.append(wait_id)
            append(node, row, old_id)
            continue
        mapping[old_id] = old_id + suffix
        append(node, row, mapping[old_id])
    return nodes, timeline, mapping, added


def _check_place(row, place, events):
    demo = place["demonstration"]
    opening = demo.get("opening")
    if not opening or not demo.get("opening_status") or demo["opening_status"] == "unknown":
        raise Rejected("OPENING_UNKNOWN", f"{place['name']} 缺少可用的营业窗。")
    begin, end = (parse_time(row[k]).astimezone(ZONE).strftime("%H:%M") for k in ("start", "end"))
    cutoff = opening.get("admission_cutoff")
    if begin < opening["opens"] or end > opening["closes"] or (cutoff and begin > cutoff):
        raise Rejected("OUTSIDE_OPENING", f"{place['name']} 的营业或最迟入场时间不允许本次调整。")
    for event in events:
        if not _overlap(row, event["window"]):
            continue
        if event["type"] == "closure" and place["id"] == event["place_id"]:
            raise Rejected("PLACE_CLOSED", f"{place['name']} 在建议时段闭馆。")
        if event["type"] == "rain" and place["environment"] == "outdoor":
            raise Rejected("RAIN_CONFLICT", f"{place['name']} 的户外活动或等候仍与降雨重叠。")


def _review(pool, plan, fixture, nodes, timeline, events):
    """在 B 的四人检测器之外核分段方向、覆盖、等候、营业窗和起终点。"""
    route = plan["route"]
    costs = dict.fromkeys(REQUIRED_MEMBER_IDS, 0)
    for row in timeline:
        amount = row["amount_cents"]
        if type(amount) is not int or amount < 0 or row["basis"] not in ("per_person", "group_total"):
            raise Rejected("COST_UNKNOWN", "缺少分段费用或分摊依据，无法核对总额。")
        split = split_cost(amount, row["basis"], REQUIRED_MEMBER_IDS)
        if split != row["cost_per_member"]:
            raise Rejected("COST_MISMATCH", "逐人分摊与分段金额不符。")
        for member, value in split.items():
            costs[member] += value
    window = {"start": nodes[0]["start"], "end": nodes[-1]["end"]}
    trip = {"candidate_id": plan["candidate_id"], "nodes": nodes, "window": window, "cost_per_member": costs}
    rule = detect_resolved(fixture, trip)
    if parse_time(window["end"]) > parse_time(route["validity"]["end"]):
        raise Rejected("RETURN_AFTER_WINDOW", f"顺延后 {window['end'][11:16]} 返校，超出 "
                       f"{route['validity']['end'][11:16]} 的返校限制。请人工调整。", rule)
    if rule["status"] != "feasible":
        reasons = rule["reasons"] or rule["missing_fields"]
        code = reasons[0]["rule_id"] if reasons else "RULE_FAILED"
        raise Rejected(code, f"调整未通过整程硬约束复检（{code}），请核对限制。", rule)

    places = {item["id"]: item for item in pool.package["poi"]["pois"]}
    segments = {item["id"]: item for item in pool.package["travel_times"]["segments"]}
    origin = pool.package["poi"]["origin"]["id"]
    order, tags = [origin], set()
    for row, node in zip(timeline, nodes, strict=True):
        if row["duration_minutes"] <= 0:
            raise Rejected("INVALID_DURATION", "存在时长非法的节点。")
        if row["kind"] == "transit":
            segment = segments[row["segment_id"]]
            demo = segment["demonstration"]
            if (row["from_id"] != order[-1] or row["mode"] != node["transport"]
                    or any(row[k] != segment[k] for k in ("from_id", "to_id", "mode"))
                    or any(row[k] != node[k] for k in ("from_id", "to_id"))):
                raise Rejected("DIRECTION_MISMATCH", "有向路段与实际出发地、目的地或交通方式不一致。")
            if (not demo or demo["status"] != "simulated"
                    or demo["minutes"] + row.get("delay_minutes", 0) != row["duration_minutes"]
                    or row["amount_cents"] != demo["fare_cents"] or row["basis"] != demo["fare_basis"]
                    or parse_time(row["start"]) < parse_time(demo["valid_from"])
                    or parse_time(row["end"]) > parse_time(demo["valid_until"])):
                raise Rejected("NO_COVERAGE", f"路段 {row['segment_id']} 缺少有效时段或价格依据。")
            order.append(row["to_id"])
            continue
        if row["place_id"] != order[-1] or node["place_id"] != order[-1]:
            raise Rejected("PLACE_MISMATCH", "活动或等候位置与前一路段终点不一致。")
        place = places[order[-1]]
        _check_place(row, place, events)
        if row["kind"] == "activity":
            if (row["duration_minutes"] != place["demonstration"]["duration_minutes"]
                    or place.get("environment") not in ("indoor", "outdoor")
                    or node["indoor"] != (place["environment"] == "indoor")
                    or node["place_tag"] != place["category"]):
                raise Rejected("INVALID_ACTIVITY", "活动时长、地点标签或室内外信息无法复核。")
            tags.update((place["category"], place["environment"], place["id"]))
        elif row["kind"] != "wait" or row["amount_cents"] != 0:
            raise Rejected("INVALID_WAIT", "没有该等候方式的费用依据。")
    if order[-1] != origin:
        raise Rejected("RETURN_MISSING", "调整后未返回原集合地。")
    for member in fixture["members"]:
        if tags.intersection(member["taboo_tags"]):
            raise Rejected("TABOO_CONFLICT", "调整后的地点与成员禁忌冲突。")
        if not set(member.get("must_visit_tags", [])).issubset(tags):
            raise Rejected("MUST_VISIT", "调整后无法保留全部必去地点。")
    team_cost = sum(costs.values())
    updated = {**route, "node_order": order, "timeline": timeline, "cost_per_member": costs,
               "team_cost": team_cost, "duration_minutes": sum(r["duration_minutes"] for r in timeline)}
    return updated, window, rule


def _proposal(pool, plan, fixture, events, index, revisions):
    nodes, timeline, mapping, added = _schedule(plan, revisions, events[-1])
    updated, window, rule = _review(pool, plan, fixture, nodes, timeline, events)
    costs = updated["cost_per_member"]
    direct = plan["nodes"][index]["node_id"]
    replacement = {
        "display_name": " → ".join(n["display_name"] for n in nodes if n["kind"] == "activity"),
        "nodes": nodes, "route": updated, "window": window, "cost_per_member": costs,
        "team_cost": updated["team_cost"], "replaces": direct,
        "node": next(n for n in nodes if n["node_id"] == mapping[direct]),
        "node_mapping": mapping, "added_node_ids": added,
        "delta_minutes": updated["duration_minutes"] - plan["route"]["duration_minutes"],
        "delta_per_member": {mid: costs[mid] - plan["cost_per_member"][mid] for mid in costs},
        "delta_team_cost": updated["team_cost"] - plan["team_cost"],
    }
    return replacement, rule


def preview_change(state: dict, pool: CandidatePool | None, event: dict, members: list[dict]) -> dict:
    """从执行快照计算完整预览。失效、无解和缺项都没有可批准的替换。"""
    plan = state["active_plan"]
    ids = [n["node_id"] for n in plan["nodes"]]
    result = {
        "preview_id": None, "candidate_id": plan["candidate_id"], "base_version": plan["version"],
        "can_apply": False, "event": event, "rain_event": event if event["type"] == "rain" else None,
        "affected_node_ids": [], "dependent_node_ids": [], "changed_node_ids": [],
        "unchanged_node_ids": ids, "replacement": None, "rule_result": None,
    }
    if not pool or not plan.get("route") or pool.dataset_version != plan["dataset_version"]:
        return {**result, "reason_code": "DATA_UNAVAILABLE",
                "reason": "缺少原发布批次的路线、成员或同版数据，不能复检。"}
    fixture = build_fixture(members, state["trip_date"], state["timezone"], pool.dataset_version)
    previous = [h["event"] for h in state["change_history"] if h["status"] == "applied"]
    retrieved = event["source"]["retrieved_at"]
    try:
        if any(e["event_id"] == event["event_id"] for e in previous):
            raise Rejected("ALREADY_APPLIED", "该事件已处理，请刷新当前行程。")
        if previous and parse_time(retrieved) < parse_time(previous[-1]["source"]["retrieved_at"]):
            raise Rejected("CLOCK_REVERSED", "模拟时间早于已批准的变更，不能回写历史。")
        timeline = plan["route"]["timeline"]
        if [row["node_id"] for row in timeline] != ids or len(members) != len(REQUIRED_MEMBER_IDS):
            raise Rejected("DATA_UNAVAILABLE", "执行版缺少完整的分段或四人限制。")
        affected = _affected(plan, event, fixture)
        result["affected_node_ids"] = affected
        if not affected:
            raise Rejected("NO_IMPACT", "事件与目标节点没有正时长重叠，原行程不变。")
        if len(affected) != 1:
            raise Rejected("MULTIPLE_IMPACTS", "同时影响多个节点，当前不能自动修复，请人工调整。")
        i = ids.index(affected[0])
        events = [*previous, event]
        if event["type"] == "delay":
            result["dependent_node_ids"] = ids[i + 1:]
            extra = event["delay_minutes"]
            row = timeline[i]
            revised = {**row, "duration_minutes": row["duration_minutes"] + extra,
                       "delay_minutes": row.get("delay_minutes", 0) + extra,
                       "event_id": event["event_id"]}
            replacement, rule = _proposal(pool, plan, fixture, events, i, {i: (plan["nodes"][i], revised)})
            reason = (f"{event['segment_id']} 模拟延误 {extra} 分钟。保留之前的节点，复算后续活动和返程，"
                      f"预计 {replacement['window']['end'][11:16]} 返校。")
        else:
            if (i == 0 or i + 1 >= len(ids) or timeline[i - 1]["kind"] != "transit"
                    or timeline[i + 1]["kind"] != "transit"):
                raise Rejected("MISSING_CONNECTION", "活动前后缺少可直接替换的交通段，请人工调整。")
            result["dependent_node_ids"] = [ids[i - 1], ids[i + 1]]
            proposals, rejected = [], []
            options = _alternatives(pool, plan, timeline[i - 1], timeline[i + 1], event["type"] == "rain")
            for option in options:
                try:
                    revisions = _substitute(pool, plan, i, option, retrieved)
                    proposals.append(_proposal(pool, plan, fixture, events, i, revisions))
                except Rejected as exc:
                    rejected.append(exc)
            if not proposals:
                if rejected:
                    raise rejected[0]
                raise Rejected("NO_ALTERNATIVE", "缺少满足要求的替代地点或前后正向路段，不使用反向估算。")
            # 只在已通过复检的方案中比较，依次保留更多原节点、缩短耗时、降低费用。
            replacement, rule = min(proposals, key=lambda p: (
                len(p[0]["node_mapping"]), p[0]["route"]["duration_minutes"],
                p[0]["team_cost"], p[0]["node"]["place_id"],
            ))
            changed = replacement["node_mapping"]
            result["dependent_node_ids"] = [key for key in changed if key not in affected]
            cause = "户外活动与雨窗重叠" if event["type"] == "rain" else "活动时段闭馆"
            reason = (f"{timeline[i]['display_name']}{cause}，改去{replacement['node']['display_name']}，"
                      "同时重算相邻交通。")
            for row in replacement["route"]["timeline"]:
                if row["node_id"] in replacement["added_node_ids"]:
                    reason += f"在{row['display_name']} {row['duration_minutes']} 分钟，保留后续安排。"
            reason += f"预计 {replacement['window']['end'][11:16]} 返校。"
        mapping = replacement["node_mapping"]
        return {**result, "changed_node_ids": list(mapping), "unchanged_node_ids": [k for k in ids if k not in mapping],
                "can_apply": True, "reason": reason, "reason_code": "FEASIBLE",
                "rule_result": rule, "replacement": replacement}
    except Rejected as exc:
        return {**result, "reason_code": exc.code, "reason": str(exc), "rule_result": exc.rule}
    except (KeyError, IndexError, TypeError, ValueError, OverflowError, PlanningUnavailable):
        return {**result, "reason_code": "DATA_UNAVAILABLE",
                "reason": "路线、时刻或价格依据不完整，无法安全复算，请人工核对。"}
