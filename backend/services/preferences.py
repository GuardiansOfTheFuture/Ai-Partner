"""Explicit, per-account and per-character preferences. Commands bypass the model."""
import json
import re
from dataclasses import dataclass

from backend.services.retrieval import terms


@dataclass(frozen=True)
class Command:
    action: str
    key: str = ""
    value: str = ""


HELP = "发送 /记住 主题=内容、/记忆 或 /忘记 主题。主题最多32字，内容最多160字。"


def parse_command(raw: str) -> Command | None:
    text = raw.strip()
    if text == "/记忆":
        return Command("list")
    if not text.startswith(("/记住", "/忘记", "/记忆")):
        return None
    match = re.fullmatch(r"/记住\s+([a-zA-Z0-9_\u3400-\u9fff-]{1,32})\s*[=＝]\s*([^\r\n]{1,160})", text)
    if match and match[2].strip() and not any(ord(ch) < 32 for ch in match[2]):
        return Command("set", match[1].lower(), match[2].strip())
    forget = re.fullmatch(r"/忘记\s+([a-zA-Z0-9_\u3400-\u9fff-]{1,32})", text)
    return Command("delete", forget[1].lower()) if forget else Command("help")


def select_preferences(rows: list[tuple[str, str]], query: str, budget: int = 480) -> str:
    """Input is newest first. Prefer explicit key hits and break equal scores by recency."""
    q = set(terms(query))
    def score(item):
        key, value = item
        return (key in query.lower(), len(q.intersection(terms(key + " " + value))))
    selected = {}
    for key, value in sorted(rows, key=score, reverse=True):
        proposed = {**selected, key: value}
        if len(json.dumps(proposed, ensure_ascii=False)) <= budget:
            selected = proposed
        if len(selected) == 4:
            break
    return json.dumps(selected, ensure_ascii=False) if selected else ""


# Parameterized SQL kept independent of the ORM for deterministic store tests.
READ = """SELECT pref_key, pref_value FROM chat_preference
          WHERE user_id=:user_id AND character_id=:character_id
          ORDER BY updated_at DESC, id DESC LIMIT 32"""
DELETE = """DELETE FROM chat_preference WHERE user_id=:user_id
            AND character_id=:character_id AND pref_key=:key"""
INSERT = """INSERT INTO chat_preference (user_id, character_id, pref_key, pref_value)
            VALUES (:user_id, :character_id, :key, :value)"""


async def preferences(db, user_id: str, character_id: str, raw: str) -> tuple[bool, str]:
    """Return (handled_command, reply_or_context). The caller supplies a verified identity."""
    from sqlalchemy import text

    if not user_id or not character_id or len(character_id) > 32:
        raise ValueError("缺少记忆所属用户或角色")
    command = parse_command(raw)
    args = {"user_id": user_id, "character_id": character_id}
    if command and command.action == "help":
        return True, HELP
    if command and command.action in ("set", "delete"):
        # Serialize modifications to one user's slots, including the capacity check.
        await db.execute(text("SELECT id FROM users WHERE id=:user_id FOR UPDATE"), {"user_id": user_id})
        args["key"] = command.key
        removed = await db.execute(text(DELETE), args)
        if command.action == "delete":
            await db.commit()
            return True, "已删除该偏好。" if removed.rowcount else "没有这条偏好。"
        if len((await db.execute(text(READ), args)).all()) >= 32:
            await db.rollback()
            return True, "已存满 32 条偏好，请先删除旧偏好。"
        await db.execute(text(INSERT), dict(args, value=command.value))
        await db.commit()
        return True, "已保存该偏好，当前角色的新对话也会生效。"
    rows = (await db.execute(text(READ), args)).all()
    if command:
        return True, "\n".join(f"{key} = {value}" for key, value in rows) or "尚无偏好。" + HELP
    return False, select_preferences(rows, raw)
