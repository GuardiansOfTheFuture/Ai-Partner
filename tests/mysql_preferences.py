"""Integration check against an explicitly configured, disposable MySQL test database."""
import asyncio
import json
import os
import uuid
import unittest

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from backend.services.chat_persistence import ensure_user
from backend.services.preferences import preferences


class MySQLPreferences(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine(os.environ["TEST_MYSQL_URL"], pool_size=4, max_overflow=0)
        self.addAsyncCleanup(engine.dispose)
        self.session = async_sessionmaker(engine, expire_on_commit=False)
        self.identity = "test" + uuid.uuid4().hex
        self.addAsyncCleanup(self.cleanup_accounts)

    async def cleanup_accounts(self):
        async with self.session() as db:
            await db.execute(text("DELETE FROM users WHERE openid IN (:a, :b)"),
                             {"a": self.identity, "b": self.identity.upper()})
            await db.commit()

    async def test_login_isolation_and_concurrent_quota(self):
        async def login(identity):
            async with self.session() as db:
                return (await ensure_user(identity, db)).id

        users = await asyncio.gather(*(login(self.identity) for _ in range(4)))
        self.assertEqual(len(set(users)), 1)
        uid = users[0]
        other = await login(self.identity.upper())
        self.assertNotEqual(uid, other)

        async def send(message, user=uid, role="mentor"):
            async with self.session() as db:
                return (await preferences(db, user, role, message))[1]

        replies = await asyncio.gather(*(send(f"/记住 key{i}=内容") for i in range(36)))
        self.assertEqual(sum("已保存" in s for s in replies), 32)
        self.assertEqual(sum("已存满" in s for s in replies), 4)
        self.assertEqual(await send("你好", user=other), "")
        self.assertEqual(await send("你好", role="sweet"), "")
        key = (await send("/记忆")).split(" = ", 1)[0]
        await send(f"/记住 {key}=已修改")
        self.assertEqual(json.loads(await send(key))[key], "已修改")
        await send(f"/忘记 {key}")
        self.assertNotIn(key, json.loads(await send(key)))
        self.assertEqual(len((await send("/记忆")).splitlines()), 31)
