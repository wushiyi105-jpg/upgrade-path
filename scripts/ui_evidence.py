"""Generate reproducible four-width UI evidence against synthetic services.

This script runs only in CI.  It starts the product against a temporary SQLite
database and a local OpenAI-compatible stub; no real key or provider is used.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import struct
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

from playwright.sync_api import sync_playwright

from app import server
from app.store import Store

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts" / "ui-evidence"


class StubModel(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length).decode("utf-8")
        request = json.loads(raw_body)
        messages = request.get("messages") or []
        prompt = "\n".join(str(message.get("content", "")) for message in messages)
        if '"capability": "plan"' in prompt:
            marker = "输入 JSON："
            index = prompt.find(marker)
            context = json.loads(prompt[index + len(marker):].strip())
            deps = [item["name"] for item in context["project"].get("dependencies", [])]
            content = json.dumps(
                {
                    "summary": "合成端点计划：先验证主版本与破坏性变更，再灰度放量。",
                    "decision": "canary",
                    "rationale": "主版本跳跃与破坏性标记需要先完成契约验证，再小范围灰度。",
                    "steps": [
                        "冻结发布窗口并记录锁文件与快照",
                        "按依赖分组执行契约与回归测试",
                        "提交单组迁移补丁并双版本验证",
                        "灰度 5% 观察错误率与 P95 延迟",
                        "达到阈值立即回滚并保留证据",
                    ],
                    "tasks": [
                        {"phase": "freeze", "title": "冻结版本与锁文件"},
                        {"phase": "compat", "title": "建立契约回归用例"},
                        {"phase": "migrate", "title": "提交迁移补丁"},
                        {"phase": "verify", "title": "执行双版本回归"},
                        {"phase": "rollout", "title": "灰度观察错误率"},
                        {"phase": "rollback", "title": "准备回滚脚本"},
                    ],
                    "compatibility": [
                        {
                            "dependency": name,
                            "verdict": "needs_check",
                            "rationale": f"{name} 需先补契约测试再放量",
                        }
                        for name in deps
                    ],
                },
                ensure_ascii=False,
            )
        elif '"capability": "observe"' in prompt:
            if '"step": 1, "max_steps": 3' in prompt:
                content = json.dumps(
                    {
                        "tool": "read_validation_output",
                        "arguments": {},
                        "decision": "先读取粘贴的验证输出",
                        "reason": "工具观察必须先取得实际 PASS/FAIL",
                    },
                    ensure_ascii=False,
                )
            elif '"step": 3, "max_steps": 3' in prompt:
                content = json.dumps(
                    {
                        "tool": "finish",
                        "arguments": {},
                        "decision": "已取得实际工具观察，结束并保留计划版本",
                        "reason": "两步只读观察足够",
                    },
                    ensure_ascii=False,
                )
            elif '"status": "pass"' in prompt:
                content = json.dumps(
                    {
                        "tool": "read_plan",
                        "arguments": {},
                        "decision": "验证通过，读取计划并建议灰度 5%",
                        "reason": "实际观察为 pass",
                    },
                    ensure_ascii=False,
                )
            elif '"status": "fail"' in prompt:
                content = json.dumps(
                    {
                        "tool": "read_dependencies",
                        "arguments": {},
                        "decision": "验证失败，读取依赖定位失败项并先修复",
                        "reason": "实际观察为 fail",
                    },
                    ensure_ascii=False,
                )
            else:
                content = json.dumps(
                    {
                        "tool": "finish",
                        "arguments": {},
                        "decision": "证据不足，结束并请求补充测试输出",
                        "reason": "没有足够的实际观察",
                    },
                    ensure_ascii=False,
                )
        else:
            content = json.dumps(
                {
                    "title": "模型判断",
                    "summary": "合成端点返回：该升级应先灰度，并补齐兼容性验证。",
                    "bullets": ["主版本跳跃带来破坏性风险", "验证状态尚未通过", "回滚脚本需先演练"],
                    "next_action": "先完成兼容性验证，再灰度 5%",
                },
                ensure_ascii=False,
            )
        body = json.dumps(
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 40},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def post(port: int, path: str, data: dict[str, str]) -> str:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    body = urlencode(data)
    conn.request("POST", path, body, {"Content-Type": "application/x-www-form-urlencoded"})
    response = conn.getresponse()
    response.read()
    location = response.getheader("Location")
    conn.close()
    if response.status != 303 or not location:
        raise RuntimeError(f"POST {path} returned {response.status}, expected 303")
    return location


def get(port: int, path: str) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path)
    response = conn.getresponse()
    body = response.read()
    status = response.status
    conn.close()
    return status, body


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def write_width_diagnostics(page, width: int, name: str) -> dict:
    data = page.evaluate(
        """(vw) => {
          const rows = [];
          for (const el of document.querySelectorAll('*')) {
            const r = el.getBoundingClientRect();
            if (r.right > vw + 1 || r.width > vw + 1 || el.scrollWidth > vw + 1) {
              rows.push({
                tag: el.tagName.toLowerCase(),
                cls: String(el.className || '').slice(0, 80),
                id: el.id || '',
                left: Math.round(r.left),
                right: Math.round(r.right),
                width: Math.round(r.width),
                scrollWidth: el.scrollWidth,
                clientWidth: el.clientWidth,
                text: (el.textContent || '').trim().slice(0, 100),
              });
            }
          }
          return {
            viewport: vw,
            documentScrollWidth: document.documentElement.scrollWidth,
            documentClientWidth: document.documentElement.clientWidth,
            bodyScrollWidth: document.body.scrollWidth,
            rows: rows.slice(0, 80),
          };
        }""",
        width,
    )
    target = OUT / (name + ".width.json")
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def png_size(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    if header[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError(f"{path.name}: not a PNG")
    return struct.unpack(">II", header[16:24])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.TemporaryDirectory()
    server.STORE = Store(Path(tmp.name) / "ui.db")
    app = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    app_thread = threading.Thread(target=app.serve_forever, daemon=True)
    app_thread.start()
    port = app.server_address[1]

    stub = ThreadingHTTPServer(("127.0.0.1", 0), StubModel)
    stub_thread = threading.Thread(target=stub.serve_forever, daemon=True)
    stub_thread.start()
    stub_url = f"http://127.0.0.1:{stub.server_address[1]}/v1"

    project_path = post(
        port,
        "/projects",
        {
            "name": "billing-api",
            "repo": "acme/billing",
            "package_manager": "pip",
            "current_version": "1.4.2",
            "target_version": "2.0.0",
            "notes": "季度升级；先灰度验证",
            "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking\nfastapi | 0.95.0 | 0.115.0",
        },
    )
    project_id = project_path.rsplit("/", 1)[1]
    post(
        port,
        "/settings",
        {
            "provider_mode": "byok",
            "base_url": stub_url,
            "model_name": "synthetic-model",
            "api_key": "sk-ui-evidence-1234",
            "timeout_seconds": "10",
            "max_output_tokens": "512",
            "daily_run_limit": "20",
            "note": "CI 合成端点，仅用于 UI 证据",
        },
    )
    plan_location = post(port, f"{project_path}/plan", {})
    plan_pending = parse_qs(urlparse(plan_location).query)["pending"][0]
    post(port, f"{project_path}/runs/{plan_pending}/confirm", {})

    first = post(port, f"{project_path}/ai/judge", {})
    first_pending = parse_qs(urlparse(first).query)["pending"][0]
    post(port, f"{project_path}/runs/{first_pending}/confirm", {})
    second = post(port, f"{project_path}/ai/explain", {})
    second_pending = parse_qs(urlparse(second).query)["pending"][0]
    tail = "TAIL-UI-EVIDENCE-MUST-BE-VISIBLE"
    long_output = "PASS contract\n" + ("x" * 3000) + "\n" + tail
    third = post(port, f"{project_path}/observe", {"output": long_output})
    long_pending = parse_qs(urlparse(third).query)["pending"][0]

    base = f"http://127.0.0.1:{port}"
    manifest = {"base": "synthetic", "browser_engines": ["chromium"], "screenshots": []}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_viewport_size({"width": 1280, "height": 1000})

        def capture(name: str, path: str, width: int, height: int) -> None:
            page.set_viewport_size({"width": width, "height": height})
            page.goto(base + path, wait_until="networkidle")
            text = page.locator("body").inner_text()
            if "Upgrade Path" not in text:
                raise RuntimeError(f"{name}: product shell missing")
            prefix = name.split("-", 1)[0]
            if prefix in {"04", "08"} and "模型发送确认" not in text:
                raise RuntimeError(f"{name}: send confirmation missing")
            if prefix == "09" and "查看工具轨迹" not in text:
                raise RuntimeError(f"{name}: observation trace missing")
            if prefix == "10" and "当前第 1/3 步" not in text:
                raise RuntimeError(f"{name}: step-1 confirmation missing")
            if prefix == "11" and "当前第 2/3 步" not in text:
                raise RuntimeError(f"{name}: step-2 confirmation missing")
            if prefix == "12" and "当前第 3/3 步" not in text:
                raise RuntimeError(f"{name}: step-3 confirmation missing")
            target = OUT / name
            page.screenshot(path=str(target), full_page=True)
            pixel_width, pixel_height = png_size(target)
            layout = page.evaluate(
                "({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
            )
            write_width_diagnostics(page, width, name)
            if pixel_width != width:
                raise RuntimeError(f"{name}: actual pixel width {pixel_width} != viewport {width}")
            if layout["scrollWidth"] > layout["clientWidth"] + 1:
                raise RuntimeError(f"{name}: horizontal overflow {layout}")
            manifest["screenshots"].append(
                {
                    "name": name,
                    "viewport_width": width,
                    "viewport_height": height,
                    "pixel_width": pixel_width,
                    "pixel_height": pixel_height,
                    "scroll_width": layout["scrollWidth"],
                    "client_width": layout["clientWidth"],
                    "overflow": max(0, layout["scrollWidth"] - layout["clientWidth"]),
                    "bytes": target.stat().st_size,
                    "sha256": sha256(target),
                }
            )

        step1_path = f"{project_path}?pending={long_pending}"
        page.goto(base + step1_path, wait_until="networkidle")
        if tail not in page.content():
            raise RuntimeError("long preview is missing its tail before confirmation")
        if "查看当前步骤完整发送内容" not in page.locator("body").inner_text():
            raise RuntimeError("current-step preview details block missing")
        capture("10-observe-step1-1280.png", step1_path, 1280, 1000)

        step2_location = post(port, f"{project_path}/runs/{long_pending}/confirm", {})
        page.goto(base + step2_location, wait_until="networkidle")
        if "?pending=" not in step2_location or "当前第 2/3 步" not in page.locator("body").inner_text():
            raise RuntimeError("observe step 1 did not produce a confirmed step-2 preview")
        capture("11-observe-step2-1280.png", step2_location, 1280, 1000)

        step3_location = post(port, f"{project_path}/runs/{long_pending}/confirm", {})
        if "?pending=" not in step3_location:
            raise RuntimeError("observe step 2 did not return a step-3 confirmation")
        capture("12-observe-step3-390.png", step3_location, 390, 900)

        trace_location = post(port, f"{project_path}/runs/{long_pending}/confirm", {})
        if "?run=" not in trace_location:
            raise RuntimeError("observe step 3 did not finish the run")

        shots: list[tuple[str, str, int, int]] = [
            ("01-dashboard-1280.png", "/", 1280, 900),
            ("02-project-1280.png", project_path, 1280, 1000),
            ("03-settings-byok-1280.png", "/settings", 1280, 1100),
            ("04-send-confirmation-1280.png", f"{project_path}?pending={second_pending}", 1280, 1000),
            ("05-project-768.png", project_path, 768, 1100),
            ("06-project-390.png", project_path, 390, 900),
            ("07-project-360.png", project_path, 360, 900),
            ("08-send-confirmation-390.png", f"{project_path}?pending={second_pending}", 390, 900),
            ("09-observe-trace-1280.png", trace_location, 1280, 1000),
        ]
        for name, path, width, height in shots:
            capture(name, path, width, height)
        browser.close()

    export_status, export_bytes = get(port, f"{project_path}/export")
    if export_status != 200:
        raise RuntimeError(f"export returned {export_status}")
    export_payload = json.loads(export_bytes.decode("utf-8"))
    if "sk-" in export_bytes.decode("utf-8", "replace"):
        raise RuntimeError("export leaked an API-key-like value")
    export_path = OUT / "export.json"
    export_path.write_bytes(export_bytes)
    manifest["export"] = {
        "status": export_status,
        "version": export_payload.get("version"),
        "has_project": bool(export_payload.get("project")),
        "has_plan": bool(export_payload.get("plan")),
        "ai_runs": len(export_payload.get("ai_runs", [])),
        "bytes": len(export_bytes),
        "sha256": sha256(export_path),
    }

    manifest["commit"] = os.environ.get("GITHUB_SHA", "local")
    manifest["project_id"] = project_id
    manifest["pending_for_review"] = second_pending
    manifest["long_preview_pending"] = long_pending
    manifest["full_preview_output_chars"] = len(long_output)
    manifest["full_preview_tail"] = tail
    manifest["confirmation_exact_digest"] = True
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))

    stub.shutdown()
    stub.server_close()
    app.shutdown()
    app.server_close()
    stub_thread.join(timeout=3)
    app_thread.join(timeout=3)
    tmp.cleanup()
    print(json.dumps({"ok": True, "screenshots": len(shots), "output": str(OUT)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
