"""Authenticated, per-turn WebSocket chat. A socket may span multiple conversations."""
import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.agents.orchestrator import chat_stream
from backend.api.routes.auth import resolve, check_limit
from backend.db.database import async_session
from backend.models import ConversationModel, MessageModel
from backend.services.chat_persistence import ensure_user, create_conversation, save_message
from backend.services.preferences import parse_command, preferences

logger = logging.getLogger(__name__)
router = APIRouter()


async def _turn(ws, req):
    openid = await resolve(req.get("token"))
    if not openid:
        await ws.send_json({"type": "error", "code": 401, "content": "请先登录"})
        return
    cid = req.get("character_id", "sweet")
    msg = req.get("message")
    conv_id = req.get("conversation_id") or ""
    if (not isinstance(msg, str) or not msg.strip() or len(msg) > 2000
            or not isinstance(cid, str) or not 0 < len(cid) <= 32
            or not isinstance(conv_id, str) or len(conv_id) > 32):
        await ws.send_json({"type": "error", "content": "消息或角色格式不正确"})
        return

    await check_limit("user:" + openid)
    async with async_session() as db:
        user = await ensure_user(openid, db)
        uid = user.id
        if not user.is_active:
            await ws.send_json({"type": "error", "content": "账号不可用"})
            return
        if conv_id:
            conv = await db.get(ConversationModel, conv_id)
            if not conv or (conv.user_id, conv.character_id) != (uid, cid):
                await ws.send_json({"type": "error", "content": "会话不可用，请新建对话"})
                return

    try:
        async with async_session() as db:
            handled, context = await preferences(db, uid, cid, msg)
    except SQLAlchemyError:
        # On gradual rollout, a missing migration must not block ordinary chat.
        logger.warning("偏好存储不可用")
        if parse_command(msg):
            await ws.send_json({"type": "error", "content": "偏好服务暂不可用，未确认保存"})
            return
        handled, context = False, ""
    if handled:
        await ws.send_json({"type": "token", "content": context})
        await ws.send_json({"type": "done"})
        return

    async with async_session() as db:
        if not conv_id:
            conv_id = (await create_conversation(uid, cid, db)).id
            await ws.send_json({"type": "conv", "content": conv_id})
        # Use only server-held history from this conversation, never client-provided roles.
        rows = (await db.execute(
            select(MessageModel).where(MessageModel.conversation_id == conv_id)
            .order_by(MessageModel.id.desc()).limit(10)
        )).scalars().all()
        history = [(HumanMessage if row.role == "user" else AIMessage)(content=row.content)
                   for row in reversed(rows)]
        await save_message(conv_id, "user", msg, db=db)

    tokens, voice = [], ""
    async for event in chat_stream(msg, history, cid, saved_preferences=context):
        if event.type == "done":
            break
        if event.type == "token":
            tokens.append(event.content)
        elif event.type == "voice":
            voice = event.content
        await ws.send_text(event.model_dump_json())
    if tokens:
        async with async_session() as db:
            await save_message(conv_id, "assistant", "".join(tokens), voice_url=voice, db=db)
    await ws.send_json({"type": "done"})


@router.websocket("/ws/v1/gf/chat")
async def gf_ws(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            try:
                req = await ws.receive_json()
                if not isinstance(req, dict):
                    raise ValueError("invalid message")
                await _turn(ws, req)
            except HTTPException as exc:
                await ws.send_json({"type": "error", "code": exc.status_code, "content": exc.detail})
            except WebSocketDisconnect:
                return
            except Exception as exc:
                logger.warning("对话未完成 (%s)", type(exc).__name__)
                await ws.send_json({"type": "error", "content": "本轮对话失败，请重试"})
    except WebSocketDisconnect:
        return
