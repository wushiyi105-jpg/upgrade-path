"""Generate reproducible four-width UI evidence against synthetic services.

This script runs only in CI.  It starts the product against a temporary SQLite
database and a local OpenAI-compatible stub; no real key or provider is used.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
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
        self.rfile.read(length)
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


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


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
    post(port, f"{project_path}/plan", {})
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

    first = post(port, f"{project_path}/ai/judge", {})
    first_pending = parse_qs(urlparse(first).query)["pending"][0]
    post(port, f"{project_path}/runs/{first_pending}/confirm", {})
    second = post(port, f"{project_path}/ai/explain", {})
    second_pending = parse_qs(urlparse(second).query)["pending"][0]

    base = f"http://127.0.0.1:{port}"
    shots: list[tuple[str, str, int, int]] = [
        ("01-dashboard-1280.png", "/", 1280, 900),
        ("02-project-1280.png", project_path, 1280, 1000),
        ("03-settings-byok-1280.png", "/settings", 1280, 1100),
        ("04-send-confirmation-1280.png", f"{project_path}?pending={second_pending}", 1280, 1000),
        ("05-project-768.png", project_path, 768, 1100),
        ("06-project-390.png", project_path, 390, 900),
        ("07-project-360.png", project_path, 360, 900),
        ("08-send-confirmation-390.png", f"{project_path}?pending={second_pending}", 390, 900),
    ]
    manifest = {"base": "synthetic", "screenshots": []}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        for name, path, width, height in shots:
            page.set_viewport_size({"width": width, "height": height})
            page.goto(base + path, wait_until="networkidle")
            text = page.locator("body").inner_text()
            if "Upgrade Path" not in text:
                raise RuntimeError(f"{name}: product shell missing")
            if ("04" in name or "08" in name) and "模型发送确认" not in text:
                raise RuntimeError(f"{name}: send confirmation missing")
            target = OUT / name
            page.screenshot(path=str(target), full_page=True)
            manifest["screenshots"].append(
                {
                    "name": name,
                    "width": width,
                    "height": height,
                    "bytes": target.stat().st_size,
                    "sha256": sha256(target),
                }
            )
        browser.close()

    manifest["commit"] = os.environ.get("GITHUB_SHA", "local")
    manifest["project_id"] = project_id
    manifest["pending_for_review"] = second_pending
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
