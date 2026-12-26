"""
微信登录 API
Author: ch

流程: wx.login() → code → 后端 → openid → token
开发阶段没有真实 AppID 时，用设备标识模拟登录
"""

from backend.services.access import AccessStore
import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from backend.config import settings

router = APIRouter(prefix="/api/v1/auth", tags=["认证"])

access = AccessStore(settings.redis_url, settings.session_ttl, settings.chat_per_minute)


class LoginRequest(BaseModel):
    code: str = Field(..., description="wx.login() 返回的临时 code")


class DevLoginRequest(BaseModel):
    """开发模式：不需要微信 code，用设备标识登录"""
    device_id: str = Field(default="dev-user-001")


class LoginResponse(BaseModel):
    token: str
    openid: str
    is_new_user: bool = False


@router.post("/login", response_model=LoginResponse)
async def wx_login(req: LoginRequest):
    """
    微信登录 — 用 code 换 openid

    仅使用微信登录凭证。开发测试单独使用 dev-login 接口。
    """
    openid = await _code_to_openid(req.code)

    if not openid:
        raise HTTPException(status_code=400, detail="登录失败，无效的 code")

    return await _issue(openid)


async def _issue(openid):
    try:
        token, is_new = await access.issue(openid)
    except Exception:
        raise HTTPException(status_code=503, detail="登录服务暂不可用") from None
    return LoginResponse(token=token, openid=openid, is_new_user=is_new)


async def resolve(token):
    try:
        return await access.resolve(token)
    except Exception:
        raise HTTPException(status_code=503, detail="认证服务暂不可用") from None


async def check_limit(principal):
    try:
        allowed = await access.allowed(principal)
    except Exception:
        raise HTTPException(status_code=503, detail="额度服务暂不可用") from None
    if not allowed:
        raise HTTPException(status_code=429, detail="发送过于频繁，请一分钟后再试")


@router.post("/dev-login", response_model=LoginResponse)
async def dev_login(req: DevLoginRequest):
    """开发模式登录 — 不经过微信，直接用设备 ID"""
    if not settings.debug:
        raise HTTPException(status_code=404, detail="开发登录已关闭")
    openid = f"dev_{req.device_id}"
    return await _issue(openid)


async def _code_to_openid(code: str) -> str:
    """调微信 jscode2session 接口换 openid"""
    if not settings.wx_appid or not settings.wx_secret:
        raise HTTPException(status_code=503, detail="服务端未配置微信登录")
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                "https://api.weixin.qq.com/sns/jscode2session",
                params={
                    "appid": settings.wx_appid,
                    "secret": settings.wx_secret,
                    "js_code": code,
                    "grant_type": "authorization_code",
                },
            )
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(status_code=502, detail="微信登录服务暂不可用") from None
    return data.get("openid", "") if isinstance(data, dict) else ""
