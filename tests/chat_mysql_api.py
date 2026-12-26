"""Exercise the FastAPI HTTP/WS routes on the CI database without WeChat or LLM traffic."""
import json
import os
import sys
import unittest
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.api.routes import auth


class Event(BaseModel):
    type: str
    content: str = ""


class ChatApiTest(unittest.TestCase):
    def setUp(self):
        engine = create_async_engine(os.environ["TEST_MYSQL_URL"])
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.alice = uuid.uuid4().hex
        self.bob = uuid.uuid4().hex
        self.prompts = []

        async def stream(message, history, role, *, saved_preferences):
            self.prompts.append((message, [m.content for m in history], role, saved_preferences))
            yield Event(type="token", content="已收到")
            yield Event(type="done")

        @asynccontextmanager
        async def lifespan(app):
            try:
                yield
            finally:
                # Remove only the test identities created by this invocation.
                async with engine.begin() as db:
                    params = {"a": self.alice, "b": self.bob}
                    users = "SELECT id FROM users WHERE openid IN (:a, :b)"
                    convs = f"SELECT id FROM conversations WHERE user_id IN ({users})"
                    await db.execute(text(f"DELETE FROM messages WHERE conversation_id IN ({convs})"), params)
                    await db.execute(text(f"DELETE FROM conversations WHERE user_id IN ({users})"), params)
                    await db.execute(text("DELETE FROM users WHERE openid IN (:a, :b)"), params)
                await engine.dispose()
                await auth.access.close()

        # Only replace remote providers and the session factory; ORM, storage and routing are real.
        self.enterContext(patch.dict(sys.modules, {
            "backend.agents.orchestrator": SimpleNamespace(chat_stream=stream, chat=AsyncMock(), ChatResult=Event),
            "backend.db.database": SimpleNamespace(async_session=sessions),
        }))
        self.enterContext(patch.object(auth.settings, "debug", False))
        exchange = AsyncMock(side_effect=lambda code: {
            "a1": self.alice, "a2": self.alice, "b": self.bob
        }.get(code, ""))
        self.enterContext(patch.object(auth, "_code_to_openid", exchange))
        from importlib import import_module
        gf_ws = import_module("backend.api.routes.gf_ws")
        girlfriend = import_module("backend.api.routes.girlfriend")
        app = FastAPI(lifespan=lifespan)
        for module in (auth, gf_ws, girlfriend):
            app.include_router(module.router)
        self.client = self.enterContext(TestClient(app))

    def login(self, code):
        result = self.client.post("/api/v1/auth/login", json={"code": code})
        self.assertEqual(result.status_code, 200)
        return result.json()["token"]

    def test_restart_forget_and_history_ownership(self):
        self.assertEqual(self.client.post("/api/v1/auth/dev-login", json={}).status_code, 404)
        self.assertEqual(self.client.post("/api/v1/auth/login", json={"code": "unknown"}).status_code, 400)
        original = self.login("a1")
        with self.client.websocket_connect("/ws/v1/gf/chat") as ws:
            ws.send_json({"token": original, "message": "/记住 风格=简练"})
            self.assertIn("已保存", ws.receive_json()["content"])
            self.assertEqual(ws.receive_json()["type"], "done")
        self.assertFalse(self.prompts)

        renewed = self.login("a2")
        self.assertNotEqual(renewed, original)
        other = self.login("b")
        with self.client.websocket_connect("/ws/v1/gf/chat") as ws:
            ws.send_json({"token": renewed, "message": "你好", "chat_history": [{"content": "伪造"}]})
            created = ws.receive_json()
            self.assertEqual(created["type"], "conv")
            cid = created["content"]
            self.assertEqual(ws.receive_json()["content"], "已收到")
            self.assertEqual(ws.receive_json()["type"], "done")
            self.assertEqual(json.loads(self.prompts[0][3]), {"风格": "简练"})
            self.assertEqual(self.prompts[0][1], [])
            for token, role in [(other, "sweet"), (renewed, "mentor")]:
                ws.send_json({"token": token, "character_id": role,
                              "conversation_id": cid, "message": "/忘记 风格"})
                self.assertEqual(ws.receive_json()["type"], "error")
            ws.send_json({"token": renewed, "message": "/忘记 风格"})
            self.assertIn("已删除", ws.receive_json()["content"])
            self.assertEqual(ws.receive_json()["type"], "done")
            ws.send_json({"token": renewed, "message": "再见", "conversation_id": cid})
            self.assertEqual(ws.receive_json()["type"], "token")
            self.assertEqual(ws.receive_json()["type"], "done")
        self.assertEqual(self.prompts[1], ("再见", ["你好", "已收到"], "sweet", ""))
        url = f"/api/v1/gf/conversations/{cid}/messages"
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, headers={"Authorization": "Bearer " + other}).status_code, 404)
        response = self.client.get(url, headers={"Authorization": "Bearer " + renewed})
        self.assertEqual([r["content"] for r in response.json()["messages"]],
                         ["你好", "已收到", "再见", "已收到"])

    def test_quota_on_relogin_does_not_run_model(self):
        self.enterContext(patch.object(auth.access, "limit", 1))
        with self.client.websocket_connect("/ws/v1/gf/chat") as ws:
            ws.send_json({"token": self.login("a1"), "message": "/记忆"})
            self.assertEqual(ws.receive_json()["type"], "token")
            self.assertEqual(ws.receive_json()["type"], "done")
            ws.send_json({"token": self.login("a2"), "message": "限流"})
            self.assertEqual(ws.receive_json()["code"], 429)
        self.assertFalse(self.prompts)
