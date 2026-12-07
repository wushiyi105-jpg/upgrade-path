"""CI evidence: the core migration plan is model-owned and validated.

Boots the real HTTP entry on an ephemeral port with a synthetic OpenAI-compatible
endpoint (no real key), then records:
  1. no configured model -> POST /plan returns ?model=missing and writes no plan/run;
  2. configured -> plan preview -> confirm -> model JSON validated + version-bound
     plan saved, exported with request/output/project digests;
  3. two different valid model outputs produce different saved plan decisions/steps;
  4. invalid model output is rejected, no plan is written, retry succeeds;
  5. upstream call failure writes no plan; the labelled rule draft fallback stays
     an ai_run only and never becomes the formal plan.

Writes artifacts/model-core/evidence.json and fails the job if an assertion breaks.
"""
from __future__ import annotations

import json
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

from app import domain, server
from app.store import Store

OUT = Path("artifacts/model-core")
SYNTHETIC_KEY = "sk-model-core-evidence-0001"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


class StubModel(BaseHTTPRequestHandler):
    calls: ClassVar[list[dict]] = []
    mode = "plan_canary"

    def _plan_payload(self, prompt: str) -> str:
        marker = "输入 JSON："
        index = prompt.find(marker)
        context = json.loads(prompt[index + len(marker):].strip())
        deps = [item["name"] for item in context["project"].get("dependencies", [])]
        mode = type(self).mode
        if mode == "plan_invalid":
            return json.dumps(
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
        decision = "go" if mode == "plan_go" else "canary"
        steps = [
            f"{mode} 步骤一：冻结发布窗口、锁文件与数据快照",
            f"{mode} 步骤二：按依赖分组执行契约测试",
            f"{mode} 步骤三：提交迁移补丁并双版本回归",
            f"{mode} 步骤四：灰度 5% 观察错误率与延迟",
            f"{mode} 步骤五：达到阈值回滚并保留失败证据",
        ]
        tasks = [
            {"phase": "freeze", "title": f"{mode} 冻结版本与锁文件"},
            {"phase": "compat", "title": f"{mode} 建立契约回归用例"},
            {"phase": "migrate", "title": f"{mode} 提交迁移补丁"},
            {"phase": "verify", "title": f"{mode} 双版本回归"},
            {"phase": "rollout", "title": f"{mode} 灰度观察错误率"},
            {"phase": "rollback", "title": f"{mode} 准备回滚脚本"},
        ]
        compatibility = [
            {
                "dependency": name,
                "verdict": "needs_check",
                "rationale": f"{mode} 判断：{name} 先补契约验证再放量",
            }
            for name in deps
        ]
        return json.dumps(
            {
                "summary": f"{mode} 模型计划：先验证后灰度，并保留回滚路径。",
                "decision": decision,
                "rationale": f"{mode} 依据：主版本与破坏性标记需先验证，再确定放量范围。",
                "steps": steps,
                "tasks": tasks,
                "compatibility": compatibility,
            },
            ensure_ascii=False,
        )

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        request = json.loads(self.rfile.read(length) or b"{}")
        type(self).calls.append(
            {
                "model": request.get("model"),
                "authorization": self.headers.get("Authorization", ""),
                "message_count": len(request.get("messages", [])),
            }
        )
        if type(self).mode == "fail":
            body = b'{"error":"synthetic upstream failure"}'
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        prompt = "\n".join(str(message.get("content", "")) for message in request.get("messages", []))
        if '"capability": "plan"' in prompt:
            content = self._plan_payload(prompt)
        else:
            content = json.dumps(
                {
                    "title": "模型判断",
                    "summary": "合成端点判断：主版本跳跃需要灰度，先补兼容性验证。",
                    "bullets": ["sqlalchemy 跨主版本", "验证状态 not_run", "建议 canary"],
                    "next_action": "补兼容性证据后灰度 5%",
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
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        return


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def call(url: str, data: dict | None = None) -> tuple[int, str, str]:
    body = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
    request = urllib.request.Request(url, data=body, method="POST" if data is not None else "GET")
    try:
        with OPENER.open(request, timeout=15) as response:
            return response.status, response.read().decode("utf-8"), response.headers.get("Location", "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8"), exc.headers.get("Location", "")


def _plan_summary(project_id: str) -> dict:
    plan = server.STORE.latest_plan(project_id)
    if not plan:
        return {"plan": None}
    return {
        "plan": {
            "version": plan["version"],
            "decision": plan["decision"],
            "rule_decision": plan["data"].get("rule_decision"),
            "model_override": plan["data"].get("model_override"),
            "score": plan["score"],
            "steps": plan["data"].get("steps", []),
            "tasks": len(plan["data"].get("tasks", [])),
            "compatibility": plan["data"].get("compatibility", []),
            "meta": plan["data"].get("meta", {}),
        }
    }


def _generate_plan(base: str, project_path: str, expect_success: bool = True) -> tuple[str, str]:
    status, _, location = call(f"{base}{project_path}/plan", {})
    _require(status == 303 and "?pending=" in location, f"计划预览未创建: {status} {location}")
    pending_id = location.rsplit("?pending=", 1)[1]
    status, _, done = call(f"{base}{project_path}/runs/{pending_id}/confirm", {})
    _require(status == 303, f"计划确认未完成: {status} {done}")
    if expect_success:
        _require("run=" in done, f"计划生成未成功: {done}")
    return pending_id, done


def main() -> None:
    tmp = tempfile.TemporaryDirectory()
    server.STORE = Store(Path(tmp.name) / "model-core.db")
    app = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    app_thread = threading.Thread(target=app.serve_forever, daemon=True)
    app_thread.start()
    base = f"http://127.0.0.1:{app.server_address[1]}"

    stub = ThreadingHTTPServer(("127.0.0.1", 0), StubModel)
    stub_thread = threading.Thread(target=stub.serve_forever, daemon=True)
    stub_thread.start()
    stub_url = f"http://127.0.0.1:{stub.server_address[1]}/v1"

    evidence: dict = {"version": domain.VERSION, "stub_endpoint": stub_url, "checks": []}

    # 1) Default install: no model can write a plan.
    settings = server.STORE.get_settings()
    default_state = server.model_status(settings)
    _require(settings["provider_mode"] == "byok" and not default_state["ready"], "默认设置必须要求配置模型")
    status, _, project_location = call(
        f"{base}/projects",
        {
            "name": "billing-api",
            "repo": "acme/billing",
            "package_manager": "pip",
            "current_version": "1.4.2",
            "target_version": "2.0.0",
            "notes": "CI 合成端点",
            "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking\nfastapi | 0.95.0 | 0.115.0",
        },
    )
    _require(status == 303, f"新建项目失败: {status}")
    project_path = project_location.removeprefix(base)
    project_id = project_path.rsplit("/", 1)[1]
    status, _, location = call(f"{base}{project_path}/plan", {})
    _require(status == 303 and "model=missing" in location, f"未配置模型时必须拦截计划: {status} {location}")
    _require(server.STORE.latest_plan(project_id) is None, "未配置模型时不得生成正式计划")
    _require(server.STORE.list_ai_runs(project_id) == [], "未配置模型时不得写入 AI 运行记录")
    evidence["checks"].append(
        {
            "name": "unconfigured-model-writes-no-plan",
            "provider_mode": settings["provider_mode"],
            "ready": default_state["ready"],
            "reason": default_state["reason"],
            "redirect": location,
            "plan": None,
            "ai_runs": 0,
        }
    )

    # 2) Configure the synthetic endpoint and generate the plan through the real entry.
    status, _, _ = call(
        f"{base}/settings",
        {
            "provider_mode": "byok",
            "base_url": stub_url,
            "model_name": "synthetic-model",
            "api_key": SYNTHETIC_KEY,
            "timeout_seconds": "10",
            "max_output_tokens": "512",
            "daily_run_limit": "30",
            "note": "CI 合成端点，仅用于核心模型参与证据",
        },
    )
    _require(status == 303, f"保存 BYOK 配置失败: {status}")
    ready_state = server.model_status(server.STORE.get_settings())
    _require(ready_state["ready"], "配置后模型应就绪")
    _require(StubModel.calls == [], "预览阶段不得调用模型")

    StubModel.mode = "plan_canary"
    pending_id, _ = _generate_plan(base, project_path)
    pending = server.STORE.get_pending(pending_id)
    plan = server.STORE.latest_plan(project_id)
    _require(plan is not None, "确认后必须保存模型计划")
    meta = plan["data"]["meta"]
    _require(meta["provider"] == "byok" and meta["model"] == "synthetic-model", f"计划来源错误: {meta}")
    _require(meta["model_driven"] is True, "计划必须标注模型参与")
    _require(meta["request_digest"] == pending["request"]["content_digest"], "计划未绑定实际请求摘要")
    _require(meta["project_digest"] == pending["project_digest"], "计划未绑定项目摘要")
    _require(len(meta["output_digest"]) == 64, "输出摘要缺失")
    _require(plan["version"] == 1 and plan["decision"] == "canary", f"计划版本/决策错误: {plan['version']} {plan['decision']}")
    _require(plan["data"]["rule_decision"] == "block" and plan["data"]["model_override"] is True, "模型决策未体现覆盖规则建议")
    _require(len(plan["data"]["compatibility"]) == 2, "兼容性判断未覆盖全部依赖")
    _require(StubModel.calls and StubModel.calls[-1]["model"] == "synthetic-model", "合成端点未收到模型请求")
    status, payload, _ = call(f"{base}{project_path}/export")
    exported = json.loads(payload)
    _require(status == 200 and exported["plan"]["data"]["meta"]["request_digest"] == meta["request_digest"], "导出未包含模型计划绑定")
    _require(any(run["capability"] == "plan" and run["provider"] == "byok" for run in exported["ai_runs"]), "导出未包含计划运行")
    evidence["checks"].append(
        {
            "name": "configured-model-plan-saved-and-bound",
            "pending_id": pending_id,
            "plan": _plan_summary(project_id)["plan"],
            "stub_calls": len(StubModel.calls),
            "export_plan_provider": exported["plan"]["data"]["meta"]["provider"],
        }
    )

    # 3) A second, equally valid model output changes the saved plan.
    first = _plan_summary(project_id)["plan"]
    StubModel.mode = "plan_go"
    _generate_plan(base, project_path)
    second = _plan_summary(project_id)["plan"]
    _require(second["version"] == 2, f"第二次计划版本错误: {second['version']}")
    _require(first["decision"] != second["decision"] and second["decision"] == "go", "不同模型输出未产生不同决策")
    _require(first["steps"] != second["steps"], "不同模型输出未产生不同步骤")
    evidence["checks"].append(
        {
            "name": "two-valid-outputs-change-plan",
            "first": {"version": first["version"], "decision": first["decision"], "steps": first["steps"]},
            "second": {"version": second["version"], "decision": second["decision"], "steps": second["steps"]},
        }
    )

    # 4) Invalid output is rejected, no plan is written, retry succeeds.
    StubModel.mode = "plan_invalid"
    _invalid_pending, invalid_done = _generate_plan(base, project_path, expect_success=False)
    after_invalid = _plan_summary(project_id)["plan"]
    _require(after_invalid["version"] == 2, "非法模型输出覆盖了既有计划")
    status, page, _ = call(f"{base}{invalid_done}")
    _require("模型计划未通过校验" in page, "页面未如实显示校验失败")
    StubModel.mode = "plan_canary"
    _generate_plan(base, project_path)
    recovered = _plan_summary(project_id)["plan"]
    _require(recovered["version"] == 3, f"校验失败后的重试未生成新计划: {recovered['version']}")
    evidence["checks"].append(
        {
            "name": "invalid-output-rejected-and-retry",
            "invalid_redirect": invalid_done,
            "plan_after_invalid": after_invalid["version"],
            "retry_plan_version": recovered["version"],
        }
    )

    # 5) Upstream failure writes no plan; the rule draft fallback is an ai_run only.
    StubModel.mode = "fail"
    failing_pending, failing_done = _generate_plan(base, project_path, expect_success=False)
    status, page, _ = call(f"{base}{failing_done}")
    _require("计划生成失败" in page and "改用本地规则草稿" in page, "调用失败未如实提示")
    after_failure = _plan_summary(project_id)["plan"]
    _require(after_failure["version"] == 3, "调用失败覆盖了既有计划")
    status, _, _ = call(f"{base}{project_path}/runs/{failing_pending}/fallback", {})
    _require(status == 303, "失败回退未完成")
    draft_runs = server.STORE.list_ai_runs(project_id)
    _require(draft_runs[0]["provider"] == "local-draft" and draft_runs[0]["output"].get("draft") is True, "回退未标注本地草稿")
    _require(server.STORE.latest_plan(project_id)["version"] == 3, "本地草稿写入了正式计划")
    evidence["checks"].append(
        {
            "name": "call-failure-no-plan-labelled-draft",
            "failure_redirect": failing_done,
            "plan_version_after_failure": server.STORE.latest_plan(project_id)["version"],
            "draft_provider": draft_runs[0]["provider"],
            "draft_is_model_plan": False,
        }
    )

    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "evidence.json"
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
