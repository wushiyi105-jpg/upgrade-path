import http.client
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlencode

from app import server
from app.store import Store


class ModelHandler(BaseHTTPRequestHandler):
    calls: ClassVar[list] = []
    auth_headers: ClassVar[list] = []
    slow = False
    fail = False

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        type(self).calls.append(json.loads(raw))
        type(self).auth_headers.append(self.headers.get("Authorization", ""))
        if type(self).slow:
            time.sleep(1.5)
        if type(self).fail:
            body = b'{"error":"synthetic upstream failure"}'
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except BrokenPipeError:
                pass
            return
        content = json.dumps(
            {
                "title": "模型判断",
                "summary": "这是合成端点返回的判断。",
                "bullets": ["风险来自主版本跳跃", "验证状态尚未通过"],
                "next_action": "先补兼容性验证",
            },
            ensure_ascii=False,
        )
        body = json.dumps(
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def log_message(self, fmt, *args):
        return


class ServerTest(unittest.TestCase):
    def setUp(self):
        ModelHandler.calls = []
        ModelHandler.auth_headers = []
        ModelHandler.slow = False
        ModelHandler.fail = False
        self.tmp = tempfile.TemporaryDirectory()
        server.STORE = Store(Path(self.tmp.name) / "app.db")
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]
        self.model_httpd = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
        self.model_thread = threading.Thread(target=self.model_httpd.serve_forever, daemon=True)
        self.model_thread.start()
        self.model_url = f"http://127.0.0.1:{self.model_httpd.server_address[1]}/v1"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.model_httpd.shutdown()
        self.model_httpd.server_close()
        self.model_thread.join(timeout=2)
        self.tmp.cleanup()

    def request(self, method, path, data=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        body = urlencode(data) if data is not None else None
        headers = {"Content-Type": "application/x-www-form-urlencoded"} if body else {}
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        payload = response.read().decode("utf-8")
        status = response.status
        location = response.getheader("Location")
        conn.close()
        return status, payload, location

    def _create_project(self):
        status, _, location = self.request(
            "POST",
            "/projects",
            {
                "name": "billing-api",
                "repo": "acme/billing",
                "package_manager": "pip",
                "current_version": "1.4.2",
                "target_version": "2.0.0",
                "notes": "季度升级",
                "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking",
            },
        )
        self.assertEqual(status, 303)
        self.assertEqual(self.request("POST", f"{location}/plan")[0], 303)
        return location

    def _configure_byok(self, daily=2, timeout=2, base_url=None, key="sk-test-secret-1234", model_name="synthetic-model"):
        return self.request(
            "POST",
            "/settings",
            {
                "provider_mode": "byok",
                "base_url": base_url or self.model_url,
                "model_name": model_name,
                "api_key": key,
                "timeout_seconds": str(timeout),
                "max_output_tokens": "256",
                "daily_run_limit": str(daily),
                "note": "synthetic test",
            },
        )

    def test_full_product_flow(self):
        status, page, _ = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("项目台", page)

        status, _, location = self.request(
            "POST",
            "/projects",
            {
                "name": "billing-api",
                "repo": "acme/billing",
                "package_manager": "pip",
                "current_version": "1.4.2",
                "target_version": "2.0.0",
                "notes": "季度升级",
                "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking",
            },
        )
        self.assertEqual(status, 303)
        project_path = location
        status, page, _ = self.request("GET", project_path)
        self.assertEqual(status, 200)
        self.assertIn("billing-api", page)
        self.assertIn("生成迁移计划", page)

        status, _, _ = self.request("POST", f"{project_path}/plan")
        self.assertEqual(status, 303)
        status, page, _ = self.request("GET", project_path)
        self.assertIn("迁移计划", page)
        self.assertIn("迁移任务板", page)

        status, _, _ = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        status, page, _ = self.request("GET", project_path)
        self.assertIn("升级判断", page)
        self.assertIn("本地模拟", page)

        status, _, _ = self.request("POST", f"{project_path}/observe", {"output": "PASS contract\nFAIL serializer"})
        self.assertEqual(status, 303)
        status, page, _ = self.request("GET", project_path)
        self.assertIn("工具观察", page)
        self.assertIn("fail", page)

        status, payload, _ = self.request("GET", f"{project_path}/export")
        self.assertEqual(status, 200)
        self.assertIn('"product": "Upgrade Path"', payload)

    def test_health_and_help(self):
        status, payload, _ = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertIn('"ok": true', payload)
        status, page, _ = self.request("GET", "/settings")
        self.assertEqual(status, 200)
        self.assertIn("本地确定性模拟", page)
        status, page, _ = self.request("GET", "/help")
        self.assertEqual(status, 200)
        self.assertIn("明确边界", page)

    def test_byok_key_is_encrypted_and_send_requires_confirmation(self):
        self.assertEqual(self._configure_byok(daily=2)[0], 303)
        with sqlite3.connect(server.STORE.path) as conn:
            ciphertext = conn.execute("SELECT value FROM settings WHERE key='api_key_enc'").fetchone()[0]
            raw_settings = "\n".join(row[0] for row in conn.execute("SELECT value FROM settings"))
        self.assertNotIn("sk-test-secret-1234", ciphertext)
        self.assertNotIn("sk-test-secret-1234", raw_settings)
        self.assertIn("••••1234", server.STORE.get_settings()["key_hint"])

        status, _, location = self.request("POST", "/settings/test")
        self.assertEqual(status, 303)
        self.assertIn("test=ok", location)
        status, page, _ = self.request("GET", location)
        self.assertEqual(status, 200)
        self.assertIn("连接成功", page)
        self.assertEqual(len(ModelHandler.calls), 1)
        ModelHandler.calls = []
        ModelHandler.auth_headers = []

        project_path = self._create_project()
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        self.assertIn("?pending=", location)
        self.assertEqual(ModelHandler.calls, [])

        status, page, _ = self.request("GET", location)
        self.assertEqual(status, 200)
        self.assertIn("模型发送确认", page)
        self.assertIn("确认发送到 synthetic-model", page)
        self.assertNotIn("sk-test-secret-1234", page)

        status, _, _ = self.request("POST", f"{location.split('?pending=')[0]}/runs/{location.split('?pending=')[1]}/confirm")
        self.assertEqual(status, 303)
        self.assertEqual(len(ModelHandler.calls), 1)
        self.assertEqual(ModelHandler.auth_headers[0], "Bearer sk-test-secret-1234")
        self.assertEqual(ModelHandler.calls[0]["max_tokens"], 256)
        self.assertEqual(ModelHandler.calls[0]["model"], "synthetic-model")

        status, page, _ = self.request("GET", project_path)
        self.assertEqual(status, 200)
        self.assertIn("BYOK 模型", page)
        self.assertIn("模型判断", page)

    def test_cancel_and_key_change_bind_preview(self):
        self.assertEqual(self._configure_byok(daily=4)[0], 303)
        project_path = self._create_project()

        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        pending_id = location.split("?pending=")[1]
        status, _, _ = self.request("POST", f"{project_path}/runs/{pending_id}/cancel")
        self.assertEqual(status, 303)
        self.assertEqual(ModelHandler.calls, [])
        status, page, _ = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 400)
        self.assertIn("cancelled", page)

        status, _, location = self.request("POST", f"{project_path}/ai/explain")
        pending_id = location.split("?pending=")[1]
        self.assertEqual(
            self._configure_byok(daily=4, key="sk-changed-secret-9999")[0],
            303,
        )
        status, page, _ = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 400)
        self.assertIn("Key 已变更", page)
        self.assertEqual(ModelHandler.calls, [])

    def test_daily_budget_is_enforced_before_preview(self):
        self.assertEqual(self._configure_byok(daily=1)[0], 303)
        project_path = self._create_project()
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        self.assertEqual(self.request("POST", f"{project_path}/runs/{pending_id}/confirm")[0], 303)
        self.assertEqual(len(ModelHandler.calls), 1)
        status, page, _ = self.request("POST", f"{project_path}/ai/explain")
        self.assertEqual(status, 400)
        self.assertIn("预算已用完", page)

    def test_long_tail_is_visible_and_exactly_sent(self):
        self.assertEqual(self._configure_byok(daily=4)[0], 303)
        project_path = self._create_project()
        tail = "TAIL-MARKER-" + "z" * 120
        output = "PASS contract\n" + ("x" * 3000) + "\n" + tail
        status, _, location = self.request("POST", f"{project_path}/observe", {"output": output})
        self.assertEqual(status, 303)
        self.assertIn("?pending=", location)
        pending_id = location.split("?pending=")[1]
        status, page, _ = self.request("GET", location)
        self.assertEqual(status, 200)
        self.assertIn(tail, page)
        self.assertIn("查看完整发送内容", page)
        self.assertIn("SHA-256", page)
        self.assertEqual(ModelHandler.calls, [])

        status, _, location = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 303)
        self.assertEqual(len(ModelHandler.calls), 1)
        sent = "\n".join(message["content"] for message in ModelHandler.calls[0]["messages"])
        self.assertIn(tail, sent)
        status, page, _ = self.request("GET", location)
        self.assertEqual(status, 200)
        self.assertIn("查看工具轨迹", page)
        self.assertIn("read_validation_output", page)

    def test_config_change_after_preview_is_refused(self):
        self.assertEqual(self._configure_byok(daily=4)[0], 303)
        project_path = self._create_project()
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        self.assertEqual(self._configure_byok(daily=4, model_name="other-model")[0], 303)
        status, page, _ = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 400)
        self.assertIn("模型配置已更新", page)
        self.assertEqual(ModelHandler.calls, [])

    def test_timeout_failure_can_fall_back_locally(self):
        ModelHandler.slow = True
        self.assertEqual(self._configure_byok(daily=3, timeout=1)[0], 303)
        project_path = self._create_project()
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        status, _, location = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 303)
        self.assertIn(f"run={pending_id}", location)
        status, page, _ = self.request("GET", location)
        self.assertEqual(status, 200)
        self.assertIn("调用失败", page)
        self.assertIn("超时", page)
        self.assertIn("改用本地确定性能力", page)

        status, _, _ = self.request("POST", f"{project_path}/runs/{pending_id}/fallback")
        self.assertEqual(status, 303)
        status, page, _ = self.request("GET", project_path)
        self.assertEqual(status, 200)
        self.assertIn("本地回退", page)
        self.assertIn("升级判断", page)


if __name__ == "__main__":
    unittest.main()
