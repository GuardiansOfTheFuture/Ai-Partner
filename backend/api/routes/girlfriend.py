"""AI 女友 API"""
import logging
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage, AIMessage
from backend.db.database import async_session
from backend.agents.orchestrator import chat, chat_stream, ChatResult
from backend.models import ConversationModel, list_characters
from backend.api.routes.auth import resolve, check_limit
from backend.services.chat_persistence import (
    ensure_user, list_conversations, get_messages,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/gf", tags=["AI女友"])


class GfChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    character_id: str = Field(default="sweet")
    chat_history: list[dict] = Field(default_factory=list)


def _to_lc(history: list[dict]) -> list:
    msgs = []
    for m in history:
        if m["role"] == "user":
            msgs.append(HumanMessage(content=m["content"]))
        else:
            msgs.append(AIMessage(content=m["content"]))
    return msgs


async def _get_openid(token: str, authorization: str = "") -> str:
    if authorization:
        scheme, _, value = authorization.partition(" ")
        token = value.strip() if scheme.lower() == "bearer" else ""
    identity = await resolve(token)
    if not identity:
        raise HTTPException(status_code=401, detail="请先登录")
    return identity


@router.get("/characters")
async def get_characters():
    return {"characters": await list_characters()}


@router.post("/chat", response_model=ChatResult)
async def send_message(req: GfChatRequest, request: Request):
    await check_limit("ip:" + (request.client.host if request.client else "unknown"))
    return await chat(req.message, _to_lc(req.chat_history), req.character_id)


@router.post("/stream")
async def send_message_stream(req: GfChatRequest, request: Request):
    await check_limit("ip:" + (request.client.host if request.client else "unknown"))
    async def generate():
        async for event in chat_stream(req.message, _to_lc(req.chat_history), req.character_id):
            yield f"data: {event.model_dump_json()}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── 对话历史 ──

@router.get("/conversations")
async def get_conversations(token: str = "", authorization: str = Header(default="")):
    """获取当前用户的对话列表"""
    openid = await _get_openid(token, authorization)
    async with async_session() as db:
        user = await ensure_user(openid, db)
        if not user.is_active:
            raise HTTPException(status_code=403, detail="账号不可用")
        convs = await list_conversations(user.id, db)
    return {"conversations": convs}


@router.get("/conversations/{conv_id}/messages")
async def get_conv_messages(conv_id: str, token: str = "", authorization: str = Header(default="")):
    """获取指定对话的消息历史"""
    openid = await _get_openid(token, authorization)
    async with async_session() as db:
        user = await ensure_user(openid, db)
        if not user.is_active:
            raise HTTPException(status_code=403, detail="账号不可用")
        conv = await db.get(ConversationModel, conv_id)
        if not conv or conv.user_id != user.id:
            raise HTTPException(status_code=404, detail="会话不存在")
        msgs = await get_messages(conv_id, db)
    return {"messages": msgs, "conversation_id": conv_id}
