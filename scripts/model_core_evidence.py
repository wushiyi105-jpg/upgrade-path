"""CI evidence: core capabilities require a configured model.

Boots the real HTTP entry on an ephemeral port with a synthetic OpenAI-compatible
endpoint (no real key), then records:
  1. default install has no model -> judge returns ?model=missing and writes no run;
  2. after configuring the synthetic endpoint, judge goes preview -> confirm -> model run;
  3. the exported JSON carries the byok run with the model output.

Writes artifacts/model-core/evidence.json and fails the job if any assertion breaks.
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


class StubModel(BaseHTTPRequestHandler):
    calls: ClassVar[list[dict]] = []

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

    # 1) Default install: model not configured.
    settings = server.STORE.get_settings()
    default_state = server.model_status(settings)
    if settings["provider_mode"] != "byok" or default_state["ready"]:
        raise RuntimeError("默认设置必须要求配置模型")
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
    if status != 303:
        raise RuntimeError(f"新建项目失败: {status}")
    project_path = project_location.removeprefix(base)
    project_id = project_path.rsplit("/", 1)[1]
    call(f"{base}{project_path}/plan", {})
    status, _, location = call(f"{base}{project_path}/ai/judge", {})
    if status != 303 or "model=missing" not in location:
        raise RuntimeError(f"未配置模型时必须返回 model=missing，实际 {status} {location}")
    if server.STORE.list_ai_runs(project_id):
        raise RuntimeError("未配置模型时不得写入 AI 运行记录")
    evidence["checks"].append(
        {
            "name": "unconfigured-model-blocks-core",
            "provider_mode": settings["provider_mode"],
            "ready": default_state["ready"],
            "reason": default_state["reason"],
            "redirect": location,
            "ai_runs": 0,
        }
    )

    # 2) Configure the synthetic endpoint and run the real entry.
    status, _, _ = call(
        f"{base}/settings",
        {
            "provider_mode": "byok",
            "base_url": stub_url,
            "model_name": "synthetic-model",
            "api_key": SYNTHETIC_KEY,
            "timeout_seconds": "10",
            "max_output_tokens": "512",
            "daily_run_limit": "20",
            "note": "CI 合成端点，仅用于核心模型参与证据",
        },
    )
    if status != 303:
        raise RuntimeError(f"保存 BYOK 配置失败: {status}")
    ready_state = server.model_status(server.STORE.get_settings())
    if not ready_state["ready"]:
        raise RuntimeError("配置后模型应就绪")
    status, _, location = call(f"{base}{project_path}/ai/judge", {})
    if status != 303 or "?pending=" not in location:
        raise RuntimeError(f"模型就绪后应生成发送确认，实际 {status} {location}")
    pending_id = location.rsplit("?pending=", 1)[1]
    status, _, done = call(f"{base}{project_path}/runs/{pending_id}/confirm", {})
    if status != 303 or "run=" not in done:
        raise RuntimeError(f"确认后应完成模型运行，实际 {status} {done}")
    runs = server.STORE.list_ai_runs(project_id)
    if len(runs) != 1 or runs[0]["provider"] != "byok":
        raise RuntimeError(f"模型运行记录不成立: {runs}")
    if not StubModel.calls or StubModel.calls[0]["model"] != "synthetic-model":
        raise RuntimeError(f"合成端点未收到正确模型请求: {StubModel.calls}")

    # 3) Export carries the model result.
    status, payload, _ = call(f"{base}{project_path}/export")
    exported = json.loads(payload)
    byok_runs = [run for run in exported["ai_runs"] if run["provider"] == "byok"]
    if status != 200 or not byok_runs:
        raise RuntimeError("导出 JSON 未包含 byok 运行")
    evidence["checks"].append(
        {
            "name": "configured-model-runs-core",
            "run_id": runs[0]["id"],
            "provider": runs[0]["provider"],
            "model": runs[0]["model"],
            "summary": runs[0]["output"].get("summary"),
            "stub_calls": StubModel.calls,
            "export_byok_runs": len(byok_runs),
        }
    )

    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "evidence.json"
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
