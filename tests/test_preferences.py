"""SQLite exercises the store SQL. MySQL row locks require a separate integration test."""
import json
import sqlite3
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.services.preferences import parse_command, preferences, select_preferences


class Store:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
            CREATE TABLE users(id TEXT PRIMARY KEY);
            INSERT INTO users VALUES ('alice'), ('bob');
            CREATE TABLE chat_preference(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT,
                character_id TEXT, pref_key TEXT, pref_value TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, character_id, pref_key));
        """)

    async def execute(self, sql, params):
        cur = self.db.execute(sql.removesuffix(" FOR UPDATE"), params)
        return SimpleNamespace(all=cur.fetchall, rowcount=cur.rowcount)

    async def commit(self):
        self.db.commit()

    async def rollback(self):
        self.db.rollback()


class PreferenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        ctx = patch.dict(sys.modules, {"sqlalchemy": SimpleNamespace(text=lambda sql: sql)})
        ctx.start()
        self.addCleanup(ctx.stop)

    async def tell(self, raw, uid="alice", cid="mentor"):
        return await preferences(self.store, uid, cid, raw)

    async def test_cross_session_correction_and_forgetting(self):
        self.assertTrue((await self.tell("/记住 称呼=阿宁"))[0])
        self.assertIn("阿宁", (await self.tell("你记得我的称呼吗"))[1])
        await self.tell("/记住 称呼=小李")
        self.assertEqual(await self.tell("/记忆"), (True, "称呼 = 小李"))
        await self.tell("/忘记 称呼")
        self.assertEqual(await self.tell("你好"), (False, ""))

    async def test_scope(self):
        await self.tell("/记住 城市=成都")
        for uid, cid in [("bob", "mentor"), ("alice", "sweet")]:
            self.assertEqual(await self.tell("城市", uid, cid), (False, ""))
            await self.tell("/忘记 城市", uid, cid)
        self.assertIn("成都", (await self.tell("/记忆"))[1])

    async def test_only_explicit_commands_write(self):
        for raw in ("我住在上海", "示例 /记住 称呼=丁", "请记住我的偏好"):
            self.assertIsNone(parse_command(raw))
            self.assertEqual(await self.tell(raw), (False, ""))
        for raw in ("/记住 ", "/记住 主题=", "/记住 a=" + "字" * 161, "/忘记"):
            self.assertEqual(parse_command(raw).action, "help")
        with self.assertRaises(ValueError):
            await self.tell("/记忆", uid="")

    async def test_capacity_edits_and_budget(self):
        for i in range(32):
            await self.tell(f"/记住 k{i}=" + "中" * 155)
        self.assertIn("存满", (await self.tell("/记住 other=1"))[1])
        await self.tell("/记住 k0=changed")
        _, context = await self.tell("我的 k0")
        self.assertEqual(json.loads(context)["k0"], "changed")
        self.assertLessEqual(len(context), 480)
        self.assertLessEqual(len(json.loads(context)), 4)

    def test_relevance_over_recency(self):
        rows = [(str(i), "材料") for i in range(8)] + [("方向", "知识图谱")]
        picked = json.loads(select_preferences(rows, "知识图谱如何入门"))
        self.assertEqual(list(picked), ["方向", "0", "1", "2"])
