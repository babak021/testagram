import datetime as dt
import time
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from automation.models import Contact, Outbound
from channels_.models import Account
from inbox.models import ReadMark, WaMsg
from inbox.wa import mirror

J = "989121112233@s.whatsapp.net"


NOW = int(time.time())


def m(i, mine=False, text="سلام", ts=NOW - 3600, **kw):
    return {"t": "msg", "id": i, "jid": J, "mine": mine, "name": "" if mine else "علی", "kind": "text", "text": text, "ts": ts, "status": 1 if mine else 0, **kw}


class WaMirror(TestCase):
    def setUp(self):
        cache.clear()
        self.acc = Account.objects.create(kind="wa", external_id="9@s", username="9")
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")

    def test_both_directions_dedupe_and_phone_label(self):
        mirror({"items": [m("A1"), m("A2", mine=True, text="جواب از گوشی"), m("A1")]})
        self.assertEqual(WaMsg.objects.count(), 2)
        out = WaMsg.objects.get(wa_id="A2")
        self.assertEqual((out.mine, out.via), (True, "phone"))
        c = Contact.objects.get(external_id=J)
        self.assertEqual((c.name, c.phone), ("علی", "+989121112233"))

    def test_history_is_not_unread_live_is_(self):
        mirror({"items": [m("H1", h=True)]})
        self.assertEqual(self.client.get("/whatsapp/").content.decode().count("ix-item unread"), 0)
        mirror({"items": [m("L1", ts=NOW + 60)]})
        self.assertEqual(self.client.get("/whatsapp/").content.decode().count("ix-item unread"), 1)

    def test_receipts_edit_delete_read(self):
        mirror({"items": [m("S1", mine=True)]})
        mirror({"items": [{"t": "st", "id": "S1", "status": 3}, {"t": "st", "id": "S1", "status": 2}]})
        self.assertEqual(WaMsg.objects.get(wa_id="S1").status, 3)          # never goes backwards
        mirror({"items": [{"t": "edit", "id": "S1", "text": "اصلاح شد"}]})
        x = WaMsg.objects.get(wa_id="S1"); self.assertEqual((x.text, x.edited), ("اصلاح شد", True))
        mirror({"items": [{"t": "del", "id": "S1"}]})
        self.assertTrue(WaMsg.objects.get(wa_id="S1").deleted)
        h = self.client.get(f"/whatsapp/chat/{Contact.objects.get().pk}/").content.decode()
        self.assertIn("این پیام حذف شد", h); self.assertNotIn("اصلاح شد", h)

    def test_phone_reply_cancels_pending_bot_but_bot_send_does_not(self):
        c = Contact.objects.create(account=self.acc, external_id=J)
        from django.utils import timezone
        pend = Outbound.objects.create(contact=c, action="dm", text="x", due_at=timezone.now() + dt.timedelta(minutes=5))
        mirror({"items": [m("P1", mine=True)]})
        pend.refresh_from_db(); self.assertEqual(pend.status, "cancelled")
        Outbound.objects.filter(pk=pend.pk).update(status="sent", extra={"wa_id": "B1"}, manual=False, due_at=timezone.now())
        mirror({"items": [m("B1", mine=True, text="x")]})
        self.assertEqual(WaMsg.objects.get(wa_id="B1").via, "bot")

    def test_opening_a_chat_marks_read_and_groups_are_ignored_by_page(self):
        mirror({"items": [m("L9", ts=NOW - 5)]})
        c = Contact.objects.get()
        self.assertEqual(self.client.get(f"/whatsapp/chat/{c.pk}/").status_code, 200)
        self.assertTrue(ReadMark.objects.filter(contact=c).exists())
        self.assertEqual(self.client.get("/whatsapp/").content.decode().count("ix-item unread"), 0)

    def test_pages_render_and_reply_goes_through_queue(self):
        mirror({"items": [m("R1")]})
        c = Contact.objects.get()
        for u in ("/whatsapp/", "/whatsapp/?tab=reply", "/whatsapp/chat/list/", f"/whatsapp/chat/{c.pk}/messages/"):
            self.assertEqual(self.client.get(u).status_code, 200, u)
        self.client.post(f"/whatsapp/chat/{c.pk}/", {"act": "reply", "text": "پاسخ پنل"})
        o = Outbound.objects.get(contact=c); self.assertEqual((o.manual, o.text, o.status), (True, "پاسخ پنل", "pending"))

    def test_hook_batch_is_queued(self):
        import os
        from jobs.models import Job
        os.environ["WA_SECRET"] = "s"
        r = self.client.post("/hooks/wa/", data={"t": "batch", "items": [m("Z1")]}, content_type="application/json", HTTP_X_WA_SECRET="s")
        self.assertEqual(r.status_code, 200); self.assertTrue(Job.objects.filter(kind="wamirror").exists())


class Backfill(TestCase):
    def test_old_messages_appear_in_mirror(self):
        import importlib
        from django.apps import apps
        from automation.models import Inbound
        acc = Account.objects.create(kind="wa", external_id="9@s", username="9")
        c = Contact.objects.create(account=acc, external_id=J, name="x")
        Inbound.objects.create(contact=c, kind="dm", text="قدیمی", external_id="old1", wa_msg_id="WID1")
        importlib.import_module("inbox.migrations.0003_backfill_wamsg").fill(apps, None)
        importlib.import_module("inbox.migrations.0003_backfill_wamsg").fill(apps, None)      # idempotent
        self.assertEqual(list(WaMsg.objects.values_list("wa_id", "text")), [("WID1", "قدیمی")])
