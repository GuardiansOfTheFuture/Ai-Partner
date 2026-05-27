"""
回应 Agent — ReAct 工具调用循环 + 流式输出
Author: ch

改造: 从固定 LLM 链 → ReAct 循环（LLM 自主决定是否调用工具）

ReAct 流程:
  1. 构建 system prompt（人设 + 知识上下文 + 对话历史）
  2. llm.bind_tools(TOOLS) 绑定 6 个工具
  3. 循环（最多 5 轮）:
     a. LLM 生成回复
     b. 如果有 tool_calls → 执行工具 → 追加 ToolMessage → 继续
     c. 如果无 tool_calls → 最终回复，退出
  4. 返回 final_response + voice_url（如有）
"""

import logging
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage
from langchain_core.prompts import ChatPromptTemplate

from backend.core.llm import get_llm
from backend.agents.state import AgentState
from backend.agents.tools import TOOLS, TOOL_MAP
from backend.models import get_character_async

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 5

SYSTEM_TEMPLATE = """你的角色: {persona_guidance}

补充知识（如有则自然引用，不要提来源）:
{context}

对话历史:
{history}

要求:
- 根据需要自主决定是否使用工具
- 直接回应用户说的话，不要跑题
- 用角色的语气自然表达，不要加括号和内心戏"""


async def _build_messages(state: AgentState) -> list:
    """构建完整的消息列表（system + history + user）"""
    name = await _get_char_name(state)
    messages = state.get("messages", [])
    history = "\n".join(
        f"{'男友' if m.type == 'human' else name}: {m.content}"
        for m in messages[-6:]
    ) if messages else "无"

    system_content = SYSTEM_TEMPLATE.format(
        persona_guidance=state.get("persona_guidance", ""),
        context=state.get("retrieved_context", "") or "无",
        history=history,
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=state.get("user_message", "")),
    ]


async def _get_char_name(state: AgentState) -> str:
    cid = state.get("character_id", "sweet")
    return (await get_character_async(cid))["name"]


def _extract_voice_url(tool_results: list[dict]) -> str:
    """从工具执行记录中提取语音 URL"""
    for tr in tool_results:
        if tr.get("tool") == "generate_voice":
            result = tr.get("result", "")
            if "/audio/" in result:
                # 提取 "/audio/xxx.mp3" 部分
                idx = result.index("/audio/")
                return result[idx:].split()[0]
    return ""


async def _run_react_loop(messages: list, tool_events: list | None = None) -> tuple[str, str, list]:
    """
    执行 ReAct 循环。

    Returns:
        (final_response, voice_url, full_messages)
    """
    llm = get_llm(temperature=0.55, streaming=False)
    llm_with_tools = llm.bind_tools(TOOLS)

    tool_results = []

    for round_idx in range(MAX_TOOL_ROUNDS):
        response: AIMessage = await llm_with_tools.ainvoke(messages)
        messages.append(response)

        # 无工具调用 → 最终回复
        if not response.tool_calls:
            logger.info("ReAct 完成 | rounds=%d | 无工具调用", round_idx + 1)
            break

        # 有工具调用 → 执行工具
        logger.info("ReAct 第 %d 轮 | 工具调用: %s",
                     round_idx + 1, [tc["name"] for tc in response.tool_calls])

        for tc in response.tool_calls:
            tool_name = tc["name"]
            tool_args = tc["args"]
            tool_id = tc["id"]

            # 通知前端（如果需要）
            if tool_events is not None:
                tool_events.append({"type": "tool_call", "name": tool_name, "args": tool_args})

            # 执行工具
            tool_fn = TOOL_MAP.get(tool_name)
            if tool_fn:
                try:
                    result = await tool_fn.ainvoke(tool_args)
                except Exception as e:
                    result = f"工具执行失败: {e}"
            else:
                result = f"未知工具: {tool_name}"

            result_str = str(result)
            tool_results.append({"tool": tool_name, "args": tool_args, "result": result_str})

            # 追加 ToolMessage
            messages.append(ToolMessage(content=result_str, tool_call_id=tool_id))

            logger.info("工具执行 | %s(%s) → %s...", tool_name, tool_args, result_str[:100])

            # 通知前端
            if tool_events is not None:
                tool_events.append({"type": "tool_result", "name": tool_name, "result": result_str[:200]})
    else:
        logger.warning("ReAct 达到最大轮数 %d", MAX_TOOL_ROUNDS)

    # 提取最终回复
    final_text = messages[-1].content if messages and isinstance(messages[-1], AIMessage) else ""
    voice_url = _extract_voice_url(tool_results)

    return final_text, voice_url, messages


async def response_node(state: AgentState) -> dict:
    """回应节点: ReAct 循环（非流式）"""
    messages = await _build_messages(state)

    logger.info("Response Agent (ReAct) | msg=%.50s...", state.get("user_message", ""))

    final_text, voice_url, _ = await _run_react_loop(messages)

    result = {
        "final_response": final_text,
        "messages": [
            HumanMessage(content=state["user_message"]),
            AIMessage(content=final_text),
        ],
    }
    if voice_url:
        result["voice_url"] = voice_url

    return result


async def response_stream(state: AgentState):
    """
    回应节点: 流式版本。

    1. 运行 ReAct 循环（非流式），yield 工具事件
    2. 工具全部完成后，llm.astream() 流式输出最终回复
    """
    messages = await _build_messages(state)

    logger.info("Response Agent (ReAct Stream) | msg=%.50s...", state.get("user_message", ""))

    # 阶段 1: ReAct 循环（非流式）
    tool_events = []
    final_text, voice_url, messages = await _run_react_loop(messages, tool_events)

    # yield 工具事件
    for event in tool_events:
        yield event

    # 阶段 2: 流式输出最终回复
    # 如果 ReAct 循环中 LLM 已经生成了最终回复（无工具调用），
    # 我们需要用流式 LLM 重新生成一次以获得 token-by-token 输出
    if final_text:
        # 使用流式 LLM 重新生成（带完整消息历史，包括工具结果）
        llm_stream = get_llm(temperature=0.55, streaming=True)
        llm_stream_with_tools = llm_stream.bind_tools(TOOLS)

        # 移除最后一条 AIMessage（已有完整文本），让流式 LLM 重新生成
        if messages and isinstance(messages[-1], AIMessage):
            messages.pop()

        async for token in llm_stream_with_tools.astream(messages):
            content = token.content if hasattr(token, "content") else str(token)
            if content:
                yield {"type": "token", "content": content}

    # yield 语音 URL（如果有）
    if voice_url:
        yield {"type": "voice", "content": voice_url}

    yield {"type": "done"}
