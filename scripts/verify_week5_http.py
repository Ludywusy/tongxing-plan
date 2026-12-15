"""在两个独立的 Uvicorn 进程间复验第五周同版锁定、执行、导出及恢复。"""

import hashlib
import json
import multiprocessing
import socket
import threading
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
BASE = "/api/v0.1/rooms"
INPUT = json.loads((ROOT / "fixtures/week5-room-input.json").read_text(encoding="utf-8"))
DEMO = json.loads((ROOT / "fixtures/week5-route-demo.json").read_text(encoding="utf-8"))
TARGET = "w2-66b4c876"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def _serve(db, mode, channel, stop):
    from backend.main import create_app
    from backend.routes import RouteProvider

    routes = RouteProvider()
    routes.mode = mode
    app = create_app(db, routes=routes)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
        def supervise():
            while not server.started:
                if stop.wait(0.02):
                    server.should_exit = True
                    return
            channel.send(sock.getsockname()[1])
            stop.wait()
            server.should_exit = True
        threading.Thread(target=supervise, daemon=True).start()
        server.run(sockets=[sock])


@contextmanager
def service(db, mode, transport_factory=None):
    ctx = multiprocessing.get_context("spawn")
    stop = ctx.Event()
    reader, writer = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_serve, args=(db, mode, writer, stop))
    process.start()
    writer.close()
    try:
        check(reader.poll(45), "服务未能启动")
        port = reader.recv()
        transport = transport_factory(port) if transport_factory else None
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, transport=transport,
                          timeout=15, headers={"Connection": "close"}) as client:
            yield client
    finally:
        reader.close()
        stop.set()
        process.join(12)
        if process.is_alive():
            process.terminate()
            process.join()
        check(process.exitcode == 0, "服务进程异常退出")


def request(client, method, path, payload=None, user=None, key=None, expected=200):
    headers = {}
    if user:
        headers["Authorization"] = "Bearer " + user["member_token"]
    if key:
        headers["Idempotency-Key"] = key
    reply = client.request(method, path, json=payload, headers=headers)
    body = reply.json()
    if reply.status_code != expected:
        error = body.get("error", {}).get("code")
        raise RuntimeError(f"{method} 请求预期 {expected}，实得 {reply.status_code}，错误码 {error}")
    return body


