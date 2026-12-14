import sqlite3
from contextlib import closing

from backend.exports import calendar
from test_trip_execution import LockedRoomCase


class ExportTests(LockedRoomCase):
    def preview(self, kind="calendar", member=1, plan=None):
        return self.request("POST", "/exports/preview", member, json=dict(plan or self.plan, kind=kind))

    def confirm_export(self, draft, member=1, **changes):
        payload = {k: draft[k] for k in ("candidate_id", "version", "kind", "preview_id")}
        return self.request("POST", "/exports/confirm", member, json={**payload, "confirmed": True, **changes})

    def database(self):
        with closing(sqlite3.connect(self.db)) as db:
            return tuple(db.iterdump())

    def test_no_authority_before_lock_or_without_credentials(self):
        self.error(self.preview(), 409, "CONFIRMATIONS_PENDING")
        self.lock()
        self.error(self.client.post(self.path + "/exports/preview", json=dict(self.plan, kind="calendar")),
                   401, "MEMBER_TOKEN_INVALID")
        self.error(self.preview("send"), 422, "INVALID_INPUT")

    def test_separate_confirmation_and_cancel_make_no_writes(self):
        self.lock()
        before = self.database()
        draft = self.ok(self.preview())
        self.assertNotIn("content", draft)
        self.assertEqual(self.database(), before)
        self.error(self.confirm_export(draft, member=2), 409, "EXPORT_PREVIEW_MISMATCH")
        self.error(self.confirm_export(draft, kind="notification"), 409, "EXPORT_PREVIEW_MISMATCH")
        self.error(self.confirm_export(draft, confirmed=False), 422, "INVALID_INPUT")
        self.error(self.confirm_export(draft, confirmed=1), 422, "INVALID_INPUT")
        self.error(self.confirm_export(draft, content="altered"), 422, "INVALID_INPUT")
        self.assertEqual(self.database(), before)
        notice = self.ok(self.confirm_export(self.ok(self.preview("notification"))))
        self.assertIn("北京时间 2026-12-05 13:30–16:21", notice["content"])
        self.assertIn(draft["meeting_point"], notice["content"])
        self.assertIn("兰州市博物馆", notice["content"])
        self.assertIn("v1", notice["content"])
        self.assertNotIn(self.members[0]["invite_code"], notice["content"])
        self.assertEqual(self.database(), before)

    def test_reselect_and_reopen_revoke_old_previews(self):
        self.lock()
        for_d1 = self.ok(self.preview("notification"))
        old = self.ok(self.preview())
        new = self.ok(self.select(self.batch, self.other, version="v1"))["selected_plan"]
        for draft in (for_d1, old):
            self.error(self.confirm_export(draft), 409, "STALE_PLAN_VERSION")
        self.error(self.preview(plan=new), 409, "CONFIRMATIONS_PENDING")
        self.lock(new)
        current = self.ok(self.preview(plan=new))
        self.error(self.confirm_export(old, **new), 409, "EXPORT_PREVIEW_MISMATCH")
        self.ok(self.request("POST", "/reopen", json={"candidate_batch_id": self.batch}))
        self.error(self.confirm_export(current), 409, "STALE_PLAN_VERSION")
        self.assertEqual(self.snapshot()["phase"], "collecting")

    def test_utc_ics_is_stable_and_locked_content_survives_start(self):
        self.lock()
        draft = self.ok(self.preview())
        first = self.ok(self.confirm_export(draft))["content"]
        self.ok(self.start())
        self.assertEqual(self.ok(self.preview()), draft)
        self.error(self.preview(plan=dict(self.plan, version="v2")), 409, "STALE_PLAN_VERSION")
        before = self.database()
        second = self.ok(self.confirm_export(draft))
        self.assertEqual(self.database(), before)
        self.assertTrue(second["media_type"].startswith("text/calendar"))
        def uid(content):
            return next(line for line in content.replace("\r\n ", "").splitlines() if line.startswith("UID:"))
        self.assertEqual(uid(first), uid(second["content"]))
        self.assertIn("DTSTART:20261205T053000Z\r\n", first)
        self.assertIn("DTEND:20261205T082100Z\r\n", first)
        self.assertTrue(first.endswith("END:VCALENDAR\r\n"))
        self.assertNotIn(self.members[0]["room_id"], first)
        self.assertNotIn(self.members[1]["member_token"], first)

    def test_icalendar_escaping_and_utf8_folding(self):
        self.lock()
        draft = self.ok(self.preview())
        draft["title"] = "中文" * 50 + ",;\\\nEND:VEVENT\r\nBEGIN:VEVENT"
        rendered = calendar("test", draft)
        for line in rendered.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75)
        self.assertEqual(rendered.count("\r\nBEGIN:VEVENT\r\n"), 1)
        self.assertIn(r"\,\;\\\nEND:VEVENT\nBEGIN:VEVENT", rendered.replace("\r\n ", ""))
