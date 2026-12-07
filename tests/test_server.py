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
    observe_mode = False
    illegal_tool = False
    plan_invalid = False
    plan_variant = "canary"
    block_event = None
    entered_event = None

    def _plan_content(self, prompt):
        marker = "输入 JSON："
        index = prompt.find(marker)
        data = json.loads(prompt[index + len(marker):].strip())
        deps = [item["name"] for item in data["project"].get("dependencies", [])]
        variant = type(self).plan_variant
        decision = "go" if variant == "go" else "canary"
        steps = [
            f"{variant} 步骤一：冻结窗口并记录锁文件与快照",
            f"{variant} 步骤二：按依赖分组运行契约测试",
            f"{variant} 步骤三：提交单组迁移补丁并双版本回归",
            f"{variant} 步骤四：灰度 5% 观察错误率与延迟",
            f"{variant} 步骤五：达到阈值立即回滚并保留证据",
        ]
        tasks = [
            {"phase": "freeze", "title": f"{variant} 冻结版本与锁文件"},
            {"phase": "compat", "title": f"{variant} 建立契约回归用例"},
            {"phase": "migrate", "title": f"{variant} 提交迁移补丁"},
            {"phase": "verify", "title": f"{variant} 双版本回归"},
            {"phase": "rollout", "title": f"{variant} 灰度观察"},
            {"phase": "rollback", "title": f"{variant} 回滚脚本"},
        ]
        compatibility = [
            {
                "dependency": name,
                "verdict": "needs_check",
                "rationale": f"{variant} 判断：{name} 需先补契约测试再放量",
            }
            for name in deps
        ]
        return json.dumps(
            {
                "summary": f"{variant} 模型计划：先验证再灰度，保留回滚。",
                "decision": decision,
                "rationale": f"{variant} 依据：主版本与破坏性标记需要先验证，再决定放量范围。",
                "steps": steps,
                "tasks": tasks,
                "compatibility": compatibility,
            },
            ensure_ascii=False,
        )

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        request = json.loads(raw)
        type(self).calls.append(request)
        type(self).auth_headers.append(self.headers.get("Authorization", ""))
        if type(self).entered_event is not None:
            type(self).entered_event.set()
        if type(self).block_event is not None:
            type(self).block_event.wait(5)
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
        prompt = "\n".join(str(message.get("content", "")) for message in request.get("messages", []))
        if '"capability": "plan"' in prompt:
            if type(self).plan_invalid:
                content = json.dumps(
                    {
                        "summary": "坏计划",
                        "decision": "auto",
                        "rationale": "太短",
                        "steps": [],
                        "tasks": [],
                        "compatibility": [],
                    },
                    ensure_ascii=False,
                )
            else:
                content = self._plan_content(prompt)
        elif type(self).observe_mode:
            if type(self).illegal_tool:
                content = json.dumps(
                    {"tool": "run_shell", "arguments": {"cmd": "rm -rf /"}, "decision": "越权"},
                    ensure_ascii=False,
                )
            elif '"step": 1, "max_steps": 3' in prompt:
                content = json.dumps(
                    {
                        "tool": "read_validation_output",
                        "arguments": {},
                        "decision": "先读取实际输出",
                        "reason": "需要真实 PASS/FAIL",
                    },
                    ensure_ascii=False,
                )
            elif '"step": 3, "max_steps": 3' in prompt:
                content = json.dumps(
                    {
                        "tool": "finish",
                        "arguments": {},
                        "decision": "已取得实际观察，结束",
                        "reason": "工具返回足够",
                    },
                    ensure_ascii=False,
                )
            elif '"status": "pass"' in prompt:
                content = json.dumps(
                    {
                        "tool": "read_plan",
                        "arguments": {},
                        "decision": "通过，读取计划并建议灰度",
                        "reason": "实际观察 pass",
                    },
                    ensure_ascii=False,
                )
            elif '"status": "fail"' in prompt:
                content = json.dumps(
                    {
                        "tool": "read_dependencies",
                        "arguments": {},
                        "decision": "失败，读取依赖先修复",
                        "reason": "实际观察 fail",
                    },
                    ensure_ascii=False,
                )
            else:
                content = json.dumps(
                    {
                        "tool": "finish",
                        "arguments": {},
                        "decision": "证据不足，结束",
                        "reason": "没有实际观察",
                    },
                    ensure_ascii=False,
                )
        else:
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
        ModelHandler.observe_mode = False
        ModelHandler.illegal_tool = False
        ModelHandler.plan_invalid = False
        ModelHandler.plan_variant = "canary"
        ModelHandler.block_event = None
        ModelHandler.entered_event = None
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

    def _create_project(self, seed_plan=True):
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
        if seed_plan:
            # Fixture plan for capabilities that are not about plan creation;
            # plan-generation tests exercise the real model-owned entry.
            project_id = location.rsplit("/", 1)[1]
            project = server.STORE.get_project(project_id)
            server.STORE.save_plan(project_id, server.domain.build_plan(project))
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

    def _confirm_observe_steps(self, project_path, pending_id):
        """Confirm each actual step and prove the sent messages equal its preview."""
        for expected_step in (1, 2, 3):
            pending = server.STORE.get_pending(pending_id)
            self.assertIsNotNone(pending)
            self.assertEqual(pending["status"], "pending")
            self.assertEqual(pending["observe_step"], expected_step)
            self.assertEqual(pending["preview"], server.ai.preview_messages(pending["messages"]))
            before = len(ModelHandler.calls)
            status, _, location = self.request(
                "POST", f"{project_path}/runs/{pending_id}/confirm"
            )
            self.assertEqual(status, 303)
            self.assertEqual(len(ModelHandler.calls), before + 1)
            self.assertEqual(ModelHandler.calls[before]["messages"], pending["messages"])
            if "?pending=" not in location:
                return location
        self.fail("模型工具循环超过三个已确认步骤")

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
        project_id = project_path.rsplit("/", 1)[1]
        status, page, _ = self.request("GET", project_path)
        self.assertEqual(status, 200)
        self.assertIn("billing-api", page)
        self.assertIn("生成迁移计划", page)

        # 未配置模型：正式计划不会由规则生成，也不写任何 AI 运行记录。
        status, _, location = self.request("POST", f"{project_path}/plan")
        self.assertEqual(status, 303)
        self.assertIn("model=missing", location)
        self.assertIsNone(server.STORE.latest_plan(project_id))
        status, page, _ = self.request("GET", location)
        self.assertIn("模型任务不可用", page)
        self.assertIn("还没有模型迁移计划", page)

        # 配置模型后，计划走真实入口：预览 -> 确认 -> 校验 -> 保存正式计划。
        self.assertEqual(self._configure_byok(daily=6)[0], 303)
        status, _, location = self.request("POST", f"{project_path}/plan")
        self.assertEqual(status, 303)
        self.assertIn("?pending=", location)
        self.assertEqual(ModelHandler.calls, [])
        status, page, _ = self.request("GET", location)
        self.assertIn("模型发送确认", page)
        self.assertIn("计划生成请求", page)
        pending_id = location.split("?pending=")[1]
        status, _, location = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 303)
        self.assertIn("run=", location)
        status, page, _ = self.request("GET", project_path)
        self.assertIn("迁移计划", page)
        self.assertIn("迁移任务板", page)
        self.assertIn("BYOK 模型生成", page)
        plan = server.STORE.latest_plan(project_id)
        self.assertEqual(plan["version"], 1)
        self.assertEqual(plan["data"]["meta"]["provider"], "byok")
        self.assertEqual(plan["data"]["meta"]["model"], "synthetic-model")
        self.assertTrue(plan["data"]["meta"]["model_driven"])

        # 显式“本地演示”只产出标注过的预览，不写计划、不冒充 AI 结果。
        status, _, _ = self.request(
            "POST",
            "/settings",
            {"provider_mode": "local-simulation", "timeout_seconds": "20", "max_output_tokens": "600", "daily_run_limit": "20"},
        )
        self.assertEqual(status, 303)
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        self.assertIn("demo=1", location)
        status, page, _ = self.request("GET", project_path)
        self.assertIn("本地演示", page)
        self.assertIn("升级判断", page)
        runs = server.STORE.list_ai_runs(project_id)
        self.assertEqual(runs[0]["provider"], "local-demo")
        self.assertFalse(runs[0]["output"]["model_driven"])

        verification_before = server.STORE.latest_plan(project_id)["data"]["verification"]
        status, _, _ = self.request("POST", f"{project_path}/observe", {"output": "PASS contract\nFAIL serializer"})
        self.assertEqual(status, 303)
        verification_after = server.STORE.latest_plan(project_id)["data"]["verification"]
        self.assertEqual(verification_before, verification_after)

        status, payload, _ = self.request("GET", f"{project_path}/export")
        self.assertEqual(status, 200)
        self.assertIn('"product": "Upgrade Path"', payload)

    def test_capabilities_require_model_when_plan_exists(self):
        project_path = self._create_project(seed_plan=True)
        project_id = project_path.rsplit("/", 1)[1]
        for capability in ("judge", "explain", "generate"):
            status, _, location = self.request("POST", f"{project_path}/ai/{capability}")
            self.assertEqual(status, 303)
            self.assertIn("model=missing", location)
        status, _, location = self.request("POST", f"{project_path}/observe", {"output": "PASS contract"})
        self.assertEqual(status, 303)
        self.assertIn("model=missing", location)
        self.assertEqual(ModelHandler.calls, [])
        self.assertEqual(server.STORE.list_ai_runs(project_id), [])

    def _generate_model_plan(self, project_path):
        status, _, location = self.request("POST", f"{project_path}/plan")
        self.assertEqual(status, 303)
        self.assertIn("?pending=", location)
        pending_id = location.split("?pending=")[1]
        status, _, done = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 303)
        self.assertIn("run=", done)
        return pending_id, done

    def test_plan_generation_is_model_driven_and_version_bound(self):
        self.assertEqual(self._configure_byok(daily=6)[0], 303)
        project_path = self._create_project(seed_plan=False)
        project_id = project_path.rsplit("/", 1)[1]
        status, page, _ = self.request("GET", project_path)
        self.assertIn("还没有模型迁移计划", page)
        self.assertIn("生成迁移计划（需模型）", page)

        status, _, location = self.request("POST", f"{project_path}/plan")
        self.assertEqual(status, 303)
        self.assertIn("?pending=", location)
        pending_id = location.split("?pending=")[1]
        pending = server.STORE.get_pending(pending_id)
        self.assertEqual(pending["capability"], "plan")
        self.assertEqual(ModelHandler.calls, [])
        request_digest = pending["request"]["content_digest"]
        status, page, _ = self.request("GET", location)
        self.assertIn("计划生成授权", page)
        self.assertIn("计划生成请求", page)

        status, _, done = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 303)
        self.assertIn("run=", done)
        self.assertEqual(len(ModelHandler.calls), 1)
        self.assertEqual(ModelHandler.calls[0]["messages"], pending["messages"])

        plan = server.STORE.latest_plan(project_id)
        self.assertEqual(plan["version"], 1)
        self.assertEqual(plan["decision"], "canary")
        meta = plan["data"]["meta"]
        self.assertEqual(meta["provider"], "byok")
        self.assertEqual(meta["model"], "synthetic-model")
        self.assertTrue(meta["model_driven"])
        self.assertEqual(meta["request_digest"], request_digest)
        self.assertEqual(len(meta["output_digest"]), 64)
        self.assertEqual(meta["project_digest"], server.STORE.get_pending(pending_id)["project_digest"])
        self.assertEqual(plan["data"]["rule_decision"], "block")
        self.assertTrue(plan["data"]["model_override"])
        self.assertGreaterEqual(len(plan["data"]["tasks"]), 4)
        self.assertEqual(
            {item["dependency"] for item in plan["data"]["compatibility"]},
            {"sqlalchemy"},
        )

        runs = server.STORE.list_ai_runs(project_id)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["capability"], "plan")
        self.assertEqual(runs[0]["provider"], "byok")
        self.assertTrue(runs[0]["output"]["model_driven"])

        status, page, _ = self.request("GET", project_path)
        self.assertIn("BYOK 模型生成", page)
        self.assertIn("兼容性判断", page)
        status, raw, _ = self.request("GET", f"{project_path}/export")
        exported = json.loads(raw)
        self.assertEqual(exported["plan"]["data"]["meta"]["provider"], "byok")
        self.assertEqual(exported["plan"]["data"]["meta"]["request_digest"], request_digest)
        self.assertTrue(any(run["capability"] == "plan" for run in exported["ai_runs"]))

    def test_two_valid_plan_outputs_produce_different_plans(self):
        self.assertEqual(self._configure_byok(daily=8)[0], 303)
        project_path = self._create_project(seed_plan=False)
        project_id = project_path.rsplit("/", 1)[1]
        self._generate_model_plan(project_path)
        first = server.STORE.latest_plan(project_id)
        first_steps = list(first["data"]["steps"])

        ModelHandler.plan_variant = "go"
        self._generate_model_plan(project_path)
        second = server.STORE.latest_plan(project_id)
        self.assertEqual(second["version"], 2)
        self.assertNotEqual(first["decision"], second["decision"])
        self.assertEqual(second["decision"], "go")
        self.assertNotEqual(first_steps, second["data"]["steps"])
        self.assertEqual(len(server.STORE.list_ai_runs(project_id)), 2)

    def test_invalid_plan_output_is_rejected_and_retry_succeeds(self):
        self.assertEqual(self._configure_byok(daily=6)[0], 303)
        project_path = self._create_project(seed_plan=False)
        project_id = project_path.rsplit("/", 1)[1]
        ModelHandler.plan_invalid = True
        status, _, location = self.request("POST", f"{project_path}/plan")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        status, _, done = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 303)
        self.assertIn(f"run={pending_id}", done)
        status, page, _ = self.request("GET", done)
        self.assertIn("模型计划未通过校验", page)
        self.assertIsNone(server.STORE.latest_plan(project_id))
        self.assertEqual(server.STORE.list_ai_runs(project_id), [])

        ModelHandler.plan_invalid = False
        self._generate_model_plan(project_path)
        plan = server.STORE.latest_plan(project_id)
        self.assertIsNotNone(plan)
        self.assertEqual(plan["version"], 1)

    def test_plan_call_failure_is_not_packaged_as_plan_and_draft_is_labelled(self):
        self.assertEqual(self._configure_byok(daily=6)[0], 303)
        project_path = self._create_project(seed_plan=False)
        project_id = project_path.rsplit("/", 1)[1]
        ModelHandler.fail = True
        status, _, location = self.request("POST", f"{project_path}/plan")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        status, _, done = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 303)
        status, page, _ = self.request("GET", done)
        self.assertIn("计划生成失败", page)
        self.assertIn("改用本地规则草稿", page)
        self.assertIsNone(server.STORE.latest_plan(project_id))
        self.assertEqual(server.STORE.list_ai_runs(project_id), [])

        status, _, _ = self.request("POST", f"{project_path}/runs/{pending_id}/fallback")
        self.assertEqual(status, 303)
        status, page, _ = self.request("GET", project_path)
        self.assertIn("迁移计划草稿", page)
        self.assertIn("本地辅助草稿", page)
        self.assertIsNone(server.STORE.latest_plan(project_id))
        runs = server.STORE.list_ai_runs(project_id)
        self.assertEqual(runs[0]["provider"], "local-draft")
        self.assertEqual(runs[0]["capability"], "plan")
        self.assertTrue(runs[0]["output"]["draft"])

    def test_plan_project_change_after_preview_is_refused(self):
        self.assertEqual(self._configure_byok(daily=6)[0], 303)
        project_path = self._create_project(seed_plan=False)
        project_id = project_path.rsplit("/", 1)[1]
        status, _, location = self.request("POST", f"{project_path}/plan")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        project = server.STORE.get_project(project_id)
        project["notes"] = "预览后修改的项目备注"
        server.STORE.update_project(project_id, project)
        status, page, _ = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 400)
        self.assertIn("项目已更新", page)
        self.assertEqual(ModelHandler.calls, [])
        self.assertIsNone(server.STORE.latest_plan(project_id))

    def test_health_settings_and_help_pages(self):
        status, payload, _ = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertIn('"ok": true', payload)
        status, page, _ = self.request("GET", "/settings")
        self.assertEqual(status, 200)
        self.assertIn("模型任务不可用", page)
        self.assertIn("BYOK 真实模型", page)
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

    def test_untrusted_pending_is_expired_before_any_request_and_repreview_works(self):
        self.assertEqual(self._configure_byok(daily=2)[0], 303)
        project_path = self._create_project()
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]

        # Simulate a migrated row with an empty project snapshot.  The confirm
        # path must expire it without spending a remote attempt.
        with sqlite3.connect(server.STORE.path) as conn:
            conn.execute(
                "UPDATE pending_runs SET project_snapshot='{}', project_digest='' WHERE id=?",
                (pending_id,),
            )
        status, page, _ = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 400)
        self.assertIn("可信项目快照", page)
        self.assertEqual(ModelHandler.calls, [])
        self.assertEqual(server.STORE.remote_attempts_today(), 0)
        self.assertEqual(server.STORE.get_pending(pending_id)["status"], "expired")

        # A fresh preview creates a trusted row and can be confirmed exactly once.
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        new_pending_id = location.split("?pending=")[1]
        self.assertEqual(server.STORE.get_pending(new_pending_id)["preview_schema"], 1)
        status, _, _ = self.request(
            "POST", f"{project_path}/runs/{new_pending_id}/confirm"
        )
        self.assertEqual(status, 303)
        self.assertEqual(len(ModelHandler.calls), 1)

    def test_untrusted_observe_step_is_expired_before_any_request(self):
        self.assertEqual(self._configure_byok(daily=2)[0], 303)
        project_path = self._create_project()
        status, _, location = self.request(
            "POST", f"{project_path}/observe", {"output": "PASS test_contract"}
        )
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        with sqlite3.connect(server.STORE.path) as conn:
            raw = conn.execute(
                "SELECT request_json FROM pending_runs WHERE id=?", (pending_id,)
            ).fetchone()[0]
            request = json.loads(raw)
            request.pop("observe_step", None)
            request.pop("max_model_steps", None)
            conn.execute(
                "UPDATE pending_runs SET request_json=? WHERE id=?",
                (json.dumps(request, ensure_ascii=False), pending_id),
            )
        status, page, _ = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 400)
        self.assertIn("逐步观察", page)
        self.assertEqual(ModelHandler.calls, [])
        self.assertEqual(server.STORE.remote_attempts_today(), 0)
        self.assertEqual(server.STORE.get_pending(pending_id)["status"], "expired")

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

    def test_failed_byok_send_still_consumes_budget(self):
        self.assertEqual(self._configure_byok(daily=1)[0], 303)
        project_path = self._create_project()
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        ModelHandler.fail = True
        self.assertEqual(self.request("POST", f"{project_path}/runs/{pending_id}/confirm")[0], 303)
        self.assertEqual(len(ModelHandler.calls), 1)
        status, page, _ = self.request("POST", f"{project_path}/ai/explain")
        self.assertEqual(status, 400)
        self.assertIn("预算已用完", page)

    def test_concurrent_confirmations_cannot_exceed_daily_budget(self):
        self.assertEqual(self._configure_byok(daily=1)[0], 303)
        project_path = self._create_project()
        status, _, first = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        status, _, second = self.request("POST", f"{project_path}/ai/explain")
        self.assertEqual(status, 303)
        first_id = first.split("?pending=")[1]
        second_id = second.split("?pending=")[1]
        ModelHandler.block_event = threading.Event()
        ModelHandler.entered_event = threading.Event()
        results: dict[str, tuple] = {}

        def confirm(key: str, pending_id: str):
            results[key] = self.request(
                "POST", f"{project_path}/runs/{pending_id}/confirm"
            )

        threads = [
            threading.Thread(target=confirm, args=("judge", first_id)),
            threading.Thread(target=confirm, args=("explain", second_id)),
        ]
        for thread in threads:
            thread.start()
        self.assertTrue(ModelHandler.entered_event.wait(2))
        time.sleep(0.2)
        ModelHandler.block_event.set()
        for thread in threads:
            thread.join(timeout=5)
        self.assertEqual(len(ModelHandler.calls), 1)
        statuses = sorted(value[0] for value in results.values())
        self.assertEqual(statuses, [303, 400])
        self.assertEqual(server.STORE.remote_attempts_today(), 1)

    def test_long_tail_is_visible_and_exactly_sent(self):
        ModelHandler.observe_mode = True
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
        self.assertIn("查看当前步骤完整发送内容", page)
        self.assertIn("SHA-256", page)
        self.assertEqual(ModelHandler.calls, [])

        sent = "\n".join(message["content"] for message in server.STORE.get_pending(pending_id)["messages"])
        self.assertIn(tail, sent)
        location = self._confirm_observe_steps(project_path, pending_id)
        self.assertEqual(len(ModelHandler.calls), 3)
        status, page, _ = self.request("GET", location)
        self.assertEqual(status, 200)
        self.assertIn("查看工具轨迹", page)
        self.assertIn("read_validation_output", page)
        self.assertIn("决策", page)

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

    def test_preview_plan_change_is_refused_before_request(self):
        self.assertEqual(self._configure_byok(daily=4)[0], 303)
        project_path = self._create_project()
        project_id = project_path.rsplit("/", 1)[1]
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        plan = server.STORE.latest_plan(project_id)
        server.STORE.update_plan(plan["id"], server.domain.toggle_task(plan["data"], 0))
        status, page, _ = self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(status, 400)
        self.assertIn("计划已更新", page)
        self.assertEqual(ModelHandler.calls, [])

    def test_inflight_plan_change_is_refused_and_preserved(self):
        self.assertEqual(self._configure_byok(daily=4)[0], 303)
        project_path = self._create_project()
        project_id = project_path.rsplit("/", 1)[1]
        status, _, location = self.request("POST", f"{project_path}/ai/judge")
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        ModelHandler.block_event = threading.Event()
        ModelHandler.entered_event = threading.Event()
        result = {}

        def confirm():
            result["response"] = self.request(
                "POST", f"{project_path}/runs/{pending_id}/confirm"
            )

        thread = threading.Thread(target=confirm)
        thread.start()
        self.assertTrue(ModelHandler.entered_event.wait(2))
        plan = server.STORE.latest_plan(project_id)
        server.STORE.update_plan(plan["id"], server.domain.toggle_task(plan["data"], 1))
        ModelHandler.block_event.set()
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        status, _, redirect = result["response"]
        self.assertEqual(status, 303)
        status, page, _ = self.request("GET", redirect)
        self.assertEqual(status, 200)
        self.assertIn("计划已更新", page)
        self.assertEqual(server.STORE.list_ai_runs(project_id), [])
        current = server.STORE.latest_plan(project_id)
        self.assertEqual(current["version"], 2)
        self.assertEqual(current["data"]["tasks"][1]["status"], "done")

    def test_observe_model_drives_different_next_tools(self):
        ModelHandler.observe_mode = True
        self.assertEqual(self._configure_byok(daily=10)[0], 303)
        project_path = self._create_project()
        project_id = project_path.rsplit("/", 1)[1]

        status, _, location = self.request(
            "POST", f"{project_path}/observe", {"output": "PASS test_contract\nPASS test_rollback"}
        )
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        final_location = self._confirm_observe_steps(project_path, pending_id)
        self.assertIn("?run=", final_location)
        runs = server.STORE.list_ai_runs(project_id)
        self.assertEqual(len(runs), 1)
        pass_trace = runs[0]["output"]["trace"]
        self.assertTrue(runs[0]["output"]["model_driven"])
        self.assertEqual(
            [step["tool"] for step in pass_trace],
            ["read_validation_output", "read_plan", "finish"],
        )

        status, _, location = self.request(
            "POST", f"{project_path}/observe", {"output": "PASS test_contract\nFAIL test_serializer"}
        )
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        self._confirm_observe_steps(project_path, pending_id)
        fail_trace = server.STORE.list_ai_runs(project_id)[0]["output"]["trace"]
        self.assertEqual(
            [step["tool"] for step in fail_trace],
            ["read_validation_output", "read_dependencies", "finish"],
        )

    def test_observe_requires_new_confirmation_after_tool_return(self):
        ModelHandler.observe_mode = True
        self.assertEqual(self._configure_byok(daily=4)[0], 303)
        project_path = self._create_project()
        status, _, location = self.request(
            "POST", f"{project_path}/observe", {"output": "PASS test_contract"}
        )
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        first = server.STORE.get_pending(pending_id)
        self.assertEqual(first["observe_step"], 1)
        self.assertEqual(ModelHandler.calls, [])

        status, _, location = self.request(
            "POST", f"{project_path}/runs/{pending_id}/confirm"
        )
        self.assertEqual(status, 303)
        self.assertIn("?pending=", location)
        self.assertEqual(len(ModelHandler.calls), 1)
        second = server.STORE.get_pending(pending_id)
        self.assertEqual(second["status"], "pending")
        self.assertEqual(second["observe_step"], 2)
        self.assertNotEqual(second["preview"], first["preview"])
        self.assertIn("read_validation_output", second["preview"])
        self.assertEqual(ModelHandler.calls[0]["messages"], first["messages"])

        status, page, _ = self.request(
            "POST", f"{project_path}/runs/{pending_id}/cancel"
        )
        self.assertEqual(status, 303)
        status, page, _ = self.request(
            "POST", f"{project_path}/runs/{pending_id}/confirm"
        )
        self.assertEqual(status, 400)
        self.assertIn("cancelled", page)
        self.assertEqual(len(ModelHandler.calls), 1)

    def test_sensitive_tool_return_is_in_next_preview_before_send(self):
        ModelHandler.observe_mode = True
        self.assertEqual(self._configure_byok(daily=4)[0], 303)
        project_path = self._create_project()
        status, _, location = self.request(
            "POST",
            f"{project_path}/observe",
            {"output": "PASS test_contract\nFAIL test_serializer"},
        )
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(len(ModelHandler.calls), 1)
        second = server.STORE.get_pending(pending_id)
        self.assertIn('"tool": "read_validation_output"', second["preview"])
        self.assertNotIn('"tool": "read_dependencies"', second["preview"])

        self.request("POST", f"{project_path}/runs/{pending_id}/confirm")
        self.assertEqual(len(ModelHandler.calls), 2)
        third = server.STORE.get_pending(pending_id)
        self.assertEqual(third["observe_step"], 3)
        self.assertIn('"tool": "read_dependencies"', third["preview"])
        self.assertEqual(ModelHandler.calls[1]["messages"], second["messages"])

    def test_project_change_after_preview_is_refused(self):
        ModelHandler.observe_mode = True
        self.assertEqual(self._configure_byok(daily=4)[0], 303)
        project_path = self._create_project()
        project_id = project_path.rsplit("/", 1)[1]
        status, _, location = self.request(
            "POST", f"{project_path}/observe", {"output": "PASS test_contract"}
        )
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        project = server.STORE.get_project(project_id)
        project["notes"] = "preview 后修改的项目备注"
        server.STORE.update_project(project_id, project)
        status, page, _ = self.request(
            "POST", f"{project_path}/runs/{pending_id}/confirm"
        )
        self.assertEqual(status, 400)
        self.assertIn("项目已更新", page)
        self.assertEqual(ModelHandler.calls, [])

    def test_observe_rejects_unregistered_tool(self):
        ModelHandler.observe_mode = True
        ModelHandler.illegal_tool = True
        self.assertEqual(self._configure_byok(daily=4)[0], 303)
        project_path = self._create_project()
        project_id = project_path.rsplit("/", 1)[1]
        status, _, location = self.request(
            "POST", f"{project_path}/observe", {"output": "PASS test_contract"}
        )
        self.assertEqual(status, 303)
        pending_id = location.split("?pending=")[1]
        status, _, redirect = self.request(
            "POST", f"{project_path}/runs/{pending_id}/confirm"
        )
        self.assertEqual(status, 303)
        status, page, _ = self.request("GET", redirect)
        self.assertEqual(status, 200)
        self.assertIn("未登记工具", page)
        self.assertEqual(server.STORE.list_ai_runs(project_id), [])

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
        self.assertIn("改用本地辅助草稿", page)

        status, _, _ = self.request("POST", f"{project_path}/runs/{pending_id}/fallback")
        self.assertEqual(status, 303)
        status, page, _ = self.request("GET", project_path)
        self.assertEqual(status, 200)
        self.assertIn("本地辅助草稿", page)
        self.assertIn("升级判断", page)


if __name__ == "__main__":
    unittest.main()