def run(transport_factory=None):
    with TemporaryDirectory(prefix="week5-http-") as temp:
        db = Path(temp) / "room.sqlite3"
        people = INPUT["members"]
        with service(db, "timeout", transport_factory) as client:
            creator = request(client, "POST", BASE, {
                "room_name": "第五周合成排练", "display_name": people[0]["display_name"],
                "trip_date": INPUT["trip_date"], "timezone": INPUT["timezone"],
            }, key="w5-create", expected=201)
            path = BASE + "/" + creator["room_id"]
            users = [creator]
            for i, person in enumerate(people[1:], 1):
                users.append(request(client, "POST", BASE + "/join", {
                    "display_name": person["display_name"], "invite_code": creator["invite_code"],
                }, key=f"w5-join-{i}", expected=201))

            def call(method, suffix="", body=None, i=0, status=200):
                return request(client, method, path + suffix, body, users[i], expected=status)

            check(len({call("GET", i=i)["viewer_member_id"] for i in range(4)}) == 4, "成员身份错误")
            first = DEMO["timeline"][0]
            query = {k: first[k] for k in ("from_id", "to_id", "mode")}
            query.update(departure=DEMO["valid_from"], dataset_version=DEMO["data_version"])
            fallback = call("POST", "/routes/lookup", query, 1)
            missing = call("POST", "/routes/lookup", dict(query, mode="bus"), 2)
            check(fallback["reason"] == "timeout" and fallback["segment"]["segment_id"] == "t04a", "回退不符")
            check(missing["reason"] == "no_coverage" and missing["segment"] is None, "无覆盖未拦截")
            for i, person in enumerate(people):
                form = {k: v for k, v in person.items() if k not in ("member_id", "display_name")}
                call("PUT", "/preferences/me", form, i)
            batch = call("POST", "/candidates/publish", {"collection_round": 1, "preference_revision": 4})
            batch_id = batch["candidate_batch"]["candidate_batch_id"]
            vote = {"candidate_batch_id": batch_id, "candidate_id": TARGET}
            for i in range(4):
                call("PUT", "/votes/me", vote, i)
            other = next(row for row in batch["candidates"]
                         if row["candidate_id"] != TARGET and row["rule_result"]["status"] == "feasible")
            initial = call("POST", "/selection", dict(
                vote, candidate_id=other["candidate_id"], expected_plan_version=None
            ))["selected_plan"]
            for i in range(4):
                call("POST", "/confirmations", initial, i)
            old = call("POST", "/exports/preview", dict(initial, kind="calendar"), 3)
            plan = call("POST", "/selection", dict(vote, expected_plan_version="v1"))["selected_plan"]
            check(plan == {"candidate_id": TARGET, "version": "v2"}, "改选缺少独立版本")
            stale = call("POST", "/exports/confirm", dict(
                initial, kind="calendar", preview_id=old["preview_id"], confirmed=True
            ), 3, 409)
            check(stale["error"]["code"] == "STALE_PLAN_VERSION", "旧预览仍有效")
            pending = call("POST", "/start", plan, status=409)
            check(pending["error"]["code"] == "CONFIRMATIONS_PENDING", "复用了旧确认")
            for i in range(4):
                call("POST", "/confirmations", plan, i)
            locked = call("GET")
            check(locked["locked_plan"] == plan, "未锁定 v2")
            rejected = call("POST", "/start", plan, 2, 403)
            check(rejected["error"]["code"] == "FORBIDDEN", "普通成员可启动")
            draft = call("POST", "/exports/preview", dict(plan, kind="calendar"), 1)
            check("content" not in draft and call("GET") == locked, "预览提前写入")
            state = call("POST", "/start", plan)
            active = state["active_plan"]
            check(state["phase"] == "executing" and active["version"] == plan["version"], "执行版错误")
            check(call("POST", "/start", plan) == state, "重试改变状态")
            check(active["route"]["duration_minutes"] == DEMO["expected"]["total_minutes"]
                  and active["cost_per_member"] == DEMO["expected"]["personal_cost_cents"]
                  and active["window"]["end"] == DEMO["expected"]["returned_at"], "路线数值不符")

        with service(db, "offline", transport_factory) as client:
            for i in range(4):
                current = call("GET", i=i)
                check(current["active_plan"] == active and current["locked_plan"] == plan, "重启未恢复")
                check(len(current["confirmation_progress"]["confirmed_member_ids"]) == 4, "确认丢失")
            check(call("POST", "/start", plan) == state, "重启后重复启动")
            calendar = call("POST", "/exports/confirm", dict(
                plan, kind="calendar", preview_id=draft["preview_id"], confirmed=True
            ), 1)
            notice_preview = call("POST", "/exports/preview", dict(plan, kind="notification"), 2)
            notice = call("POST", "/exports/confirm", dict(
                plan, kind="notification", preview_id=notice_preview["preview_id"], confirmed=True
            ), 2)
            check("DTSTART:20261205T053000Z" in calendar["content"]
                  and "DTEND:20261205T082100Z" in calendar["content"], "日历时区错误")
            check("13:30–16:21" in notice["content"] and "v2" in notice["content"], "通知时间或版本错误")
            check(call("GET") == state, "导出改变房间")
            normal = call("POST", "/routes/lookup", query, 3)
            check(normal["mode"] == "offline_simulated", "演示来源未标明")

    # 仅返回合成样例的可复核字段。内部地址、令牌、房间号和邀请信息不出现在报告中。
    return {
        "scope": "四个独立 HTTP 身份，两个 Uvicorn 进程，共用临时 SQLite，使用合成表单",
        "input": "fixtures/week5-room-input.json", "device_count": 0,
        "excluded": ["真实模型", "实测交通", "Flutter APK", "Android 真机导入与粘贴"],
        "confirmed": 4, "reload_verified": 4,
        "rejected": [s["error"]["code"] for s in (stale, pending, rejected)],
        "retry_unchanged": True, "active_plan": active,
        "lookup": {"offline": normal, "timeout": fallback, "uncovered": missing},
        "calendar_utc": ["20261205T053000Z", "20261205T082100Z"],
        "notice_sha256": hashlib.sha256(notice["content"].encode()).hexdigest(),
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
