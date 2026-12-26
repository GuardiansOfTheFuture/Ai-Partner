"""
微信登录 API
Author: ch

流程: wx.login() → code → 后端 → openid → token
开发阶段没有真实 AppID 时，用设备标识模拟登录
"""

import secrets
import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from backend.config import settings

router = APIRouter(prefix="/api/v1/auth", tags=["认证"])

# 内存 token 存储（接 MySQL 后迁移到数据库）
_tokens: dict[str, str] = {}  # token → openid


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

    # 检查是否新用户
    is_new = openid not in _tokens.values()

    # 生成 token
    token = secrets.token_hex(32)
    _tokens[token] = openid

    return LoginResponse(token=token, openid=openid, is_new_user=is_new)


def verify_token(token: str) -> bool:
    """校验 token 是否有效"""
    return token in _tokens


@router.post("/dev-login", response_model=LoginResponse)
async def dev_login(req: DevLoginRequest):
    """开发模式登录 — 不经过微信，直接用设备 ID"""
    if not settings.debug:
        raise HTTPException(status_code=404, detail="开发登录已关闭")
    openid = f"dev_{req.device_id}"
    is_new = openid not in _tokens.values()
    token = secrets.token_hex(32)
    _tokens[token] = openid
    return LoginResponse(token=token, openid=openid, is_new_user=is_new)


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
