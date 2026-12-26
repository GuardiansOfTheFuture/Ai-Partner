"""管理后台鉴权业务流程测试（零第三方依赖、不联网、不连数据库）。

回归背景：_check 鉴权函数曾定义了却从未被接口调用，管理接口
裸奔；默认口令硬编码且登录页预填。这里锁住三件事：
  1. 口令走配置，生产模式未配置时拒绝默认口令；
  2. token 校验拒绝缺失/伪造 Authorization；
  3. admin.py 里除 /login 外每个路由都挂了 Depends(_check)
     （AST 静态检查，防止以后新增接口又漏挂鉴权）。

运行：python -m unittest tests.test_admin_auth -v
"""

import ast
import unittest
from pathlib import Path

from backend.utils.admin_auth import (
    DEFAULT_ADMIN_PASSWORD,
    extract_bearer_token,
    is_authorized,
    verify_admin_login,
)


class TestVerifyAdminLogin(unittest.TestCase):
    def test_configured_password_accepted_default_rejected(self):
        ok = verify_admin_login("admin", "s3cret-strong",
                                configured_password="s3cret-strong",
                                debug=False)
        self.assertTrue(ok["ok"])
        self.assertFalse(ok["must_change_password"])
        bad = verify_admin_login("admin", DEFAULT_ADMIN_PASSWORD,
                                 configured_password="s3cret-strong",
                                 debug=False)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["status_code"], 401)

    def test_debug_fallback_allows_default_but_flags_change(self):
        result = verify_admin_login("admin", DEFAULT_ADMIN_PASSWORD,
                                    debug=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["must_change_password"])

    def test_production_without_configured_password_refuses_login(self):
        result = verify_admin_login("admin", DEFAULT_ADMIN_PASSWORD,
                                    debug=False)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status_code"], 503)
        self.assertIn("ADMIN_PASSWORD", result["error"])

    def test_wrong_username_or_password_rejected(self):
        for user, pwd in (("root", "s3cret"), ("admin", "wrong"), ("", "")):
            result = verify_admin_login(user, pwd,
                                        configured_password="s3cret",
                                        debug=False)
            self.assertFalse(result["ok"], (user, pwd))

    def test_custom_admin_username(self):
        result = verify_admin_login("hao", "s3cret",
                                    configured_username="hao",
                                    configured_password="s3cret",
                                    debug=False)
        self.assertTrue(result["ok"])


class TestTokenCheck(unittest.TestCase):
    def test_extract_bearer_token(self):
        self.assertEqual(extract_bearer_token("Bearer abc123"), "abc123")
        self.assertEqual(extract_bearer_token("bearer abc123"), "abc123")
        for bad in (None, "", "abc123", "Bearer", "Basic abc123"):
            self.assertEqual(extract_bearer_token(bad), "", bad)

    def test_is_authorized(self):
        tokens = {"valid-token"}
        self.assertTrue(is_authorized("Bearer valid-token", tokens))
        self.assertFalse(is_authorized("Bearer forged", tokens))
        self.assertFalse(is_authorized(None, tokens))
        self.assertFalse(is_authorized("", tokens))


class TestAdminRoutesRequireAuth(unittest.TestCase):
    def test_every_admin_route_except_login_depends_on_check(self):
        source = (Path(__file__).resolve().parents[1]
                  / "backend" / "api" / "routes" / "admin.py")
        tree = ast.parse(source.read_text(encoding="utf-8"))
        checked = 0
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            routes = [d for d in node.decorator_list
                      if isinstance(d, ast.Call)
                      and isinstance(d.func, ast.Attribute)
                      and isinstance(d.func.value, ast.Name)
                      and d.func.value.id == "router"]
            if not routes or node.name == "login":
                continue
            defaults = list(node.args.defaults) + [
                d for d in node.args.kw_defaults if d is not None]
            wired = any(
                isinstance(d, ast.Call)
                and isinstance(d.func, ast.Name) and d.func.id == "Depends"
                and d.args and isinstance(d.args[0], ast.Name)
                and d.args[0].id == "_check"
                for d in defaults)
            self.assertTrue(
                wired, f"管理接口 {node.name} 未挂 Depends(_check)，存在裸奔风险")
            checked += 1
        # 仪表盘/文档×4/对话×2/用户×2/配置×2，共 11 个受保护接口
        self.assertGreaterEqual(checked, 11)


if __name__ == "__main__":
    unittest.main()
