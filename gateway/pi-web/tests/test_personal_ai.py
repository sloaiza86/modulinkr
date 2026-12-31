"""Separación de los datos del asistente y uso de la API configurada en el Gateway."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / "pi-service")]

import assistant_api as api
import assistant_identity
from assistant_sessions import Sessions, SessionError
from modbus_ai_provider import ProviderQuotaError
from supervision import Notifications
import web_service


ORIGIN = "https://gateway.example"
PROVIDER = "/api/ai/provider"
INBOX = "/api/sistema/notificaciones"
ENV = {"MODULINKR_WEB_CERT": "fixture", "MODULINKR_WEB_KEY": "fixture",
       "MODULINKR_IDENTITY_CONFIG": "fixture"}


def private_notice(store, actor):
    item = store.event("private", "Test", "Test", "info", "", time.time())
    item.update(recipient=actor, receipts={})
    store.save(time.time())


class ExistingDataTests(unittest.TestCase):
    def test_only_attested_files_restore_the_previous_owner(self):
        from lirki_store import Conversations
        import lirki_reports as reports

        issuer = "https://identity.example/realms/test"
        previous = assistant_identity.digest("operator")
        original = assistant_identity.principal(issuer, "operator")
        other = assistant_identity.principal("https://other.example/realms/test", "operator")
        admin = assistant_identity.principal(issuer, "admin")
        for case in ("verified", "missing", "different", "writable", "untrusted", "partial", "late", "altered"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                files = {name: root / name for name in ("chat", "catalog", "notifications")}
                proof = root / "proof.json"
                history = Conversations(files["chat"])
                chat = history.append(previous, 1, b"session", None, 0,
                                      {"question":"temperature", "answer":{"kind":"latest"}}, required=1)
                reports.schedule(history, previous, {"key":"sample", "label":{"origin":7}}, "daily", "UTC", 12)
                catalog = Sessions(files["catalog"])
                sid = catalog.create("operator", "Meter", b"sample", "draft", "device")["id"]
                for database in (history.path, catalog.path):
                    with sqlite3.connect(database) as db:
                        db.execute("PRAGMA user_version=0")
                inbox = Notifications(files["notifications"])
                private_notice(inbox, previous)
                inbox.data["events"][0]["receipts"][previous] = "read"
                inbox.save(time.time())
                hashes = {k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in files.items()}
                if case == "different":
                    hashes = dict.fromkeys(hashes, "0"*64)
                if case == "partial":
                    del hashes["catalog"]
                if case not in ("missing", "late", "altered"):
                    proof.write_text(json.dumps({"issuer_sha256":assistant_identity.digest(issuer), "files":hashes}))
                    proof.chmod(0o666 if case == "writable" else 0o644)
                owner = os.geteuid() + int(case == "untrusted")
                with patch.object(assistant_identity, "ORIGIN_FILE", proof), \
                        patch.object(assistant_identity, "ORIGIN_OWNER", owner):
                    history = Conversations(files["chat"])
                    catalog = Sessions(files["catalog"])
                    inbox = Notifications(files["notifications"])
                    inbox.save(time.time())
                    if case in ("late", "altered"):
                        self.assertFalse(history.history(original, 2))
                        self.assertFalse(history.history(other, 2))
                        self.assertEqual(inbox.snapshot(viewer=(admin, True))["event_count"], 0)
                        history.append(other, 1, b"session", None, 0,
                                       {"question":"separate", "answer":{"kind":"latest"}}, required=1)
                        catalog.create(other, "Meter", None, "draft", "device")
                        if case == "altered":
                            with history.transaction() as db:
                                db.execute("UPDATE chats SET updated=0 WHERE id=?", (chat["id"],))
                            with sqlite3.connect(catalog.path) as db:
                                db.execute("UPDATE unattributed_sessions SET updated=0")
                            saved = json.loads(inbox.path.read_bytes())
                            saved["meta"]["unattributed_notifications"][0]["receipts"] = {}
                            inbox.path.write_text(json.dumps(saved))
                        proof.write_text(json.dumps({"issuer_sha256":assistant_identity.digest(issuer), "files":hashes}))
                        proof.chmod(0o644)
                        history = Conversations(files["chat"])
                        catalog = Sessions(files["catalog"])
                        inbox = Notifications(files["notifications"])
                        inbox.save(time.time())
                for attempt in range(2):
                    if attempt:
                        history = Conversations(files["chat"])
                        catalog = Sessions(files["catalog"])
                        inbox = Notifications(files["notifications"])
                    self.assertEqual([x["title"] for x in history.history(other, 2)],
                                     ["separate"] if case in ("late", "altered") else [])
                    self.assertFalse(history.history(original, 0))
                    self.assertFalse(reports.summaries(history, other))
                    self.assertEqual(inbox.snapshot(viewer=(other, True))["event_count"], 0)
                    with self.assertRaises(SessionError):
                        catalog.read(sid, other)
                    if case in ("verified", "partial", "late"):
                        self.assertEqual(history.read(original, 1, chat["id"])["turns"], [chat["turn"]])
                        self.assertEqual(len(reports.summaries(history, original)), 1)
                        self.assertEqual(inbox.snapshot(viewer=(original, False))["event_count"], 1)
                        self.assertEqual(inbox.snapshot(viewer=(original, False))["unread"], 0)
                        self.assertEqual(inbox.snapshot(viewer=(admin, True))["unread"], 1)
                    else:
                        self.assertFalse(history.history(original, 2))
                        self.assertFalse(reports.summaries(history, original))
                        self.assertEqual(inbox.snapshot(viewer=(admin, True))["event_count"], 0)
                        self.assertEqual(len(inbox.data["meta"]["unattributed_notifications"]), 1)
                        with history.transaction() as db:
                            self.assertEqual(db.execute("SELECT title FROM chats WHERE id=?", (chat["id"],)).fetchone()[0], "temperature")
                            self.assertEqual(db.execute("SELECT point FROM schedules").fetchone()[0], "sample")
                    if case in ("verified", "late"):
                        self.assertEqual(catalog.catalog_manual(sid, original), b"sample")
                    else:
                        with self.assertRaises(SessionError):
                            catalog.read(sid, original)
                        with sqlite3.connect(files["catalog"]) as db:
                            self.assertEqual(db.execute("SELECT manual FROM unattributed_sessions").fetchone()[0], b"sample")


class AssistantAccessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.users = {
            subject: SimpleNamespace(adapter=SimpleNamespace(claims={"sub": subject}),
                                     access={"canManage": subject == "admin",
                                             "permissions": ["nodes.configure", "readings.view", "notifications.confirm"]})
            for subject in ("operator", "admin", "other")
        }

        async def authenticated(sid):
            return self.users[sid]

        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=ORIGIN, issuer="https://identity.example/realms/test"),
                                  require_async=authenticated, is_current=lambda *_: True)
        self.enterContext(patch.dict(os.environ, ENV))
        self.enterContext(patch.object(web_service, "IDENTITY", manager))
        self.notices = Notifications(self.directory / "inbox.json")
        self.enterContext(patch.object(web_service.systemapi.supervisor, "store", self.notices))
        self.enterContext(patch.object(api, "_store", Sessions(self.directory / "sessions.db")))
        self.enterContext(patch.object(api, "provider", api.Provider()))
        self.verify = self.enterContext(patch.object(api, "test_provider_connection"))
        self.persist = self.enterContext(patch.object(api.provider, "persist"))
        self.shared = secrets.token_urlsafe(32)
        self.shared_config = {"provider": "openai", "model": "shared", "base_url": "https://api.openai.com/v1"}
        api.provider.state.update(self.shared_config, self.shared)
        self.http = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web_service.app), base_url=ORIGIN,
            headers={"Origin": ORIGIN, "X-Modulinkr-Notifications": "1"}))
        self.login_as("operator")

    def login_as(self, name):
        self.http.cookies.set(web_service.COOKIE, name)

    def another_session(self, sid):
        operator = self.users["operator"]
        self.users[sid] = SimpleNamespace(adapter=operator.adapter, access=operator.access)
        self.login_as(sid)

    def restart(self):
        for item in self.users.values():
            if getattr(item, "ai_access", None):
                item.ai_access.close()
                item.ai_access = None
        self.another_session("restarted")

    async def test_issuer_scopes_chat_reports_catalog_position_and_notifications(self):
        from lirki_fixture import DemoGateway, simulated_response
        from lirki_store import Conversations
        import lirki_agent
        import lirki_reports as reports

        actor = assistant_identity.principal(web_service.IDENTITY.settings.issuer, "operator")
        store = Conversations(self.directory / "history.db")
        gateway = DemoGateway()
        state = web_service.app.state
        self.enterContext(patch.object(state, "conversations", store, create=True))
        self.enterContext(patch.object(state, "lirki_gateway", gateway, create=True))
        endpoint = "/api/ai/chat"
        body = dict(question="Temperatura del laboratorio", locale="es", timezone="Europe/Madrid")
        with patch.object(lirki_agent.transport, "post_responses", side_effect=simulated_response):
            chat = (await self.http.post(endpoint + "/ask", json=body)).json()
        url = endpoint + "/" + chat["id"]
        preference = (await self.http.get(endpoint + "?preference=true")).json()
        point = dict(key="sample", label={"origin": 7})
        due = reports.schedule(store, actor, point, "daily", "UTC", 12)["due"]
        private_notice(self.notices, actor)
        with patch.object(api.direct_catalog, "extract", return_value={"direct_catalog": {"entries": []}}):
            job = await self.http.post("/api/ai/catalogs", json={"model":"Meter", "draft_id":"draft", "device_key":"device"})
            catalog = "/api/ai/catalogs/" + job.json()["id"]
            self.assertEqual((await self.finish(catalog))["status"], "ready")
        self.restart()
        with patch.object(web_service.IDENTITY.settings, "issuer", "https://other.example/realms/test"):
            self.assertEqual((await self.http.get(url)).status_code, 404)
            self.assertEqual((await self.http.get(catalog)).status_code, 404)
            self.assertNotEqual((await self.http.get(endpoint + "?preference=true")).json(), preference)
            self.assertEqual((await self.http.get(INBOX)).json()["event_count"], 0)
            other = self.users["restarted"].ai_access
            self.assertFalse(reports.summaries(store, other.actor))
            self.assertFalse(reports.generate_one(store, gateway, due, issuer=web_service.IDENTITY.settings.issuer))
            self.login_as("admin")
            self.assertEqual((await self.http.get(INBOX)).json()["event_count"], 0)
        self.restart()
        self.assertEqual((await self.http.get(url)).json()["turns"][-1], chat["turn"])
        self.assertEqual((await self.http.get(catalog)).json()["status"], "ready")
        self.assertEqual((await self.http.get(endpoint + "?preference=true")).json(), preference)
        self.assertEqual((await self.http.get(INBOX)).json()["event_count"], 1)
        with patch.object(reports, 'report_allowed', return_value=True) as allowed:
            self.assertTrue(reports.generate_one(store, gateway, due, issuer=web_service.IDENTITY.settings.issuer))
            allowed.assert_called_with(actor)
        self.assertEqual(len(reports.summaries(store, actor)[0]["runs"]), 1)
        self.users["restarted"].access["permissions"].remove("readings.view")
        self.assertEqual((await self.http.get(url)).status_code, 404)
        self.login_as("admin")
        self.assertEqual((await self.http.get(INBOX)).json()["event_count"], 1)
        self.assertEqual((await self.http.get(url)).status_code, 404)

    async def finish(self, url):
        for _ in range(100):
            doc = (await self.http.get(url)).json()
            if doc["status"] not in ("queued", "running"):
                return doc
            await asyncio.sleep(.01)
        self.fail("timeout")

    async def test_provider_access_and_configuration_requirements(self):
        status = await self.http.get(PROVIDER + "/me")
        self.assertEqual(status.json(), dict(provider="openai", model="shared", available=True, can_configure=False))
        self.assertEqual((await self.http.get(PROVIDER)).status_code, 403)
        self.assertEqual((await self.http.post(PROVIDER, json=self.shared_config)).status_code, 403)
        self.verify.assert_not_called()
        self.persist.assert_not_called()
        self.login_as("admin")
        self.assertTrue((await self.http.get(PROVIDER + "/me")).json()["can_configure"])
        changed = dict(self.shared_config, model="updated")
        saved = await self.http.post(PROVIDER, json=changed)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertNotIn(self.shared, saved.text)
        self.persist.assert_called_once_with(changed, self.shared)
        self.login_as("operator")
        self.assertEqual((await self.http.get(PROVIDER + "/me")).json()["model"], "updated")

    async def test_quota_error_does_not_repeat_the_request(self):
        import lirki_agent
        from lirki_fixture import DemoGateway
        from lirki_store import Conversations

        state = web_service.app.state
        self.enterContext(patch.object(state, "conversations", Conversations(self.directory / "history.db"), create=True))
        self.enterContext(patch.object(state, "lirki_gateway", DemoGateway(), create=True))
        body = dict(question="Temperatura del laboratorio", locale="es", timezone="Europe/Madrid")
        with patch.object(lirki_agent.transport, "post_responses", side_effect=ProviderQuotaError("quota")) as call:
            response = await self.http.post("/api/ai/chat/ask", json=body)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(call.call_args.args[1], self.shared)
