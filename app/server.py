from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from . import ai, domain, tools
from .adapters.openai_http import ModelError, OpenAICompatibleClient, endpoint
from .store import Store, plan_digest

STORE: Store | None = None
MODEL_CLIENT = OpenAICompatibleClient()


def _byok_binding(settings: dict, messages: list[dict[str, str]], api_key: str) -> dict:
    """Freeze every value that affects the actual request, not just its label."""
    return {
        "endpoint": endpoint(str(settings["base_url"])),
        "model": str(settings["model_name"]),
        "max_output_tokens": int(settings["max_output_tokens"]),
        "timeout_seconds": int(settings["timeout_seconds"]),
        "estimated_input_tokens": max(1, sum(len(m["content"]) for m in messages) // 4),
        "key_fingerprint": hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12],
        "config_generation": int(settings.get("config_generation", 1)),
        "content_digest": ai.messages_digest(messages),
    }


def _create_byok_pending(
    project: dict, plan_row: dict, capability: str, payload: dict[str, Any]
) -> dict | None:
    settings = STORE.get_settings()
    if settings.get("provider_mode") != "byok":
        return None
    api_key = STORE.get_api_key()
    messages = ai.build_remote_messages(capability, project, plan_row["data"], payload)
    if capability == "observe":
        messages = ai.build_observe_step_messages(
            project, plan_row["data"], str(payload.get("output", "")), [], 1
        )
    preview = ai.preview_messages(messages)
    request_json = _byok_binding(settings, messages, api_key)
    snapshot = plan_row["data"]
    project_snapshot = json.loads(json.dumps(project, ensure_ascii=False))
    request_json.update(
        {
            "plan_id": plan_row["id"],
            "plan_version": int(plan_row["version"]),
            "plan_digest": plan_digest(snapshot),
            "project_digest": plan_digest(project_snapshot),
            "observe_step": 1,
            "max_model_steps": ai.MAX_MODEL_STEPS if capability == "observe" else 1,
        }
    )
    return STORE.create_pending(
        project["id"],
        plan_row["id"],
        capability,
        payload,
        messages,
        preview,
        request_json,
        provider="byok",
        model=str(settings["model_name"]),
        daily_limit=int(settings["daily_run_limit"]),
        plan_snapshot=snapshot,
        plan_version=int(plan_row["version"]),
        plan_digest_value=str(request_json["plan_digest"]),
        project_snapshot=project_snapshot,
        project_digest=str(request_json["project_digest"]),
        observe_step=1,
    )


def _create_plan_pending(project: dict) -> dict | None:
    """Preview the exact prompt that asks the model for the core plan."""
    settings = STORE.get_settings()
    if settings.get("provider_mode") != "byok":
        return None
    api_key = STORE.get_api_key()
    assessment = domain.risk_assessment(project)
    messages = ai.build_plan_messages(project, assessment)
    preview = ai.preview_messages(messages)
    request_json = _byok_binding(settings, messages, api_key)
    project_snapshot = json.loads(json.dumps(project, ensure_ascii=False))
    project_digest = plan_digest(project_snapshot)
    request_json.update(
        {
            "capability": "plan",
            "plan_version": 0,
            "plan_digest": "",
            "observe_step": 1,
            "max_model_steps": 1,
        }
    )
    return STORE.create_plan_pending(
        project["id"],
        {},
        messages,
        preview,
        request_json,
        provider="byok",
        model=str(settings["model_name"]),
        daily_limit=int(settings["daily_run_limit"]),
        project_snapshot=project_snapshot,
        project_digest=project_digest,
    )


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _fmt_date(value: str) -> str:
    return value.replace("T", " ")[:16] if value else "—"


def _badge(text: str, tone: str = "slate") -> str:
    return f'<span class="badge {esc(tone)}">{esc(text)}</span>'


def _risk_tone(risk: str) -> str:
    return {"high": "red", "medium": "amber", "low": "green"}.get(risk, "slate")


def _provider_badge(provider: str) -> str:
    labels = {
        "byok": ("BYOK 模型", "green"),
        "local-demo": ("本地演示·非 AI 结果", "amber"),
        "local-draft": ("本地辅助草稿·非模型结果", "amber"),
        "local-fallback": ("旧版本地回退", "amber"),
        "local": ("旧版本地模拟", "amber"),
    }
    text, tone = labels.get(provider, (provider or "未知来源", "slate"))
    return _badge(text, tone)


MODEL_UNAVAILABLE_MESSAGE = (
    "模型任务不可用：等待配置。请先在“模型与边界”填写 OpenAI 兼容端点、真实模型名并保存 API Key；"
    "本地规则不会代跑核心能力。"
)


