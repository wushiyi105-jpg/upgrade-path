import http.client
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode

from app import server
from app.store import Store


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        server.STORE = Store(Path(self.tmp.name) / "app.db")
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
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
        self.assertIn("本地模拟", page)
        status, page, _ = self.request("GET", "/help")
        self.assertEqual(status, 200)
        self.assertIn("明确边界", page)


if __name__ == "__main__":
    unittest.main()
