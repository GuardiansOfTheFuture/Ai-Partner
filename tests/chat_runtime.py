"""Redis and real LangChain message types, no model or WeChat credentials."""
import asyncio
import os
import sys
import unittest
import uuid
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from backend.services.access import AccessStore, _key
from backend.services.usage import UsageLogger, estimate, token_counts


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_session_quota_and_expiry(self):
        a, b = (AccessStore(os.environ["REDIS_URL"], 60, 3) for _ in range(2))
        self.addAsyncCleanup(a.close)
        self.addAsyncCleanup(b.close)
        owner = uuid.uuid4().hex
        token, first = await a.issue(owner)
        self.assertTrue(first)
        self.assertEqual(await b.resolve(token), owner)
        self.assertFalse((await b.issue(owner))[1])
        self.assertIsNone(await b.resolve("x" * 64))
        allowed = await asyncio.gather(*(store.allowed(owner) for store in [a, b] * 6))
        self.assertEqual(sum(allowed), 3)
        self.assertTrue(await b.allowed(owner + "2"))
        self.assertTrue(0 < await b.redis.ttl(_key("quota", owner)) <= 60)
        key = _key("session", token)
        self.assertTrue(0 < await b.redis.ttl(key) <= 60)
        await a.redis.expire(key, 0)
        self.assertIsNone(await b.resolve(token))

    async def test_local_session_expires(self):
        local = AccessStore(ttl=60)
        token, _ = await local.issue("alice")
        self.assertEqual(await local.resolve(token), "alice")
        with patch("backend.services.access.time", NS(monotonic=lambda: float("inf"))):
            self.assertIsNone(await local.resolve(token))
        with self.assertRaises(ValueError):
            AccessStore(limit=1)

    def test_usage_missing_and_repeated_metadata(self):
        msg = AIMessage(content="private reply", usage_metadata={
            "input_tokens": 100, "output_tokens": 20, "total_tokens": 120})
        result = NS(generations=[[NS(message=msg)]], llm_output={"token_usage": {
            "prompt_tokens": 100, "completion_tokens": 20}})
        self.assertEqual(token_counts(result), (100, 20))
        with patch.dict(os.environ, LLM_PRICE_MODEL="sample", LLM_INPUT_CNY_PER_MILLION="1",
                        LLM_OUTPUT_CNY_PER_MILLION="2"):
            self.assertEqual(estimate("sample", 100, 20), "0.00014")
            self.assertEqual(estimate("other", 100, 20), "unknown")
            self.assertEqual(estimate("sample", *token_counts(NS())), "unknown")
            with self.assertLogs("backend.services.usage", level="INFO") as logs:
                UsageLogger("sample").on_llm_end(result)
            self.assertIn("estimated_cny=0.00014", logs.output[0])
            self.assertNotIn("private reply", logs.output[0])

    async def test_stream_calls_model_once_per_round_with_split_tool_args(self):
        calls = []
        tool = AsyncMock()
        tool.ainvoke.return_value = "ok"

        async def stream(messages):
            calls.append(list(messages))
            if len(calls) == 1:
                yield AIMessageChunk(content="", tool_call_chunks=[
                    dict(name="lookup", args='{"q":', id="t1", index=0)])
                yield AIMessageChunk(content="", tool_call_chunks=[
                    dict(name=None, args='"abc"}', id=None, index=0)])
            else:
                yield AIMessageChunk(content="你")
                yield AIMessageChunk(content="好")

        model = NS(astream=stream, ainvoke=AsyncMock(return_value=AIMessage(content="同步回复")))
        factory = NS(get_llm=lambda **kwargs: NS(bind_tools=lambda _: model))
        with patch.dict(sys.modules, {"backend.core.llm": factory,
                                     "backend.agents.tools": NS(TOOLS=[], TOOL_MAP={"lookup": tool})}):
            from backend.agents.response_agent import response_stream, response_node
            state = {"user_message": "test"}
            events = [event async for event in response_stream(state)]
            self.assertEqual([e["type"] for e in events], ["tool_call", "tool_result", "token", "token", "done"])
            self.assertEqual(len(calls), 2)
            tool.ainvoke.assert_awaited_once_with({"q": "abc"})
            self.assertIsInstance(calls[1][-1], ToolMessage)
            self.assertEqual(calls[1][-1].tool_call_id, "t1")
            self.assertEqual((await response_node(state))["final_response"], "同步回复")
            model.ainvoke.assert_awaited_once()
