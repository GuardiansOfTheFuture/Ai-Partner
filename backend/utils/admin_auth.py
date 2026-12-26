"""管理后台鉴权纯逻辑（零第三方依赖，可单测）。

背景：以前管理员口令硬编码在 admin.py 里、README 与登录页还预填
默认口令；更严重的是鉴权函数 _check 定义了却从未被任何接口调用，
仪表盘/文档/用户/对话/配置接口实际裸奔，未登录也能访问。

现在的规则：
  - 口令优先读配置 ADMIN_PASSWORD（.env），用户名读 ADMIN_USERNAME；
  - 开发模式（DEBUG=true）未配置时允许用开发默认口令登录，但返回
    must_change_password=True 提醒改掉；
  - 生产模式（DEBUG=false）未配置 ADMIN_PASSWORD 时直接拒绝登录
    （503 + 人话说明），绝不让默认口令上线。
"""

import secrets

DEFAULT_ADMIN_USERNAME = "admin"
# 仅开发模式兜底；生产模式未配置 ADMIN_PASSWORD 时不生效（见上）
DEFAULT_ADMIN_PASSWORD = "admin123"


def verify_admin_login(
    username: str,
    password: str,
    *,
    configured_username: str = "",
    configured_password: str = "",
    debug: bool = True,
) -> dict:
    """校验管理员登录，返回 {ok, must_change_password, status_code, error}。"""
    configured_password = configured_password or ""
    if not configured_password and not debug:
        return {
            "ok": False,
            "must_change_password": True,
            "status_code": 503,
            "error": "管理后台未配置 ADMIN_PASSWORD，生产模式下已拒绝使用"
                     "默认口令登录；请在 .env 中设置强口令后重启服务",
        }

    expected_user = (configured_username or "").strip() or DEFAULT_ADMIN_USERNAME
    expected_pass = configured_password or DEFAULT_ADMIN_PASSWORD
    using_default = not configured_password

    user_ok = secrets.compare_digest(
        (username or "").encode("utf-8"), expected_user.encode("utf-8"))
    pass_ok = secrets.compare_digest(
        (password or "").encode("utf-8"), expected_pass.encode("utf-8"))
    if not (user_ok and pass_ok):
        return {
            "ok": False,
            "must_change_password": using_default,
            "status_code": 401,
            "error": "账号或密码错误",
        }
    return {
        "ok": True,
        "must_change_password": using_default,
        "status_code": 200,
        "error": "",
    }


def extract_bearer_token(authorization: str | None) -> str:
    """从 Authorization 头提取 Bearer token，格式不对返回空串。"""
    if not authorization:
        return ""
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return ""
    return parts[1].strip()


def is_authorized(authorization: str | None, valid_tokens) -> bool:
    """请求是否携带有效管理员 token（登录后签发、存内存集合）。"""
    token = extract_bearer_token(authorization)
    return bool(token) and token in valid_tokens
