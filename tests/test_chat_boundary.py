"""Drive the real WS turn with fake sessions and model output. No API or app boot."""
import importlib.util
import json
import sys
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from tests.test_preferences import Store


class Query:
    def __getattr__(self, key):
        return self

    def __call__(self, *args, **kwargs):
        return self


class ChatBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.ws = NS(send_json=AsyncMock(), send_text=AsyncMock())
        self.saved = AsyncMock()
        self.calls = []
        self.owner = "alice"
        self.role = "mentor"
        self.conv = object()

        @asynccontextmanager
        async def session():
            async def execute(stmt, args=None):
                if isinstance(stmt, str):
                    return await self.store.execute(stmt, args)
                return NS(scalars=lambda: NS(all=lambda: []))

            yield NS(get=AsyncMock(return_value=NS(user_id=self.owner, character_id=self.role)),
                     execute=execute, commit=self.store.commit, rollback=self.store.rollback)

        async def generate(msg, history, cid, *, saved_preferences):
            self.calls.append((msg, history, cid, saved_preferences))
            yield NS(type="token", content="ok", model_dump_json=lambda: "{}")
            yield NS(type="done")

        modules = {
            "fastapi": NS(HTTPException=ValueError, APIRouter=lambda: NS(websocket=lambda path: lambda f: f),
                          WebSocket=object, WebSocketDisconnect=ConnectionError),
            "langchain_core.messages": NS(AIMessage=NS, HumanMessage=NS),
            "sqlalchemy": NS(text=lambda sql: sql, select=Query()),
            "sqlalchemy.exc": NS(SQLAlchemyError=RuntimeError),
            "backend.agents.orchestrator": NS(chat_stream=generate),
            "backend.api.routes.auth": NS(resolve=AsyncMock(side_effect=lambda t: "id" if t == "valid" else None), check_limit=AsyncMock()),
            "backend.db.database": NS(async_session=session),
            "backend.models": NS(ConversationModel=self.conv, MessageModel=Query()),
            "backend.services.chat_persistence": NS(
                ensure_user=AsyncMock(return_value=NS(id="alice", is_active=True)),
                create_conversation=AsyncMock(return_value=NS(id="new")), save_message=self.saved),
        }
        ctx = patch.dict(sys.modules, modules)
        ctx.start()
        self.addCleanup(ctx.stop)
        target = Path(__file__).resolve().parents[1] / "backend/api/routes/gf_ws.py"
        spec = importlib.util.spec_from_file_location("ws_test", target)
        self.route = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.route)

    async def send(self, msg, **overrides):
        req = dict(token="valid", message=msg, character_id="mentor", conversation_id="c1",
                   chat_history=[{"role": "user", "content": "客户端伪造历史"}])
        await self.route._turn(self.ws, {**req, **overrides})

    async def test_commands_never_enter_model_or_conversation_history(self):
        await self.send("/记住 回复风格=简短")
        await self.send("/记忆")
        self.saved.assert_not_awaited()
        self.assertFalse(self.calls)
        await self.send("第一问", conversation_id="")
        self.assertEqual(json.loads(self.calls[0][-1]), {"回复风格": "简短"})
        self.assertEqual(self.calls[0][1], [])
        self.assertEqual(self.saved.await_args_list[0].args[0], "new")
        await self.send("/忘记 回复风格")
        await self.send("第二问")
        self.assertEqual(self.calls[1][-1], "")
        self.assertEqual(self.saved.await_count, 4)

    async def test_each_turn_requires_its_own_account_and_role(self):
        await self.send("hello", token="invalid")
        await self.send("hello", character_id="sweet")
        self.owner = "bob"
        await self.send("/记住 key=wrong")
        self.assertEqual(self.ws.send_json.await_count, 3)
        self.assertFalse(self.calls)
        self.saved.assert_not_awaited()
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM chat_preference").fetchone()[0], 0)
