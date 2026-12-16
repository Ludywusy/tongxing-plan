"""在独立 Uvicorn 进程和临时 SQLite 上演练变更。仅使用合成房间，不连接真实模型。"""

import argparse
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.verify_week5_http import BASE, ROOT, check, request, service

DATA = json.loads((ROOT / "fixtures/week6-change-cases.json").read_text(encoding="utf-8"))
CASES = DATA["cases"]


class Room:
    def __init__(self, client, case_name):
        case = CASES[case_name]
        self.client = client
        forms = json.loads((ROOT / "fixtures" / DATA["forms"]).read_text(encoding="utf-8"))
        people = forms["members"]
        for member, tag in zip(people, DATA["interests"][case["input"]], strict=True):
            member["interest_tags"] = [tag]
        first = request(client, "POST", BASE, {
            "room_name": "第六周模拟行程", "display_name": people[0]["display_name"],
            "trip_date": forms["trip_date"], "timezone": forms["timezone"],
        }, key=f"create-{case_name}", expected=201)
        self.path = BASE + "/" + first["room_id"]
        self.users = [first]
        for i, member in enumerate(people[1:], 1):
            self.users.append(request(client, "POST", BASE + "/join", {
                "invite_code": first["invite_code"], "display_name": member["display_name"],
            }, key=f"join-{case_name}-{i}", expected=201))
        preferences = [{k: v for k, v in m.items() if k not in ("member_id", "display_name")} for m in people]
        for i, form in enumerate(preferences):
            value = dict(form, budget_cap=300) if case_name == "feasible" and not i else form
            self.call("/preferences/me", value, i, method="PUT")
        batch = self.publish()
        target = case["candidate_id"]
        if case_name == "feasible":
            old = next(c for c in batch["candidates"] if c["candidate_id"] == target)
            check(any(r["rule_id"] == "R-BUD-01" and r["actual"] - r["threshold"] == 1700
                      for r in old["rule_result"]["reasons"]), "未显示首轮预算冲突")
            old_batch = batch["candidate_batch"]["candidate_batch_id"]
            self.call("/reopen", {"candidate_batch_id": old_batch})
            self.call("/preferences/me", preferences[0], method="PUT")
            batch = self.publish()
            check(batch["candidate_batch"]["candidate_batch_id"] != old_batch, "没有新批次")
            check(batch["candidate_batch"]["feasible_count"] == 3, "重发未得到三案")
        vote = {"candidate_id": target, "candidate_batch_id": batch["candidate_batch"]["candidate_batch_id"]}
        for i in range(4):
            self.call("/votes/me", vote, i, method="PUT")
        self.ref = self.call("/selection", dict(vote, expected_plan_version=None))["selected_plan"]
        for i in range(4):
            self.call("/confirmations", self.ref, i)
        locked = self.call()
        check(locked["locked_plan"] == self.ref and self.ref["version"] == "v1", "未锁定预期候选")
        self.confirmed = locked["confirmation_progress"]
        check(len(set(self.confirmed["confirmed_member_ids"])) == 4, "原版本缺少四个独立确认")
        self.active = self.call("/start", self.ref)["active_plan"]

    def call(self, suffix="", payload=None, i=0, expected=200, method="POST"):
        return request(self.client, method if suffix else "GET", self.path + suffix, payload, self.users[i],
                       expected=expected)

    def publish(self):
        state = self.call()
        return self.call("/candidates/publish", {k: state[k] for k in ("collection_round", "preference_revision")})

    def read_four(self):
        snapshots = [self.call(i=i) for i in range(4)]
        ids = {s["viewer_member_id"] for s in snapshots}
        check(len(ids) == 4, "四个身份未独立鉴权")
        for key in ("phase", "active_plan", "pending_change", "change_history", "confirmation_progress"):
            check(all(s[key] == snapshots[0][key] for s in snapshots), f"房间字段不一致 {key}")
        return snapshots[0]


def decision(response):
    return {k: response["preview"][k] for k in ("preview_id", "base_version")}


