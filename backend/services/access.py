"""Worker-shared sessions and a first-request anchored 60s chat window."""
from collections import OrderedDict
from hashlib import sha256
import secrets
import time

_WINDOW = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], 60) end
return n
"""


def _key(kind, value):
    return "partner:v1:" + kind + ":" + sha256(value.encode()).hexdigest()


class AccessStore:
    def __init__(self, url="", ttl=86400, limit=0):
        self.ttl = ttl
        self.limit = limit
        self.sessions = OrderedDict()
        self.redis = None
        if url:
            from redis.asyncio import Redis
            self.redis = Redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)
        elif limit:
            raise ValueError("CHAT_PER_MINUTE requires REDIS_URL")

    async def close(self):
        if self.redis is not None:
            await self.redis.aclose()

    async def issue(self, openid):
        token = secrets.token_hex(32)
        key = _key("session", token)
        if self.redis is not None:
            async with self.redis.pipeline(transaction=True) as tx:
                tx.set(key, openid, ex=self.ttl)
                tx.set(_key("recent", openid), "1", ex=self.ttl, get=True)
                _, previous = await tx.execute()
            return token, previous is None
        now = time.monotonic()
        while self.sessions and next(iter(self.sessions.values()))[0] <= now:
            self.sessions.popitem(last=False)
        is_new = not any(identity == openid for _, identity in self.sessions.values())
        if len(self.sessions) >= 10000:
            self.sessions.popitem(last=False)
        self.sessions[key] = (now + self.ttl, openid)
        return token, is_new

    async def resolve(self, token):
        if not isinstance(token, str) or len(token) != 64:
            return None
        key = _key("session", token)
        if self.redis is not None:
            return await self.redis.get(key)
        expires, identity = self.sessions.get(key, (0, None))
        if time.monotonic() < expires:
            return identity
        self.sessions.pop(key, None)
        return None

    async def allowed(self, principal):
        if not self.limit:
            return True
        count = await self.redis.eval(_WINDOW, 1, _key("quota", principal))
        return count <= self.limit
