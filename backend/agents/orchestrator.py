"""
LangGraph 编排器 — 并行执行 + ReAct 工具调用
Author: ch

图谱:
        ┌─ perception ─┐
  START ┤              ├─→ persona → knowledge → response(ReAct) → END
        └─ memory ─────┘

LangGraph 特性展示:
  - StateGraph: AgentState 在节点间流转
  - Fan-out/Fan-in: perception 和 memory 并行执行，汇聚到 persona
  - 消息累积 Reducer: operator.add 自动合并 messages
  - ReAct 循环: response 节点内 LLM 自主决定工具调用
"""

from pydantic import BaseModel
from langgraph.graph import StateGraph, END, START
from backend.agents.state import AgentState
from backend.agents.perception_agent import perception_node
from backend.agents.memory_agent import memory_node
from backend.agents.persona_agent import persona_node
from backend.agents.knowledge_agent import knowledge_retrieval_node
from backend.agents.response_agent import response_node, response_stream


class ChatResult(BaseModel):
    emotion: str
    intent: str
    thinking: str
    response: str
    voice_url: str = ""


class StreamEvent(BaseModel):
    type: str
    content: str = ""


def build_graph():
    """构建 LangGraph 状态图 — perception 和 memory 并行执行"""
    workflow = StateGraph(AgentState)

    # 注册节点
    workflow.add_node("perception", perception_node)
    workflow.add_node("memory", memory_node)
    workflow.add_node("persona", persona_node)
    workflow.add_node("knowledge", knowledge_retrieval_node)
    workflow.add_node("response", response_node)

    # Fan-out: perception 和 memory 从 START 并行出发
    workflow.add_edge(START, "perception")
    workflow.add_edge(START, "memory")

    # Fan-in: 两者完成后汇聚到 persona
    workflow.add_edge("perception", "persona")
    workflow.add_edge("memory", "persona")

    # 后续串行
    workflow.add_edge("persona", "knowledge")
    workflow.add_edge("knowledge", "response")
    workflow.add_edge("response", END)

    return workflow.compile()


graph = build_graph()


async def chat(user_message: str, chat_history: list | None = None, character_id: str = "sweet", *, saved_preferences: str = "") -> ChatResult:
    """非流式对话 — 通过 LangGraph 图执行"""
    state: AgentState = {
        "user_message": user_message, "character_id": character_id,
        "saved_preferences": saved_preferences,
        "messages": list(chat_history) if chat_history else [],
        "emotion": "", "intent": "", "user_profile": "",
        "persona_guidance": "", "retrieved_context": "",
        "thinking": "", "final_response": "",
        "wants_voice": False, "voice_url": "",
    }
    result = await graph.ainvoke(state)
    return ChatResult(
        emotion=result.get("emotion", ""),
        intent=result.get("intent", ""),
        thinking=_build_thinking(result),
        response=result.get("final_response", ""),
        voice_url=result.get("voice_url", ""),
    )


async def chat_stream(user_message: str, chat_history: list | None = None, character_id: str = "sweet", *, saved_preferences: str = ""):
    """
    流式对话 — 手动执行节点以支持逐 Token 输出。

    流程:
      1. 并行执行 perception + memory
      2. 串行执行 persona → knowledge
      3. response ReAct 循环: yield 工具事件 + Token 流
      4. 如有语音 URL → yield voice 事件
    """
    import asyncio

    state: AgentState = {
        "user_message": user_message, "character_id": character_id,
        "saved_preferences": saved_preferences,
        "messages": list(chat_history) if chat_history else [],
        "emotion": "", "intent": "", "user_profile": "",
        "persona_guidance": "", "retrieved_context": "",
        "thinking": "", "final_response": "",
        "wants_voice": False, "voice_url": "",
    }

    # ── 阶段 1: 并行执行 perception + memory ──
    perception_result, memory_result = await asyncio.gather(
        perception_node(state),
        memory_node(state),
    )
    state.update(perception_result)
    state.update(memory_result)

    # ── 阶段 2: 串行 persona → knowledge ──
    state.update(await persona_node(state))
    state.update(await knowledge_retrieval_node(state))

    # yield thinking 事件
    yield StreamEvent(type="thinking", content=_build_thinking(state))

    # ── 阶段 3: response ReAct 循环 ──
    voice_url = ""
    async for event in response_stream(state):
        etype = event.get("type", "") if isinstance(event, dict) else getattr(event, "type", "")
        econtent = event.get("content", "") if isinstance(event, dict) else getattr(event, "content", "")

        if etype == "token":
            yield StreamEvent(type="token", content=econtent)
        elif etype == "tool_call":
            tool_name = event.get("name", "") if isinstance(event, dict) else ""
            yield StreamEvent(type="tool_call", content=tool_name)
        elif etype == "tool_result":
            tool_name = event.get("name", "") if isinstance(event, dict) else ""
            result_preview = event.get("result", "")[:100] if isinstance(event, dict) else ""
            yield StreamEvent(type="tool_result", content=f"{tool_name}: {result_preview}")
        elif etype == "voice":
            voice_url = econtent
        elif etype == "done":
            break

    # ── 阶段 4: 语音 URL ──
    if voice_url:
        yield StreamEvent(type="voice", content=voice_url)

    yield StreamEvent(type="done")


def _build_thinking(state):
    """构建思考过程摘要"""
    m = {"开心": "他心情不错", "难过": "需要我安慰", "生气": "先别急着给建议",
         "焦虑": "我要让他安心", "平静": "日常聊天", "撒娇": "他在撒娇呢"}
    i = {"倾诉": "他想要我倾听", "求助": "需要我帮忙", "闲聊": "想和我聊聊",
         "撒娇": "想要我宠他", "关心": "他在关心我"}
    e = state.get("emotion", "平静")
    t = state.get("intent", "闲聊")
    ctx = "，查了知识库" if state.get("retrieved_context") else ""
    return f"{m.get(e, '')}，{i.get(t, '')}{ctx}"