def examples(feasible, infeasible, inactive, before, applied):
    # 只留模拟请求对应的公开字段。固定占位编号与离线采集时刻，便于按内容比较。
    yes = deepcopy(feasible)
    yes["room_id"] = "r-demo"
    yes["preview"]["preview_id"] = "p1"
    for item in yes["preview"]["replacement"]["route"]["timeline"]:
        if item["node_id"] in yes["preview"]["unchanged_node_ids"] or item["kind"] == "wait":
            item["source"]["retrieved_at"] = "2026-12-05T13:15:00+08:00"
    stale = deepcopy(inactive)
    stale["error"]["details"]["preview_id"] = "p1"
    active = deepcopy(before["active_plan"])
    active.update(candidate_batch_id="b-demo", started_at="2026-12-05T13:16:00+08:00")
    for item in active["route"]["timeline"]:
        item["source"]["retrieved_at"] = "2026-12-05T13:15:00+08:00"
    history = deepcopy(applied["change_history"])
    for i, row in enumerate(history, 1):
        row.update(preview_id=f"p{i}", decided_at=f"2026-12-05T13:2{i}:00+08:00")
    return {
        "note": "三类合成 HTTP 响应及房间字段节选。动态编号与操作、采集时间替换为示例值。请求见 week6-change-cases.json。",
        "before": {"active_plan": active, "confirmation_progress": before["confirmation_progress"]},
        "feasible": {"status": 200, "body": yes},
        "infeasible": {"status": 200, "body": dict(infeasible, room_id="r-delay")},
        "inactive": {"status": 409, "body": stale},
        "after": {"locked_plan": applied["locked_plan"], "change_history": history,
                  "confirmation_progress": applied["confirmation_progress"], "pending_change": None},
    }


def secondary_scenarios(client):
    closure = Room(client, "closure")
    proposal = closure.call("/changes/preview", CASES["closure"]["request"])
    check(proposal["preview"]["can_apply"], "闭馆未找到替代")
    closure.call("/changes/apply", decision(proposal))
    new = closure.read_four()["active_plan"]
    check("poi-library-east" not in new["route"]["node_order"], "仍访问闭馆地点")
    delay = Room(client, "delay")
    returned = {}
    for minutes, end in ((10, "16:31"), (39, "17:00")):
        body = deepcopy(CASES["delay"]["request"])
        body["event"].update(delay_minutes=minutes, event_id="E04" if minutes == 10 else "E05-39")
        preview = delay.call("/changes/preview", body)
        replacement = preview["preview"]["replacement"]
        check(replacement["window"]["end"][11:16] == end, "延误时间不符")
        check(replacement["nodes"][:2] == delay.active["nodes"][:2], "改写了市博活动")
        returned[str(minutes)] = end
        delay.call("/changes/cancel", decision(preview))
    no = delay.call("/changes/preview", CASES["infeasible"]["request"])
    check(no["preview"]["reason_code"] == "RETURN_AFTER_WINDOW" and "17:01" in no["preview"]["reason"]
          and not no["preview"]["can_apply"] and no["preview"]["preview_id"] is None, "超窗误放行")
    check(delay.read_four()["active_plan"] == delay.active, "延误失败改变了当前版")
    return no, {"closure_replacement": new["nodes"][1]["place_id"], "delay_return_time": returned,
                "delay_40": no["preview"]["reason_code"]}


def verify_exports(room, old, ref):
    stale = room.call("/exports/confirm", old, 2, 409)
    check(stale["error"]["code"] == "STALE_PLAN_VERSION", "旧版日历仍可导出")
    for kind in ("calendar", "notification"):
        data = dict(ref, kind=kind)
        draft = room.call("/exports/preview", data, 2)
        check("content" not in draft and "图书馆" in draft["title"], "未按生效版预览")
        confirm = dict(data, preview_id=draft["preview_id"], confirmed=True)
        room.call("/exports/confirm", dict(confirm, confirmed=False), 2, 422)
        content = room.call("/exports/confirm", confirm, 2)["content"]
        check("图书馆" in content and "水车博览园" not in content and "v2" in content, "导出内容错误")
        check(("DTEND:20261205T081200Z" if kind == "calendar" else "13:30–16:12") in content, "导出时区错误")