def model_status(settings: dict) -> dict:
    """Return whether the configured model can serve core capabilities."""
    mode = str(settings.get("provider_mode", ""))
    if mode != "byok":
        return {
            "ready": False,
            "mode": "local-simulation",
            "reason": "当前为“本地演示”模式：只提供明确标注的界面预览，不产出 AI 结果。",
        }
    parsed = urlparse(str(settings.get("base_url", "")).strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return {"ready": False, "mode": "byok", "reason": "缺少 OpenAI 兼容端点地址。"}
    model_name = str(settings.get("model_name", "")).strip()
    if not model_name or model_name == "upgrade-path-local":
        return {"ready": False, "mode": "byok", "reason": "缺少真实模型名称。"}
    if not settings.get("has_api_key"):
        return {"ready": False, "mode": "byok", "reason": "尚未保存 API Key。"}
    return {"ready": True, "mode": "byok", "reason": ""}



def layout(title: str, body: str, active: str = "") -> str:
    nav = [
        ("/", "项目台", "dashboard"),
        ("/projects/new", "新建升级", "new"),
        ("/settings", "模型与边界", "settings"),
        ("/help", "使用说明", "help"),
    ]
    links = "".join(
        f'<a class="nav-link {"active" if key == active else ""}" href="{href}">{label}</a>'
        for href, label, key in nav
    )
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} · {esc(domain.TITLE)}</title>
<style>
:root{{--ink:#172033;--muted:#667085;--line:#e4e7ec;--paper:#f6f7f9;--brand:#165dff;--brand2:#0b3b9e;--red:#b42318;--amber:#b54708;--green:#067647}}
*{{box-sizing:border-box}} html{{overflow-x:hidden}} body{{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;overflow-x:hidden}}
.shell{{display:grid;grid-template-columns:230px minmax(0,1fr);min-height:100vh}}
.side{{background:#101828;color:#e4e7ec;padding:24px 18px;position:sticky;top:0;height:100vh}}
.brand{{display:flex;gap:10px;align-items:center;margin-bottom:30px}} .mark{{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,#7f56d9,#165dff);display:grid;place-items:center;font-weight:800;color:#fff}}
.brand b{{font-size:16px}} .brand small{{display:block;color:#98a2b3;font-size:11px;margin-top:2px}}
.nav-link{{display:block;color:#cbd5e1;text-decoration:none;padding:10px 12px;border-radius:9px;margin:5px 0}} .nav-link:hover,.nav-link.active{{background:#1d2939;color:#fff}}
.side-note{{position:absolute;bottom:22px;left:18px;right:18px;color:#98a2b3;font-size:12px;line-height:1.5}}
.main{{padding:28px 34px 50px;max-width:1280px;width:100%;margin:0 auto}}
.top{{display:flex;justify-content:space-between;gap:18px;align-items:flex-start;margin-bottom:20px}} h1{{font-size:27px;margin:0 0 5px}} h2{{font-size:20px;margin:0 0 12px}} h3{{font-size:15px;margin:18px 0 8px}}
.tag{{color:var(--muted);margin:0}} .muted{{color:var(--muted);overflow-wrap:anywhere}} .card{{background:#fff;border:1px solid var(--line);border-radius:16px;padding:20px;margin:14px 0;box-shadow:0 8px 24px #1018280a}}
.grid{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}} .two{{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(300px,.65fr);gap:16px}}
.metric{{font-size:28px;font-weight:750;margin:2px 0}} .metric-label{{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}}
.badge{{display:inline-block;padding:3px 9px;border-radius:999px;font-size:12px;font-weight:650;background:#eef2f6;color:#344054}} .badge.red{{background:#fee4e2;color:var(--red)}} .badge.amber{{background:#fef0c7;color:var(--amber)}} .badge.green{{background:#dcfae6;color:var(--green)}} .badge.blue{{background:#e0eaff;color:#175cd3}}
table{{width:100%;border-collapse:collapse}} th,td{{text-align:left;padding:11px 10px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere;word-break:break-word}} th{{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}} tr:last-child td{{border-bottom:0}}
a{{color:var(--brand)}} .button,button{{display:inline-block;background:var(--brand);color:#fff;border:0;border-radius:9px;padding:10px 14px;font:inherit;font-weight:650;cursor:pointer;text-decoration:none}} button.secondary,.button.secondary{{background:#475467}} button.ghost{{background:#fff;color:var(--ink);border:1px solid var(--line)}} button.danger{{background:var(--red)}}
form.inline{{display:inline}} label{{display:block;margin:12px 0 6px;font-weight:650;font-size:13px}} input,textarea,select{{width:100%;box-sizing:border-box;padding:10px 11px;border:1px solid #cfd4dc;border-radius:9px;font:inherit;background:#fff}} textarea{{min-height:92px;resize:vertical}}
.row{{display:grid;grid-template-columns:1fr 1fr;gap:14px}} .actions{{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}} .empty{{padding:28px;text-align:center;color:var(--muted);border:1px dashed #cfd4dc;border-radius:12px;background:#fcfcfd}}
.riskbar{{height:10px;background:#eaecf0;border-radius:999px;overflow:hidden;margin:8px 0 4px}} .riskbar span{{display:block;height:100%;background:linear-gradient(90deg,#12b76a,#f79009,#f04438);border-radius:999px}}
pre{{white-space:pre-wrap;word-break:break-all;overflow-wrap:anywhere;background:#101828;color:#e4e7ec;padding:14px;border-radius:11px;overflow:auto;max-width:100%;width:100%;contain:inline-size;font-size:13px}} details{{min-width:0}} details:not([open])>*:not(summary){{display:none}} summary{{max-width:100%;word-break:break-all;overflow-wrap:anywhere}} .card,.two>*,.shell>*{{min-width:0}} code{{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;overflow-wrap:anywhere;word-break:break-all}}
.task{{display:flex;gap:10px;align-items:flex-start;padding:9px 0;border-bottom:1px solid #f2f4f7}} .task:last-child{{border-bottom:0}} .task form{{margin:0}} .check{{width:18px;height:18px;border-radius:5px;border:1px solid #98a2b3;display:grid;place-items:center;font-size:12px;margin-top:2px}} .done .check{{background:#12b76a;color:#fff;border-color:#12b76a}} .blocked{{color:var(--red)}}
.phase{{font-size:12px;color:var(--muted);margin:16px 0 4px;text-transform:uppercase;letter-spacing:.05em}}
.ai-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}} .ai-card{{border:1px solid var(--line);border-radius:12px;padding:12px;background:#fcfcfd}} .ai-card b{{display:block;margin-bottom:2px}} .ai-card p{{margin:0;color:var(--muted);font-size:12px}} .ai-card form{{margin-top:9px}}
.output{{border-left:4px solid var(--brand);background:#f5f8ff;padding:12px 14px;border-radius:8px;margin:12px 0;overflow:hidden}} .output ul{{margin:8px 0;padding-left:20px}}
.footer{{color:#98a2b3;font-size:12px;margin-top:34px}} .error{{background:#fff1f0;border:1px solid #fecdca;color:#912018;padding:11px 13px;border-radius:9px;margin:10px 0}}
@media(max-width:900px){{.shell{{grid-template-columns:1fr}}.side{{position:relative;height:auto;display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:15px}}.brand{{width:100%;margin:0 0 8px}}.nav-link{{margin:0}}.side-note{{display:none}}.main{{padding:20px 16px 36px}}.grid{{grid-template-columns:1fr 1fr}}.two{{grid-template-columns:1fr}}.row{{grid-template-columns:1fr}}}}
@media(max-width:520px){{.grid,.ai-grid{{grid-template-columns:1fr}}h1{{font-size:23px}}th:nth-child(3),td:nth-child(3){{display:none}}}}
</style></head><body><div class="shell"><aside class="side">
<div class="brand"><div class="mark">UP</div><div><b>{esc(domain.TITLE)}</b><small>dependency migration desk</small></div></div>
{links}<div class="side-note">本地工作台 · SQLite<br>核心能力默认由 BYOK 模型完成<br>未配置时显示“模型不可用”</div>
</aside><main class="main"><div class="top"><div><h1>{esc(title)}</h1><p class="tag">{esc(domain.TAGLINE)}</p></div><a class="button ghost" href="/projects/new">+ 新建升级</a></div>{body}
<div class="footer">Upgrade Path {esc(domain.VERSION)} · 原创项目 · 作者 罗之之 · GitHub @wushiyi105-jpg · 15071889700 · 真实模型仅按 BYOK 确认发送，不声称正式验收</div></main></div></body></html>'''


def dashboard_page() -> str:
    projects = STORE.list_projects() if STORE else []
    stats = STORE.stats() if STORE else {"projects": 0, "plans": 0, "blocked": 0, "runs": 0, "tasks_done": 0}
    rows = "".join(
        f'<tr><td><a href="/projects/{esc(p["id"])}"><b>{esc(p["name"])}</b></a><div class="muted">{esc(p["repo"] or "未填写仓库")}</div></td>'
        f'<td>{esc(p["current_version"])} → {esc(p["target_version"])}</td>'
        f'<td>{len(p["dependencies"])} 个</td><td>{esc(_fmt_date(p["updated_at"]))}</td>'
        f'<td><a href="/projects/{esc(p["id"])}">打开 →</a></td></tr>'
        for p in projects
    )
    project_table = (
        f'<table><thead><tr><th>项目</th><th>版本路径</th><th>依赖</th><th>更新</th><th></th></tr></thead><tbody>{rows}</tbody></table>'
        if rows
        else '<div class="empty"><b>还没有升级项目</b><p>建立第一个项目，生成风险判断和迁移任务板。</p><a class="button" href="/projects/new">新建升级项目</a></div>'
    )
    runs = STORE.list_ai_runs(limit=8) if STORE else []
    run_items = "".join(
        f'<li><b>{esc(r["output"].get("title", r["capability"]))}</b> · {esc(_fmt_date(r["created_at"]))}<br><span class="muted">{esc(r["output"].get("summary", ""))}</span></li>'
        for r in runs
    ) or "<li>还没有运行记录</li>"
    return layout(
        "项目台",
        f'''<div class="grid">
<div class="card"><div class="metric-label">项目</div><div class="metric">{stats["projects"]}</div><span class="muted">已建立的升级对象</span></div>
<div class="card"><div class="metric-label">计划</div><div class="metric">{stats["plans"]}</div><span class="muted">保存的迁移计划</span></div>
<div class="card"><div class="metric-label">阻断</div><div class="metric">{stats["blocked"]}</div><span class="muted">需要先补证据</span></div>
<div class="card"><div class="metric-label">已完成任务</div><div class="metric">{stats["tasks_done"]}</div><span class="muted">来自任务板</span></div>
</div>
<div class="two"><div class="card"><h2>升级项目</h2>{project_table}</div>
<div class="card"><h2>最近能力运行</h2><ul>{run_items}</ul><p class="muted">核心能力由你配置的模型完成；未配置时显示“模型任务不可用”，不会用本地规则冒充模型结果。</p></div></div>''',
        "dashboard",
    )


def new_project_page(error: str = "") -> str:
    return layout(
        "新建升级项目",
        f'''<div class="card">{f'<div class="error">{esc(error)}</div>' if error else ''}
<form method="post" action="/projects">
<div class="row"><div><label>项目名 *</label><input name="name" required placeholder="billing-api"></div>
<div><label>仓库</label><input name="repo" placeholder="acme/billing-api"></div></div>
<div class="row"><div><label>当前版本 *</label><input name="current_version" required placeholder="1.4.2"></div>
<div><label>目标版本 *</label><input name="target_version" required placeholder="2.0.0"></div></div>
<div class="row"><div><label>包管理器</label><select name="package_manager"><option>pip</option><option>poetry</option><option>npm</option><option>pnpm</option><option>yarn</option></select></div>
<div><label>备注</label><input name="notes" placeholder="季度依赖升级 / 发布窗口"></div></div>
<label>依赖列表（每行一个：名称 | 当前版本 | 目标版本 | 是否破坏性）</label>
<textarea name="dependencies" rows="7" placeholder="sqlalchemy | 1.4.2 | 2.0.0 | breaking&#10;fastapi | 0.95.0 | 0.115.0"></textarea>
<p class="muted">版本必须是 major.minor.patch；第四列可写 breaking/true/1。没有依赖也可以先建项目。</p>
<div class="actions"><button type="submit">创建项目</button><a class="button ghost" href="/">取消</a></div>
</form></div>''',
        "new",
    )


def pending_block(project: dict, pending: dict) -> str:
    status = pending["status"]
    tone = {"pending": "amber", "running": "blue", "failed": "red", "completed": "green", "cancelled": "slate", "expired": "slate"}.get(status, "slate")
    is_observe = pending["capability"] == "observe"
    is_plan = pending["capability"] == "plan"
    request = pending.get("request", {})
    step = int(request.get("observe_step", pending.get("observe_step", 1)) or 1)
    max_steps = int(request.get("max_model_steps", 1) or 1)
    status_label = {
        "pending": "待确认生成计划" if is_plan else (f"待确认第 {step} 步" if is_observe else "待确认发送"),
        "running": "正在生成计划" if is_plan else (f"正在调用第 {step} 步" if is_observe else "正在调用"),
        "failed": "计划生成失败" if is_plan else "调用失败",
        "completed": "已完成",
        "cancelled": "已取消",
        "expired": "确认已过期",
    }.get(status, status)
    plan_version = request.get("plan_version", pending.get("plan_version", "—"))
    plan_sha = request.get("plan_digest", pending.get("plan_digest", "—"))
    project_sha = request.get("project_digest", pending.get("project_digest", "—"))
    trace = pending.get("trace", [])
    trace_rows = "".join(
        f'<li><b>第 {esc(entry.get("step", ""))} 步 · {esc(entry.get("tool", ""))}</b>'
        f'<br>{esc(entry.get("observation", {}).get("summary", entry.get("observation", {}).get("status", "")))}'
        f'{(" · 决策：" + esc(entry.get("decision", ""))) if entry.get("decision") else ""}</li>'
        for entry in trace
    )
    trace_html = (
        f'<details><summary>查看已确认并执行的工具轨迹（{len(trace)} 步）</summary><ol>{trace_rows}</ol></details>'
        if trace_rows
        else ""
    )
    error = f'<div class="error">{esc(pending["error"])}</div>' if pending.get("error") else ""
    actions = ""
    if status == "pending":
        confirm_label = (
            f"确认发送计划生成请求到 {pending.get('model', '模型')}"
            if is_plan
            else (
                f"确认发送第 {step} 步到 {pending.get('model', '模型')}"
                if is_observe
                else f"确认发送到 {pending.get('model', '模型')}"
            )
        )
        actions = (
            f'<form method="post" action="/projects/{esc(project["id"])}/runs/{esc(pending["id"])}/confirm" style="display:inline">'
            f'<button type="submit">{esc(confirm_label)}</button></form>'
            f'<form method="post" action="/projects/{esc(project["id"])}/runs/{esc(pending["id"])}/cancel" style="display:inline;margin-left:8px">'
            '<button class="ghost" type="submit">取消，不发送后续步骤</button></form>'
        )
    elif status in {"failed", "expired"}:
        fallback_label = (
            "改用本地规则草稿（非模型计划，不写计划）"
            if is_plan
            else "改用本地辅助草稿（非模型结果）"
        )
        fallback_note = (
            "不重试远端、不重复计费；规则草稿只作为运行记录，不会生成或覆盖迁移计划"
            if is_plan
            else "不重试远端、不重复计费；草稿仅供人工参考，不写计划"
        )
        actions = (
            f'<form method="post" action="/projects/{esc(project["id"])}/runs/{esc(pending["id"])}/fallback" style="display:inline">'
            f'<button class="secondary" type="submit">{esc(fallback_label)}</button></form>'
            f'<span class="muted" style="margin-left:10px">{esc(fallback_note)}</span>'
        )
    step_note = ""
    if is_plan:
        step_note = (
            '<p class="muted">这是计划生成请求的发送确认：确认后只发送下方预览；'
            '模型输出必须通过结构与枚举校验、依赖一致性检查和项目绑定后才会保存为正式计划。'
            '校验失败或调用失败不会写入任何计划，可重新发起或改用明确标注的本地规则草稿。</p>'
        )
    if is_observe:
        step_note = (
            f'<p class="muted">逐步发送：当前第 {esc(step)}/{esc(max_steps)} 步。首次预览只授权第 1 步；'
            '工具返回后，系统会用实际 observation 构造下一步消息，必须再次确认才会发送，绝不自动续发。</p>'
        )
        if status == "pending" and step > 1:
            step_note += '<p class="muted">下面显示的是第 ' + esc(step) + ' 步实际请求，包含上一步已登记只读工具的真实返回。</p>'
    return f'''<div class="card"><h2>模型发送确认</h2>
<p>{_badge(status_label, tone)} 能力：{esc(pending["capability"])} · 端点：<code>{esc(request.get("endpoint", ""))}</code> · 模型：<b>{esc(pending.get("model", ""))}</b></p>
<p class="muted">{'计划生成授权' if is_plan else f'计划 v{esc(plan_version)}'} · {'绑定项目 SHA-256' if is_plan else '计划 SHA-256'} <code>{esc(project_sha if is_plan else plan_sha)}</code>{'' if is_plan else f' · 项目 SHA-256 <code>{esc(project_sha)}</code>'}{f' · 最多 {esc(max_steps)} 步，每步单独确认' if is_observe else ''}；{'项目在预览后变化时旧申请失效，当前计划保留。' if is_plan else '计划或项目在预览后变化时旧结果会被拒绝，当前计划保留。'}</p>
{step_note}{trace_html}
<p class="muted">预计输入 {esc(request.get("estimated_input_tokens", 0))} tokens · 输出上限 {esc(request.get("max_output_tokens", 0))} tokens · 超时 {esc(request.get("timeout_seconds", 0))} 秒 · 配置代 {esc(request.get("config_generation", "—"))} · 只发送下方预览，不发送 API Key 给页面。</p>
{error}
<details><summary>查看当前步骤完整发送内容（{len(pending["preview"])} 字符，SHA-256 {esc(request.get("content_digest", "—"))}）</summary><pre>{esc(pending["preview"])}</pre></details>
<p class="muted">预览、确认和实际发送使用同一份持久化消息；每次确认都会重新核对内容摘要、项目快照和计划版本，任一变化即拒绝发送。</p>
<div class="actions">{actions}</div></div>'''


def project_page(
    project: dict,
    plan_row: dict | None,
    runs: list[dict],
    ai_result: dict | None = None,
    pending: dict | None = None,
    model_notice: str = "",
) -> str:
    dependencies = project.get("dependencies", [])
    settings = STORE.get_settings() if STORE else {}
    state = model_status(settings)
    if state["ready"]:
        model_card = (
            f'<div class="card"><h2>模型就绪</h2><p>{_badge("BYOK 模型", "green")} '
            f'<b>{esc(settings.get("model_name", ""))}</b> · <code>{esc(settings.get("base_url", ""))}</code></p>'
            '<p class="muted">迁移计划与判断、解释、生成、工具观察都由该模型完成；每次发送前仍需核对范围并确认。</p></div>'
        )
    else:
        model_card = (
            '<div class="card"><h2>模型任务不可用（等待配置）</h2>'
            f'<div class="error">{esc(MODEL_UNAVAILABLE_MESSAGE)}</div>'
            f'<p class="muted">原因：{esc(state["reason"])} 本地演示只提供明确标注的界面预览，不会写入迁移计划，也不冒充 AI 结果。</p>'
            '<a class="button" href="/settings">去配置模型</a></div>'
        )
    dep_rows = "".join(
        f'<tr><td><b>{esc(d["name"])}</b></td><td>{esc(d["current_version"])} → {esc(d["target_version"])}</td>'
        f'<td>{_badge(d.get("upgrade_type", "patch"), "red" if d.get("upgrade_type") == "major" else "amber" if d.get("upgrade_type") == "minor" else "green")}</td>'
        f'<td>{_badge("已标记破坏性" if d.get("breaking") else "未标记", "red" if d.get("breaking") else "slate")}</td></tr>'
        for d in dependencies
    ) or '<tr><td colspan="4" class="muted">没有依赖对象；计划会提示补充。</td></tr>'
    notice_html = (
        f'<div class="card"><div class="error">{esc(model_notice)}</div></div>'
        if model_notice
        else ""
    )
    if plan_row:
        plan = plan_row["data"]
        progress = domain.task_progress(plan)
        meta = plan.get("meta", {})
        if meta.get("provider") == "byok":
            meta_line = (
                f'<p>{_badge("BYOK 模型生成", "green")} 模型 <b>{esc(meta.get("model", ""))}</b> · 计划 v{esc(plan_row["version"])} · '
                f'请求 <code>{esc(str(meta.get("request_digest", ""))[:16])}…</code> · '
                f'输出 <code>{esc(str(meta.get("output_digest", ""))[:16])}…</code> · '
                f'项目 <code>{esc(str(meta.get("project_digest", ""))[:16])}…</code> · 校验 {esc(meta.get("validator", ""))}</p>'
                f'<p class="muted">规则建议 {esc(plan.get("rule_decision", ""))} · 模型决策 {esc(plan.get("decision", ""))}'
                f'{("（模型覆盖规则建议）" if plan.get("model_override") else "")} · 决策依据：{esc(plan.get("rationale", ""))}</p>'
            )
        else:
            meta_line = (
                f'<p>{_provider_badge(str(meta.get("provider", "local-draft")))} '
                '<span class="muted">这是规则草稿，不是模型计划；正式计划需配置模型后重新生成。</span></p>'
            )
        compat_html = "".join(
            f'<tr><td><b>{esc(item.get("dependency", ""))}</b></td>'
            f'<td>{_badge(item.get("verdict", ""), "green" if item.get("verdict") == "compatible" else "red" if item.get("verdict") == "incompatible" else "amber")}</td>'
            f'<td>{esc(item.get("rationale", ""))}</td></tr>'
            for item in plan.get("compatibility", [])
        )
        compat_block = (
            f'<h3>兼容性判断</h3><table><thead><tr><th>依赖</th><th>结论</th><th>依据</th></tr></thead><tbody>{compat_html}</tbody></table>'
            if compat_html
            else ""
        )
        findings = "".join(
            f'<li><b>{esc(item["dependency"])}</b> <span class="badge {"red" if item["level"] == "high" else "amber"}">{esc(item["level"])}</span><br>{esc(item["message"])}</li>'
            for item in plan.get("findings", [])
        ) or "<li>未命中高风险规则。</li>"
        tasks_by_phase: dict[str, list[tuple[int, dict]]] = {}
        for index, task in enumerate(plan.get("tasks", [])):
            tasks_by_phase.setdefault(task.get("phase", "other"), []).append((index, task))
        task_html = ""
        for key, label in domain.PHASES:
            items = tasks_by_phase.get(key, [])
            if not items:
                continue
            task_html += f'<div class="phase">{esc(label)}</div>'
            for index, task in items:
                status = task.get("status", "pending")
                check = "✓" if status == "done" else "!" if status == "blocked" else ""
                task_html += (
                    f'<div class="task {"done" if status == "done" else "blocked" if status == "blocked" else ""}">'
                    f'<form method="post" action="/projects/{esc(project["id"])}/tasks/{index}/toggle">'
                    f'<button class="check" title="切换完成">{check}</button></form>'
                    f'<div><b>{esc(task["title"])}</b><div class="muted">{esc(status)}'
                    f'{(" · " + esc(task.get("evidence", ""))) if task.get("evidence") else ""}</div></div></div>'
                )
        verification = plan.get("verification", {})
        verification_text = (
            f'{verification.get("status", "not_run")} · {verification.get("passed", 0)} 通过 / {verification.get("failed", 0)} 失败'
        )
        plan_html = f'''<div class="card"><div style="display:flex;justify-content:space-between;gap:14px;align-items:flex-start">
<div><h2>迁移计划</h2><p class="muted">{esc(plan.get("summary", ""))}</p></div><div>{_badge(plan.get("decision", "canary"), _risk_tone(plan.get("risk", "medium")))}</div></div>
{meta_line}
<div class="riskbar"><span style="width:{min(100, int(plan.get("score", 0)))}%"></span></div>
<div style="display:flex;justify-content:space-between"><span class="muted">风险 {int(plan.get("score", 0))}/100</span><span class="muted">任务 {progress["done"]}/{progress["total"]} 完成 · {progress["blocked"]} 阻断</span></div>
<div class="two"><div><h3>风险证据</h3><ul>{findings}</ul><h3>执行步骤</h3><ol>{"".join(f"<li>{esc(s)}</li>" for s in plan.get("steps", []))}</ol></div>
<div><h3>验证状态</h3><p>{esc(verification_text)}</p><p class="muted">工具观察只记录粘贴的输出，不自动执行命令。</p></div></div>{compat_block}</div>
<div class="card"><h2>迁移任务板</h2>{task_html or '<div class="empty">还没有任务</div>'}</div>'''
    else:
        plan_html = (
            '<div class="card empty"><b>还没有模型迁移计划</b>'
            '<p>正式迁移计划必须由已配置模型生成：决策、步骤、任务板与逐依赖兼容性判断来自模型输出；'
            '系统只用规则计算风险分、风险等级与证据，未配置模型时不会用规则草稿替代正式计划。</p>'
            '<form method="post" action="/projects/' + esc(project["id"]) + '/plan"><button type="submit">生成迁移计划（需模型）</button></form>'
            '<p class="muted">点击后先展示完整发送范围与绑定摘要，确认后才调用模型；校验失败不会写入计划。</p></div>'
        )
    run_items = "".join(
        f'<li><b>{esc(r["output"].get("title", r["capability"]))}</b> {_provider_badge(r.get("provider", "local"))} · {esc(_fmt_date(r["created_at"]))}'
        f'<br><span class="muted">{esc(r["output"].get("summary", ""))}</span></li>'
        for r in runs[:6]
    ) or "<li>还没有运行能力</li>"
    ai_html = ""
    if ai_result:
        bullets = "".join(f"<li>{esc(item)}</li>" for item in ai_result.get("bullets", []))
        code = f'<pre>{esc(ai_result["code"])}</pre>' if ai_result.get("code") else ""
        trace_rows = "".join(
            f'<li><b>{esc(step.get("tool", ""))}</b> · {esc(step.get("observation", {}).get("summary", step.get("observation", {}).get("status", "")))}'
            f'{(" · 决策：" + esc(step.get("decision", ""))) if step.get("decision") else ""}'
            f'{(" · 终止：" + esc(step.get("termination", ""))) if step.get("termination") else ""}</li>'
            for step in ai_result.get("trace", [])
        )
        trace_html = f'<details><summary>查看工具轨迹（{len(ai_result.get("trace", []))} 步）</summary><ol>{trace_rows}</ol></details>' if trace_rows else ""
        ai_html = f'<div class="output"><b>{esc(ai_result.get("title", "能力输出"))}</b> {_provider_badge(ai_result.get("provider", "local"))}<p>{esc(ai_result.get("summary", ""))}</p><ul>{bullets}</ul>{trace_html}{code}<p class="muted">下一步：{esc(ai_result.get("next_action", ""))}</p></div>'
    pending_html = pending_block(project, pending) if pending else ""
    return layout(
        project["name"],
        f'''<div class="card"><div style="display:flex;justify-content:space-between;gap:16px;align-items:flex-start;flex-wrap:wrap">
<div><div class="muted"><a href="/">← 项目台</a> / {esc(project["repo"] or "本地项目")}</div><h2 style="font-size:24px;margin:8px 0 4px">{esc(project["name"])}</h2>
<p class="muted">{esc(project["current_version"])} → {esc(project["target_version"])} · {esc(project["package_manager"])} · 更新于 {esc(_fmt_date(project["updated_at"]))}</p></div>
<div class="actions"><a class="button ghost" href="/projects/{esc(project["id"])}/export">导出 JSON</a>
<form method="post" action="/projects/{esc(project["id"])}/plan"><button type="submit">{"重新生成计划（需模型）" if plan_row else "生成迁移计划（需模型）"}</button></form></div></div>
{f'<p>{esc(project["notes"])}</p>' if project.get("notes") else ""}</div>
{notice_html}
{model_card}
<div class="two"><div class="card"><h2>依赖与 API 变更</h2><table><thead><tr><th>对象</th><th>版本</th><th>类型</th><th>破坏性</th></tr></thead><tbody>{dep_rows}</tbody></table></div>
<div class="card"><h2>能力工作台</h2><div class="ai-grid">
<div class="ai-card"><b>判断</b><p>是否放行、灰度或阻断</p><form method="post" action="/projects/{esc(project["id"])}/ai/judge"><button>运行判断</button></form></div>
<div class="ai-card"><b>解释</b><p>解释风险分与证据</p><form method="post" action="/projects/{esc(project["id"])}/ai/explain"><button>运行解释</button></form></div>
<div class="ai-card"><b>生成</b><p>命令与迁移检查清单</p><form method="post" action="/projects/{esc(project["id"])}/ai/generate"><button>运行生成</button></form></div>
<div class="ai-card"><b>工具观察</b><p>粘贴测试/迁移输出</p><form method="post" action="/projects/{esc(project["id"])}/observe"><textarea name="output" rows="3" placeholder="PASS test_contract&#10;FAIL test_serializer"></textarea><button>记录观察</button></form></div>
</div><p class="muted">核心能力由模型完成：先展示完整发送范围，确认后才调用已保存端点。未配置时显示“模型任务不可用”，不会用规则结果冒充。</p></div></div>
{pending_html}{ai_html}{plan_html}
<div class="two"><div class="card"><h2>能力运行记录</h2><ul>{run_items}</ul></div>
<div class="card"><h2>边界与下一步</h2><p>这个版本已覆盖项目、依赖、风险、计划、任务板、四项能力与 BYOK 确认发送；仍没有多人权限、生产执行器和真实模型同 SHA 验收证据。</p><a href="/help">查看完整边界 →</a></div></div>''',
        "dashboard",
    )


def settings_page(settings: dict, saved: bool = False, notice: str = "", notice_tone: str = "green") -> str:
    key_state = (
        f'已保存 {esc(settings.get("key_hint", ""))}；留空表示不改'
        if settings.get("has_api_key")
        else "尚未保存 Key"
    )
    notice_html = f'<div class="badge {esc(notice_tone)}">{esc(notice)}</div>' if notice else ""
    state = model_status(settings)
    status_html = (
        f'<div class="card"><h2>模型状态</h2>{_badge("已就绪", "green")}'
        f'<p>{esc(settings.get("model_name", ""))} · <code>{esc(settings.get("base_url", ""))}</code></p>'
        '<p class="muted">核心能力由该模型完成；每次发送仍需先预览再确认。</p></div>'
        if state["ready"]
        else (
            '<div class="card"><h2>模型任务不可用（等待配置）</h2>'
            f'<div class="error">{esc(MODEL_UNAVAILABLE_MESSAGE)}</div>'
            f'<p class="muted">当前原因：{esc(state["reason"])}</p></div>'
        )
    )
    return layout(
        "模型与边界",
        f'''{status_html}<div class="card"><h2>能力配置</h2>{'<div class="badge green">已保存</div>' if saved else ''} {notice_html}<p class="muted">配置代 {esc(settings.get("config_generation", 1))} · 每次保存都会使未确认的预览失效。</p>
<form method="post" action="/settings">
<div class="row"><div><label>运行模式</label><select name="provider_mode">
<option value="byok" {"selected" if settings.get("provider_mode") == "byok" else ""}>BYOK 真实模型（核心能力必需，确认后发送）</option>
<option value="local-simulation" {"selected" if settings.get("provider_mode") == "local-simulation" else ""}>本地演示（仅界面预览，不产出 AI 结果）</option>
</select></div>
<div><label>模型名称</label><input name="model_name" value="{esc(settings.get("model_name", ""))}" placeholder="gpt-4.1-mini / 兼容模型名"></div></div>
<label>OpenAI 兼容端点</label><input name="base_url" value="{esc(settings.get("base_url", ""))}" placeholder="https://api.example.com/v1">
<div class="row"><div><label>API Key（只写，不回显）</label><input type="password" name="api_key" autocomplete="new-password" placeholder="{esc("留空保持已保存 Key" if settings.get("has_api_key") else "sk-… 仅发送到你配置的端点")}"><p class="muted">{key_state} · 服务端 AES-GCM 加密后存 SQLite，页面只显示末四位。</p></div>
<div><label>清空已保存 Key</label><select name="clear_key"><option value="">否</option><option value="1">是，删除已保存 Key</option></select></div></div>
<div class="row"><div><label>单次超时（秒，1–60）</label><input type="number" min="1" max="60" name="timeout_seconds" value="{esc(settings.get("timeout_seconds", 20))}"></div>
<div><label>输出上限 tokens（64–4000）</label><input type="number" min="64" max="4000" name="max_output_tokens" value="{esc(settings.get("max_output_tokens", 600))}"></div></div>
<div class="row"><div><label>每日 BYOK 调用上限（1–200）</label><input type="number" min="1" max="200" name="daily_run_limit" value="{esc(settings.get("daily_run_limit", 20))}"></div>
<div><label>备注</label><input name="note" value="{esc(settings.get("note", ""))}" placeholder="例如：仅团队测试端点"></div></div>
<div class="actions"><button type="submit">保存配置</button></div></form></div>
<div class="card"><h2>连接检查</h2><p>先保存 BYOK 配置，再用已保存的 Key 发一条固定 16-token 的最小请求。这个检查不写入能力运行记录，也不会读取项目内容。</p>
<form method="post" action="/settings/test"><button class="secondary" type="submit">测试 BYOK 连接</button></form></div>
<div class="card"><h2>真实模型边界</h2><p>BYOK 运行分两步：先生成发送范围预览，用户在项目页确认后才会向端点发送。Key 只存在服务端密文；不把 Key 传给浏览器、日志或导出 JSON。每次调用有超时、输出上限和每日次数预算；失败后可选择明确标注的“本地辅助草稿（非模型结果）”，也可在配置恢复后重新发起模型运行，不自动重试。</p><p class="muted">本地演示模式不访问网络、不写入计划、不产出 AI 结果。真实模型输出仍可能错误，页面标注来源；当前没有多人权限、账单对账和生产执行器，不声称正式商用验收。</p></div>''',
        "settings",
    )



def help_page() -> str:
    return layout(
        "使用说明",
        '''<div class="card"><h2>一条主流程</h2><ol><li>新建项目，填写版本路径与依赖列表。</li><li>配置模型后生成迁移计划：预览并确认发送，模型给出决策、步骤、任务板与兼容性判断，校验通过才保存。</li><li>运行判断/解释/生成，得到可执行命令与证据说明。</li><li>把测试或迁移工具输出粘贴到“工具观察”，任务板会按通过/失败更新。</li><li>导出 JSON，留作评审或交接。</li></ol></div>
<div class="card"><h2>BYOK 真实模型（核心路径）</h2><ol><li>在“模型与边界”填入 OpenAI 兼容端点、模型名与 API Key，保存后测试连接。</li><li>未配置时，迁移计划与判断/解释/生成/观察会显示“模型任务不可用（等待配置）”，不会用规则跑出正式计划。</li><li>生成计划或运行能力时，系统只生成“发送确认”，不会立刻联网；计划输出必须通过结构与依赖校验才会保存。</li><li>核对预览中的项目、依赖、计划与工具输出范围，再点确认。</li><li>调用有 1–60 秒超时、输出上限和每日次数预算；失败后可选择明确标注的本地草稿，或重新发起模型运行，不自动重试。</li></ol><p class="muted">API Key 由服务端加密保存，页面只显示末四位；导出 JSON 不含 Key。</p></div>
<div class="card"><h2>明确边界</h2><ul><li>不做生产环境自动升级，不执行用户粘贴的命令。</li><li>本地演示只用于界面预览，标注“非 AI 结果”，不生成或覆盖计划；BYOK 输出由你配置的模型生成，可能错误，页面会标注来源。</li><li>风险分由规则计算，模型决策可覆盖建议但会记录覆盖与依据。</li><li>没有多人权限、审批流、账单对账与真实模型同 SHA 验收证据。</li><li>当前不是正式商用验收；完整证据包与同 SHA UI 截图仍待补。</li></ul></div>
<div class="card"><h2>入口</h2><p><code>python -m app.cli demo</code> 运行端到端样例；<code>python -m app.cli serve --port 8080</code> 启动工作台。</p></div>
<div class="card"><h2>作者与联系</h2><p>罗之之 · GitHub <a href="https://github.com/wushiyi105-jpg">@wushiyi105-jpg</a> · 15071889700</p></div>''',
        "help",
    )



def error_page(message: str, code: int = 400) -> str:
    return layout(
        "请求未完成",
        f'<div class="card"><div class="error">{esc(message)}</div><a class="button" href="/">返回项目台</a></div>',
        "dashboard",
    )


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def _json(self, code: int, payload: object, filename: str | None = None) -> None:
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def _form(self) -> dict[str, str]:
        length = min(int(self.headers.get("Content-Length", "0")), 1_000_000)
        raw = self.rfile.read(length).decode("utf-8")
        return {key: values[-1] for key, values in parse_qs(raw, keep_blank_values=True).items()}

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if path == "/":
            return self._send(200, dashboard_page())
        if path == "/projects/new":
            return self._send(200, new_project_page())
        if path == "/settings":
            notice = ""
            tone = "green"
            if query.get("saved"):
                notice = "配置已保存"
            if query.get("test", [""])[0] == "ok":
                notice = f'连接成功 · {query.get("ms", ["0"])[0]} ms'
            if query.get("test_error"):
                notice = f'连接失败：{query["test_error"][0]}'
                tone = "red"
            return self._send(200, settings_page(STORE.get_settings(), bool(query.get("saved")), notice, tone))
        if path == "/help":
            return self._send(200, help_page())
        if path == "/api/health":
            return self._json(200, {"ok": True, "product": domain.TITLE, "version": domain.VERSION})
        match = re.fullmatch(r"/projects/([a-f0-9]+)", path)
        if match:
            project = STORE.get_project(match.group(1))
            if not project:
                return self._send(404, error_page("项目不存在", 404))
            pending = None
            if query.get("pending"):
                pending = STORE.get_pending(query["pending"][0], project["id"])
            elif query.get("run"):
                candidate = STORE.get_pending(query["run"][0], project["id"])
                if candidate and candidate["status"] in {"failed", "expired"}:
                    pending = candidate
            ai_result = None
            if query.get("run"):
                run = STORE.get_ai_run(query["run"][0])
                if not run:
                    completed = STORE.get_pending(query["run"][0], project["id"])
                    if completed and completed["status"] == "completed":
                        latest = STORE.list_ai_runs(project["id"], limit=1)
                        run = latest[0] if latest else None
                if run and run["project_id"] == project["id"]:
                    ai_result = run["output"]
            model_notice = ""
            if query.get("model", [""])[0] == "missing":
                model_notice = (
                    "本次请求未调用模型：迁移计划与判断/解释/生成/观察都必须由已配置模型完成。"
                    "系统没有用规则草稿生成或覆盖正式计划；配置模型后重新发起即可。"
                )
            return self._send(
                200,
                project_page(
                    project,
                    STORE.latest_plan(project["id"]),
                    STORE.list_ai_runs(project["id"]),
                    ai_result=ai_result,
                    pending=pending,
                    model_notice=model_notice,
                ),
            )
        match = re.fullmatch(r"/projects/([a-f0-9]+)/export", path)
        if match:
            project = STORE.get_project(match.group(1))
            if not project:
                return self._send(404, error_page("项目不存在", 404))
            payload = {
                "product": domain.TITLE,
                "version": domain.VERSION,
                "project": project,
                "plan": STORE.latest_plan(project["id"]),
                "ai_runs": STORE.list_ai_runs(project["id"], 50),
            }
            return self._json(200, payload, f"upgrade-path-{project['name']}.json")
        return self._send(404, error_page("页面不存在", 404))


    def do_POST(self) -> None:
        path = urlparse(self.path).path
        form = self._form()
        try:
            if path == "/projects":
                project = STORE.create_project(domain.validate_project(form))
                return self._redirect(f"/projects/{project['id']}")
            if path == "/settings":
                STORE.save_settings(form)
                return self._redirect("/settings?saved=1")
            if path == "/settings/test":
                settings = STORE.get_settings()
                if settings.get("provider_mode") != "byok":
                    raise ValueError("当前不是 BYOK 模式，请先保存 BYOK 配置")
                try:
                    result = MODEL_CLIENT.complete(
                        base_url=str(settings["base_url"]),
                        api_key=STORE.get_api_key(),
                        model=str(settings["model_name"]),
                        messages=[
                            {"role": "system", "content": "这是连接检查。只回复 OK。"},
                            {"role": "user", "content": "OK"},
                        ],
                        max_tokens=16,
                        timeout=float(settings["timeout_seconds"]),
                    )
                except (ValueError, ModelError) as exc:
                    return self._redirect(f"/settings?test_error={quote(str(exc)[:500])}")
                return self._redirect(f"/settings?test=ok&ms={result.latency_ms}")
            match = re.fullmatch(r"/projects/([a-f0-9]+)/plan", path)
            if match:
                project = STORE.get_project(match.group(1))
                if not project:
                    raise ValueError("项目不存在")
                settings = STORE.get_settings()
                state = model_status(settings)
                if not state["ready"]:
                    # The formal migration plan is model-owned; a rule plan is
                    # never written here, even in explicit local-demo mode.
                    return self._redirect(f"/projects/{project['id']}?model=missing")
                pending = _create_plan_pending(project)
                if pending:
                    return self._redirect(f"/projects/{project['id']}?pending={pending['id']}")
                raise ValueError("计划生成预览创建失败：请检查模型配置后重试，未运行本地替代")
            match = re.fullmatch(r"/projects/([a-f0-9]+)/tasks/(\d+)/toggle", path)
            if match:
                project = STORE.get_project(match.group(1))
                plan_row = STORE.latest_plan(match.group(1))
                if not project or not plan_row:
                    raise ValueError("项目或计划不存在")
                updated = domain.toggle_task(plan_row["data"], int(match.group(2)))
                STORE.update_plan(plan_row["id"], updated)
                return self._redirect(f"/projects/{project['id']}")
            match = re.fullmatch(r"/projects/([a-f0-9]+)/ai/(judge|explain|generate)", path)
            if match:
                project = STORE.get_project(match.group(1))
                plan_row = STORE.latest_plan(match.group(1))
                if not project or not plan_row:
                    raise ValueError("请先生成迁移计划")
                capability = match.group(2)
                settings = STORE.get_settings()
                state = model_status(settings)
                if not state["ready"]:
                    if state["mode"] != "byok":
                        output = ai.run(capability, project, plan_row["data"])
                        output["provider"] = "local-demo"
                        output["model_driven"] = False
                        output["notice"] = (
                            "本地演示输出：仅用于界面预览，不是 AI 结果，也不写入迁移计划。"
                        )
                        STORE.save_ai_run(
                            project["id"],
                            plan_row["id"],
                            capability,
                            {},
                            output,
                            provider="local-demo",
                        )
                        return self._redirect(f"/projects/{project['id']}?demo=1")
                    return self._redirect(f"/projects/{project['id']}?model=missing")
                pending = _create_byok_pending(project, plan_row, capability, {})
                if pending:
                    return self._redirect(f"/projects/{project['id']}?pending={pending['id']}")
                raise ValueError("模型发送预览创建失败：请检查模型配置后重试，未运行本地替代")
            match = re.fullmatch(r"/projects/([a-f0-9]+)/observe", path)
            if match:
                project = STORE.get_project(match.group(1))
                plan_row = STORE.latest_plan(match.group(1))
                if not project or not plan_row:
                    raise ValueError("请先生成迁移计划")
                payload = {"output": form.get("output", "")}
                settings = STORE.get_settings()
                state = model_status(settings)
                if not state["ready"]:
                    if state["mode"] != "byok":
                        _, output = ai.observe(
                            project, plan_row["data"], payload["output"]
                        )
                        payload["tool_trace"] = output.get("trace", [])
                        output["provider"] = "local-demo"
                        output["model_driven"] = False
                        output["notice"] = (
                            "本地演示输出：只记录粘贴文本，不是 AI 结果，也不写入迁移计划。"
                        )
                        STORE.save_ai_run(
                            project["id"],
                            plan_row["id"],
                            "observe",
                            payload,
                            output,
                            provider="local-demo",
                        )
                        return self._redirect(f"/projects/{project['id']}?demo=1")
                    return self._redirect(f"/projects/{project['id']}?model=missing")
                _, _, trace, _ = tools.observe_flow(project, plan_row["data"], payload["output"])
                payload["tool_trace"] = trace
                pending = _create_byok_pending(project, plan_row, "observe", payload)
                if pending:
                    return self._redirect(f"/projects/{project['id']}?pending={pending['id']}")
                raise ValueError("模型发送预览创建失败：请检查模型配置后重试，未运行本地替代")
            match = re.fullmatch(r"/projects/([a-f0-9]+)/runs/([a-f0-9]+)/(confirm|cancel|fallback)", path)
            if match:
                project_id, run_id, action = match.groups()
                project = STORE.get_project(project_id)
                pending = STORE.get_pending(run_id, project_id)
                if not project or not pending:
                    raise ValueError("发送确认不存在")
                if action == "cancel":
                    if not STORE.cancel_pending(run_id, project_id):
                        raise ValueError("只有待确认的发送可以取消")
                    return self._redirect(f"/projects/{project_id}")
                if action == "fallback":
                    if pending["status"] not in {"failed", "expired"}:
                        raise ValueError("只有失败或过期的发送可以回退")
                    if pending["capability"] == "plan":
                        draft = domain.build_plan(project)
                        output = {
                            "capability": "plan",
                            "title": "迁移计划草稿",
                            "summary": draft["summary"],
                            "bullets": draft["steps"][:6],
                            "model_driven": False,
                            "provider": "local-draft",
                            "draft": True,
                            "notice": (
                                "本地规则草稿：由确定性规则生成，不是模型计划，仅供人工参考；"
                                "没有写入或覆盖迁移计划，可在配置恢复后重新生成正式计划。"
                            ),
                        }
                        if not STORE.finalize_plan_draft(run_id, project_id, output):
                            raise ValueError("发送状态已变化，未重复写入本地规则草稿")
                        return self._redirect(f"/projects/{project_id}?run={run_id}")
                    snapshot = pending.get("plan_snapshot") or {}
                    output = ai.run(
                        pending["capability"],
                        project,
                        snapshot,
                        pending["payload"],
                    )
                    output["provider"] = "local-draft"
                    output["fallback_from"] = "byok"
                    output["model_driven"] = False
                    output["notice"] = (
                        "本地辅助草稿：由确定性规则生成，仅供人工参考，不是模型结果，"
                        "也不会写入迁移计划；可在配置恢复后重新发起模型运行。"
                    )
                    finalized = STORE.finalize_pending(
                        run_id,
                        project_id,
                        pending["plan_id"],
                        pending["capability"],
                        pending["payload"],
                        output,
                        provider="local-draft",
                        plan_update=None,
                        allowed_statuses=("failed", "expired"),
                    )
                    if not finalized:
                        raise ValueError("发送状态已变化，未重复写入本地辅助草稿")
                    return self._redirect(f"/projects/{project_id}?run={run_id}")
                claimed = STORE.claim_pending(run_id, project_id)
                try:
                    api_key = STORE.decrypt_key(claimed["api_key_enc"])
                    if ai.messages_digest(claimed["messages"]) != claimed["request"].get("content_digest"):
                        raise ValueError("发送内容摘要不一致，未发送")
                    request = claimed["request"]
                    trace: list[dict[str, Any]] | None = None
                    if claimed["capability"] == "plan":
                        result = MODEL_CLIENT.complete(
                            base_url=str(request["endpoint"]),
                            api_key=api_key,
                            model=str(request["model"]),
                            messages=claimed["messages"],
                            max_tokens=int(request["max_output_tokens"]),
                            timeout=float(request["timeout_seconds"]),
                        )
                        output_digest = hashlib.sha256(result.content.encode("utf-8")).hexdigest()
                        try:
                            payload_obj = ai.parse_model_plan(result.content)
                            plan_data = domain.validate_model_plan(
                                claimed["project_snapshot"],
                                payload_obj,
                                model=str(request["model"]),
                                request_digest=str(request["content_digest"]),
                                output_digest=output_digest,
                            )
                        except ValueError as exc:
                            raise ValueError(f"模型计划未通过校验，未写入计划：{exc}") from exc
                        output = {
                            "capability": "plan",
                            "title": "迁移计划",
                            "summary": plan_data["summary"],
                            "bullets": [
                                f"模型决策 {plan_data['decision']}；规则建议 {plan_data['rule_decision']}"
                                + ("（模型覆盖规则建议）" if plan_data["model_override"] else ""),
                                f"执行步骤 {len(plan_data['steps'])} 条、任务 {len(plan_data['tasks'])} 个",
                                f"兼容性判断 {len(plan_data['compatibility'])} 个依赖",
                            ],
                            "confidence": 0.8,
                            "next_action": "按任务板执行；验证结果请用工具观察记录，不自动执行命令",
                            "model_driven": True,
                            "provider": "byok",
                            "model": str(request["model"]),
                            "decision": plan_data["decision"],
                            "rule_decision": plan_data["rule_decision"],
                            "model_override": plan_data["model_override"],
                            "request_digest": str(request["content_digest"]),
                            "output_digest": output_digest,
                        }
                        committed = STORE.commit_plan_pending(
                            run_id,
                            project_id,
                            claimed["claim_token"],
                            plan_data,
                            output,
                            provider="byok",
                            model=str(request["model"]),
                            latency_ms=result.latency_ms,
                            input_tokens=result.input_tokens,
                            output_tokens=result.output_tokens,
                        )
                        if not committed["ok"]:
                            raise ValueError(str(committed["error"]))
                        return self._redirect(f"/projects/{project_id}?run={run_id}")
                    if claimed["capability"] == "observe":

                        def complete_step(messages: list[dict[str, str]]):
                            return MODEL_CLIENT.complete(
                                base_url=str(request["endpoint"]),
                                api_key=api_key,
                                model=str(request["model"]),
                                messages=messages,
                                max_tokens=int(request["max_output_tokens"]),
                                timeout=float(request["timeout_seconds"]),
                            )

                        step = int(claimed["observe_step"])
                        plan_update, output, usage, trace, finished = ai.observe_model_step(
                            claimed["project_snapshot"],
                            claimed["plan_snapshot"],
                            str(claimed["payload"].get("output", "")),
                            claimed["trace"],
                            step,
                            complete_step,
                            messages=claimed["messages"],
                        )
                        latency_ms = usage["latency_ms"]
                        input_tokens = usage["input_tokens"]
                        output_tokens = usage["output_tokens"]
                        if not finished:
                            next_step = step + 1
                            next_messages = ai.build_observe_step_messages(
                                claimed["project_snapshot"],
                                plan_update,
                                str(claimed["payload"].get("output", "")),
                                trace,
                                next_step,
                            )
                            next_preview = ai.preview_messages(next_messages)
                            next_request = dict(request)
                            next_request["observe_step"] = next_step
                            next_request["content_digest"] = ai.messages_digest(next_messages)
                            next_request["estimated_input_tokens"] = max(
                                1,
                                sum(len(message["content"]) for message in next_messages) // 4,
                            )
                            advanced = STORE.advance_observe_pending(
                                run_id,
                                project_id,
                                claimed["claim_token"],
                                plan_snapshot=plan_update,
                                trace=trace,
                                step=next_step,
                                messages=next_messages,
                                preview=next_preview,
                                request_json=next_request,
                            )
                            if not advanced:
                                raise ValueError("发送确认状态已变化，下一步预览未保存")
                            return self._redirect(f"/projects/{project_id}?pending={run_id}")
                    else:
                        result = MODEL_CLIENT.complete(
                            base_url=str(request["endpoint"]),
                            api_key=api_key,
                            model=str(request["model"]),
                            messages=claimed["messages"],
                            max_tokens=int(request["max_output_tokens"]),
                            timeout=float(request["timeout_seconds"]),
                        )
                        plan_update = None
                        output = ai.parse_model_output(claimed["capability"], result.content)
                        latency_ms = result.latency_ms
                        input_tokens = result.input_tokens
                        output_tokens = result.output_tokens
                    output["provider"] = "byok"
                    output["model"] = request["model"]
                    output["latency_ms"] = latency_ms
                    if output.get("termination") == "step_budget":
                        # A third step that did not choose finish is a bounded
                        # stop, not an accepted observation result.  Keep its
                        # real trace in the run output but do not advance the
                        # plan on the user's behalf.
                        plan_update = None
                    finalized = STORE.finalize_pending(
                        run_id,
                        project_id,
                        claimed["plan_id"],
                        claimed["capability"],
                        claimed["payload"],
                        output,
                        claim_token=claimed["claim_token"],
                        provider="byok",
                        model=str(request["model"]),
                        latency_ms=latency_ms,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        plan_update=plan_update,
                        trace=trace,
                    )
                    if not finalized:
                        return self._redirect(f"/projects/{project_id}?run={run_id}")
                except (ValueError, ModelError) as exc:
                    STORE.fail_pending(run_id, str(exc), claim_token=claimed["claim_token"])
                    return self._redirect(f"/projects/{project_id}?run={run_id}")
                return self._redirect(f"/projects/{project_id}?run={run_id}")
        except (ValueError, ModelError) as exc:
            return self._send(400, error_page(str(exc)))
        return self._send(404, error_page("路径不存在", 404))


    def log_message(self, fmt: str, *args: object) -> None:
        return


def main(argv: list[str] | None = None) -> None:
    global STORE
    parser = argparse.ArgumentParser(description=domain.TITLE)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--db", default=None)
    args = parser.parse_args(argv)
    STORE = Store(args.db)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"{domain.TITLE} running at http://127.0.0.1:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