def run(transport_factory=None):
    with TemporaryDirectory(prefix="week6-http-") as temp:
        db = Path(temp) / "rooms.sqlite3"
        with service(db, "offline", transport_factory) as client:
            room = Room(client, "feasible")
            base = room.read_four()
            check(base["active_plan"]["team_cost"] == 8000, "原版金额不符")
            boundary = room.call("/changes/preview", CASES["boundary"]["request"])
            check(boundary["preview"]["reason_code"] == "NO_IMPACT", "雨窗端点误判")
            yes = room.call("/changes/preview", CASES["feasible"]["request"])
            first = decision(yes)
            draft = yes["preview"]
            check(draft["can_apply"] and draft["rule_result"]["status"] == "feasible", "没有可行预览")
            pending = room.read_four()
            check(pending["pending_change"] == draft and pending["active_plan"] == room.active,
                  "预览覆盖执行版或内容未同步")
            calendar = dict(room.ref, kind="calendar")
            old_preview = room.call("/exports/preview", calendar, 2)
            check("水车博览园" in old_preview["title"], "预览期间误用新路线")
            export = dict(calendar, preview_id=old_preview["preview_id"], confirmed=True)

        with service(db, "offline", transport_factory) as room.client:
            check(room.read_four() == pending, "重启后待批准状态不符")
            check(room.call("/changes/cancel", first)["retained_plan"] == room.ref, "取消改变原版")
            inactive = room.call("/changes/apply", first, expected=409)
            check(inactive["error"]["code"] == "PREVIEW_INACTIVE", "重放已取消的建议未被拒绝")
            cancelled = room.read_four()
            check(cancelled["active_plan"] == room.active and cancelled["pending_change"] is None,
                  "取消未恢复原版")

        with service(db, "offline", transport_factory) as room.client:
            check(room.read_four() == cancelled, "重启后取消状态不符")
            second = decision(room.call("/changes/preview", CASES["feasible"]["request"]))
            check(first != second, "预览编号重用")
            denied = room.call("/changes/apply", second, 3, 403)
            check(denied["error"]["code"] == "FORBIDDEN", "普通成员可批准")
            new_ref = room.call("/changes/apply", second)["applied_plan"]
            stale = room.call("/changes/apply", second, expected=409)
            check(stale["error"]["code"] == "STALE_PLAN_VERSION", "重复批准未按旧版处理")
            applied = room.read_four()
            active = applied["active_plan"]
            check(new_ref == dict(room.ref, version="v2") and active["version"] == "v2", "版本变化不符")
            replacement = draft["replacement"]
            for key in ("window", "nodes", "route", "cost_per_member", "team_cost"):
                check(active[key] == replacement[key], f"批准结果不等于原预览 {key}")
            check(active["team_cost"] == 4000 and active["window"]["end"][11:16] == "16:12", "复算不符")
            check(active["nodes"][-2:] == room.active["nodes"][-2:], "中山桥或返程被改写")
            check([r["duration_minutes"] for r in active["route"]["timeline"] if r["kind"] == "wait"] == [7],
                  "未单列 7 分钟等候")
            check(applied["confirmation_progress"]["mode"] == "organizer_change"
                  and applied["change_history"][-1]["previous_confirmation"] == room.confirmed,
                  "原四人确认或新版授权缺失")

        with service(db, "offline", transport_factory) as room.client:
            check(room.read_four() == applied, "批准后重启丢失新版")
            verify_exports(room, export, new_ref)
            check(room.call() == applied, "导出改变房间")
            no, other = secondary_scenarios(room.client)

    return {
        "scope": "合成四身份，4 个独立 Uvicorn 进程，临时 SQLite，模拟路线。未安装 APK 或写入日历、剪贴板。",
        "physical_devices": 0, "dataset_version": active["dataset_version"],
        "input": "fixtures/week6-change-cases.json",
        "restored_members": {"pending": 4, "cancelled": 4, "applied": 4},
        "candidate_id": active["candidate_id"], "version": active["version"],
        "old_confirmed": 4, "new_authorization": applied["confirmation_progress"]["mode"],
        "rain": {"wait_minutes": 7, "team_cost_cents": active["team_cost"], "returned_at": active["window"]["end"]},
        "denials": [r["error"]["code"] for r in (inactive, denied, stale)],
        "exports": ["stale_calendar_rejected", "v2_calendar_utc", "v2_notification_local"],
        **other,
    }, examples(yes, no, inactive, base, applied)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help="更新合成响应样例和 HTTP 验收摘要")
    args = parser.parse_args()
    summary, samples = run()
    for path, contents in (("fixtures/week6-change-previews.json", samples),
                           ("reports/week6-backend-http.json", summary)):
        target = ROOT / path
        if args.save:
            target.write_text(json.dumps(contents, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            check(json.loads(target.read_text(encoding="utf-8")) == contents, f"{path} 与当前输出不同")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
