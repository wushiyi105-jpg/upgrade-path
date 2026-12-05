from __future__ import annotations

import argparse
import html
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import ai, domain
from .store import Store

STORE: Store | None = None


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _fmt_date(value: str) -> str:
    return value.replace("T", " ")[:16] if value else "—"


def _badge(text: str, tone: str = "slate") -> str:
    return f'<span class="badge {esc(tone)}">{esc(text)}</span>'


def _risk_tone(risk: str) -> str:
    return {"high": "red", "medium": "amber", "low": "green"}.get(risk, "slate")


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
*{{box-sizing:border-box}} body{{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}}
.shell{{display:grid;grid-template-columns:230px minmax(0,1fr);min-height:100vh}}
.side{{background:#101828;color:#e4e7ec;padding:24px 18px;position:sticky;top:0;height:100vh}}
.brand{{display:flex;gap:10px;align-items:center;margin-bottom:30px}} .mark{{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,#7f56d9,#165dff);display:grid;place-items:center;font-weight:800;color:#fff}}
.brand b{{font-size:16px}} .brand small{{display:block;color:#98a2b3;font-size:11px;margin-top:2px}}
.nav-link{{display:block;color:#cbd5e1;text-decoration:none;padding:10px 12px;border-radius:9px;margin:5px 0}} .nav-link:hover,.nav-link.active{{background:#1d2939;color:#fff}}
.side-note{{position:absolute;bottom:22px;left:18px;right:18px;color:#98a2b3;font-size:12px;line-height:1.5}}
.main{{padding:28px 34px 50px;max-width:1280px;width:100%;margin:0 auto}}
.top{{display:flex;justify-content:space-between;gap:18px;align-items:flex-start;margin-bottom:20px}} h1{{font-size:27px;margin:0 0 5px}} h2{{font-size:20px;margin:0 0 12px}} h3{{font-size:15px;margin:18px 0 8px}}
.tag{{color:var(--muted);margin:0}} .muted{{color:var(--muted)}} .card{{background:#fff;border:1px solid var(--line);border-radius:16px;padding:20px;margin:14px 0;box-shadow:0 8px 24px #1018280a}}
.grid{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}} .two{{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(300px,.65fr);gap:16px}}
.metric{{font-size:28px;font-weight:750;margin:2px 0}} .metric-label{{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}}
.badge{{display:inline-block;padding:3px 9px;border-radius:999px;font-size:12px;font-weight:650;background:#eef2f6;color:#344054}} .badge.red{{background:#fee4e2;color:var(--red)}} .badge.amber{{background:#fef0c7;color:var(--amber)}} .badge.green{{background:#dcfae6;color:var(--green)}} .badge.blue{{background:#e0eaff;color:#175cd3}}
table{{width:100%;border-collapse:collapse}} th,td{{text-align:left;padding:11px 10px;border-bottom:1px solid var(--line);vertical-align:top}} th{{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}} tr:last-child td{{border-bottom:0}}
a{{color:var(--brand)}} .button,button{{display:inline-block;background:var(--brand);color:#fff;border:0;border-radius:9px;padding:10px 14px;font:inherit;font-weight:650;cursor:pointer;text-decoration:none}} button.secondary,.button.secondary{{background:#475467}} button.ghost{{background:#fff;color:var(--ink);border:1px solid var(--line)}} button.danger{{background:var(--red)}}
form.inline{{display:inline}} label{{display:block;margin:12px 0 6px;font-weight:650;font-size:13px}} input,textarea,select{{width:100%;box-sizing:border-box;padding:10px 11px;border:1px solid #cfd4dc;border-radius:9px;font:inherit;background:#fff}} textarea{{min-height:92px;resize:vertical}}
.row{{display:grid;grid-template-columns:1fr 1fr;gap:14px}} .actions{{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}} .empty{{padding:28px;text-align:center;color:var(--muted);border:1px dashed #cfd4dc;border-radius:12px;background:#fcfcfd}}
.riskbar{{height:10px;background:#eaecf0;border-radius:999px;overflow:hidden;margin:8px 0 4px}} .riskbar span{{display:block;height:100%;background:linear-gradient(90deg,#12b76a,#f79009,#f04438);border-radius:999px}}
pre{{white-space:pre-wrap;word-break:break-word;background:#101828;color:#e4e7ec;padding:14px;border-radius:11px;overflow:auto;font-size:13px}} code{{font-family:ui-monospace,SFMono-Regular,Consolas,monospace}}
.task{{display:flex;gap:10px;align-items:flex-start;padding:9px 0;border-bottom:1px solid #f2f4f7}} .task:last-child{{border-bottom:0}} .task form{{margin:0}} .check{{width:18px;height:18px;border-radius:5px;border:1px solid #98a2b3;display:grid;place-items:center;font-size:12px;margin-top:2px}} .done .check{{background:#12b76a;color:#fff;border-color:#12b76a}} .blocked{{color:var(--red)}}
.phase{{font-size:12px;color:var(--muted);margin:16px 0 4px;text-transform:uppercase;letter-spacing:.05em}}
.ai-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}} .ai-card{{border:1px solid var(--line);border-radius:12px;padding:12px;background:#fcfcfd}} .ai-card b{{display:block;margin-bottom:2px}} .ai-card p{{margin:0;color:var(--muted);font-size:12px}} .ai-card form{{margin-top:9px}}
.output{{border-left:4px solid var(--brand);background:#f5f8ff;padding:12px 14px;border-radius:8px;margin:12px 0}} .output ul{{margin:8px 0;padding-left:20px}}
.footer{{color:#98a2b3;font-size:12px;margin-top:34px}} .error{{background:#fff1f0;border:1px solid #fecdca;color:#912018;padding:11px 13px;border-radius:9px;margin:10px 0}}
@media(max-width:900px){{.shell{{grid-template-columns:1fr}}.side{{position:relative;height:auto;display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:15px}}.brand{{width:100%;margin:0 0 8px}}.nav-link{{margin:0}}.side-note{{display:none}}.main{{padding:20px 16px 36px}}.grid{{grid-template-columns:1fr 1fr}}.two{{grid-template-columns:1fr}}.row{{grid-template-columns:1fr}}}}
@media(max-width:520px){{.grid,.ai-grid{{grid-template-columns:1fr}}h1{{font-size:23px}}th:nth-child(3),td:nth-child(3){{display:none}}}}
</style></head><body><div class="shell"><aside class="side">
<div class="brand"><div class="mark">UP</div><div><b>{esc(domain.TITLE)}</b><small>dependency migration desk</small></div></div>
{links}<div class="side-note">本地工作台<br>SQLite 持久化 · 模型能力为本地模拟<br>不做生产环境自动执行</div>
</aside><main class="main"><div class="top"><div><h1>{esc(title)}</h1><p class="tag">{esc(domain.TAGLINE)}</p></div><a class="button ghost" href="/projects/new">+ 新建升级</a></div>{body}
<div class="footer">Upgrade Path 0.2.0 · 原创项目 · 作者 罗之之 · GitHub @wushiyi105-jpg · 15071889700 · 仅本地/CI 模拟，不声称正式验收</div></main></div></body></html>'''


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
<div class="card"><h2>最近能力运行</h2><ul>{run_items}</ul><p class="muted">判断 / 解释 / 生成 / 工具观察均为本地确定性实现，CI 不调用真实模型。</p></div></div>''',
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


def project_page(project: dict, plan_row: dict | None, runs: list[dict], ai_result: dict | None = None) -> str:
    dependencies = project.get("dependencies", [])
    dep_rows = "".join(
        f'<tr><td><b>{esc(d["name"])}</b></td><td>{esc(d["current_version"])} → {esc(d["target_version"])}</td>'
        f'<td>{_badge(d.get("upgrade_type", "patch"), "red" if d.get("upgrade_type") == "major" else "amber" if d.get("upgrade_type") == "minor" else "green")}</td>'
        f'<td>{_badge("已标记破坏性" if d.get("breaking") else "未标记", "red" if d.get("breaking") else "slate")}</td></tr>'
        for d in dependencies
    ) or '<tr><td colspan="4" class="muted">没有依赖对象；计划会提示补充。</td></tr>'
    if plan_row:
        plan = plan_row["data"]
        progress = domain.task_progress(plan)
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
<div class="riskbar"><span style="width:{min(100, int(plan.get("score", 0)))}%"></span></div>
<div style="display:flex;justify-content:space-between"><span class="muted">风险 {int(plan.get("score", 0))}/100</span><span class="muted">任务 {progress["done"]}/{progress["total"]} 完成 · {progress["blocked"]} 阻断</span></div>
<div class="two"><div><h3>风险证据</h3><ul>{findings}</ul><h3>执行步骤</h3><ol>{"".join(f"<li>{esc(s)}</li>" for s in plan.get("steps", []))}</ol></div>
<div><h3>验证状态</h3><p>{esc(verification_text)}</p><p class="muted">工具观察只记录粘贴的输出，不自动执行命令。</p></div></div></div>
<div class="card"><h2>迁移任务板</h2>{task_html or '<div class="empty">还没有任务</div>'}</div>'''
    else:
        plan_html = '<div class="card empty"><b>还没有迁移计划</b><p>根据依赖列表生成风险判断、执行步骤和任务板。</p><form method="post" action="/projects/' + esc(project["id"]) + '/plan"><button type="submit">生成迁移计划</button></form></div>'
    run_items = "".join(
        f'<li><b>{esc(r["output"].get("title", r["capability"]))}</b> · {esc(_fmt_date(r["created_at"]))}<br><span class="muted">{esc(r["output"].get("summary", ""))}</span></li>'
        for r in runs[:6]
    ) or "<li>还没有运行能力</li>"
    ai_html = ""
    if ai_result:
        bullets = "".join(f"<li>{esc(item)}</li>" for item in ai_result.get("bullets", []))
        code = f'<pre>{esc(ai_result["code"])}</pre>' if ai_result.get("code") else ""
        ai_html = f'<div class="output"><b>{esc(ai_result.get("title", "能力输出"))}</b> {_badge("本地模拟", "blue")}<p>{esc(ai_result.get("summary", ""))}</p><ul>{bullets}</ul>{code}<p class="muted">下一步：{esc(ai_result.get("next_action", ""))}</p></div>'
    return layout(
        project["name"],
        f'''<div class="card"><div style="display:flex;justify-content:space-between;gap:16px;align-items:flex-start;flex-wrap:wrap">
<div><div class="muted"><a href="/">← 项目台</a> / {esc(project["repo"] or "本地项目")}</div><h2 style="font-size:24px;margin:8px 0 4px">{esc(project["name"])}</h2>
<p class="muted">{esc(project["current_version"])} → {esc(project["target_version"])} · {esc(project["package_manager"])} · 更新于 {esc(_fmt_date(project["updated_at"]))}</p></div>
<div class="actions"><a class="button ghost" href="/projects/{esc(project["id"])}/export">导出 JSON</a>
<form method="post" action="/projects/{esc(project["id"])}/plan"><button type="submit">{"重新生成计划" if plan_row else "生成迁移计划"}</button></form></div></div>
{f'<p>{esc(project["notes"])}</p>' if project.get("notes") else ""}</div>
<div class="two"><div class="card"><h2>依赖与 API 变更</h2><table><thead><tr><th>对象</th><th>版本</th><th>类型</th><th>破坏性</th></tr></thead><tbody>{dep_rows}</tbody></table></div>
<div class="card"><h2>能力工作台</h2><div class="ai-grid">
<div class="ai-card"><b>判断</b><p>是否放行、灰度或阻断</p><form method="post" action="/projects/{esc(project["id"])}/ai/judge"><button>运行判断</button></form></div>
<div class="ai-card"><b>解释</b><p>解释风险分与证据</p><form method="post" action="/projects/{esc(project["id"])}/ai/explain"><button>运行解释</button></form></div>
<div class="ai-card"><b>生成</b><p>命令与迁移检查清单</p><form method="post" action="/projects/{esc(project["id"])}/ai/generate"><button>运行生成</button></form></div>
<div class="ai-card"><b>工具观察</b><p>粘贴测试/迁移输出</p><form method="post" action="/projects/{esc(project["id"])}/observe"><textarea name="output" rows="3" placeholder="PASS test_contract&#10;FAIL test_serializer"></textarea><button>记录观察</button></form></div>
</div><p class="muted">四项能力均使用本地确定性回退，不发送密钥、不调用外部模型。</p></div></div>
{ai_html}{plan_html}
<div class="two"><div class="card"><h2>能力运行记录</h2><ul>{run_items}</ul></div>
<div class="card"><h2>边界与下一步</h2><p>这个版本覆盖项目、依赖、风险、计划、任务板和四项能力；还没有接真实模型、多人权限与生产执行器。</p><a href="/help">查看完整边界 →</a></div></div>''',
        "dashboard",
    )


def settings_page(settings: dict, saved: bool = False) -> str:
    return layout(
        "模型与边界",
        f'''<div class="card"><h2>能力配置</h2>{'<div class="badge green">已保存</div>' if saved else ''}
<form method="post" action="/settings">
<div class="row"><div><label>运行模式</label><select name="provider_mode"><option value="local-simulation" {"selected" if settings.get("provider_mode") == "local-simulation" else ""}>本地模拟（当前唯一可运行模式）</option><option value="byok-placeholder" {"selected" if settings.get("provider_mode") == "byok-placeholder" else ""}>BYOK 占位（不执行）</option></select></div>
<div><label>模型名称</label><input name="model_name" value="{esc(settings.get("model_name", ""))}" placeholder="upgrade-path-local"></div></div>
<div><label>兼容端点（仅记录，不请求）</label><input name="base_url" value="{esc(settings.get("base_url", ""))}" placeholder="https://example.com/v1"></div>
<div><label>密钥提示（不要填真实 Key）</label><input name="key_hint" value="{esc(settings.get("key_hint", ""))}" placeholder="sk-…仅用于界面识别"></div>
<label>边界说明</label><textarea name="note" rows="4">{esc(settings.get("note", ""))}</textarea>
<div class="actions"><button type="submit">保存配置</button></div></form></div>
<div class="card"><h2>为什么现在不接真实模型</h2><p>本仓阶段目标是先把业务对象、持久化、四项能力接口和 CI 行为跑通。真实模型需要用户自己的 Key、服务端加密、发送范围确认、预算与失败恢复；这些不能在未确认的情况下用占位实现冒充完成。</p><p class="muted">当前所有能力输出都来自 <code>app/ai.py</code> 的确定性规则，并在页面标注“本地模拟”。</p></div>''',
        "settings",
    )


def help_page() -> str:
    return layout(
        "使用说明",
        '''<div class="card"><h2>一条主流程</h2><ol><li>新建项目，填写版本路径与依赖列表。</li><li>生成迁移计划，查看风险分、阻断项和六阶段任务板。</li><li>运行判断/解释/生成，得到可执行命令与证据说明。</li><li>把测试或迁移工具输出粘贴到“工具观察”，任务板会按通过/失败更新。</li><li>导出 JSON，留作评审或交接。</li></ol></div>
<div class="card"><h2>明确边界</h2><ul><li>不做生产环境自动升级，不执行用户粘贴的命令。</li><li>四项能力是本地确定性模拟，不调用真实模型、不消耗 Key。</li><li>没有多人权限、审批流、真实模型预算与并发控制。</li><li>当前不是正式商用验收；完整证据包与同 SHA UI 截图仍待补。</li></ul></div>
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
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, dashboard_page())
        if path == "/projects/new":
            return self._send(200, new_project_page())
        if path == "/settings":
            return self._send(200, settings_page(STORE.get_settings()))
        if path == "/help":
            return self._send(200, help_page())
        if path == "/api/health":
            return self._json(200, {"ok": True, "product": domain.TITLE, "version": "0.2.0"})
        match = re.fullmatch(r"/projects/([a-f0-9]+)", path)
        if match:
            project = STORE.get_project(match.group(1))
            if not project:
                return self._send(404, error_page("项目不存在", 404))
            return self._send(
                200,
                project_page(project, STORE.latest_plan(project["id"]), STORE.list_ai_runs(project["id"])),
            )
        match = re.fullmatch(r"/projects/([a-f0-9]+)/export", path)
        if match:
            project = STORE.get_project(match.group(1))
            if not project:
                return self._send(404, error_page("项目不存在", 404))
            payload = {
                "product": domain.TITLE,
                "version": "0.2.0",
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
                return self._send(200, settings_page(STORE.get_settings(), True))
            match = re.fullmatch(r"/projects/([a-f0-9]+)/plan", path)
            if match:
                project = STORE.get_project(match.group(1))
                if not project:
                    raise ValueError("项目不存在")
                STORE.save_plan(project["id"], domain.build_plan(project))
                return self._redirect(f"/projects/{project['id']}")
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
                output = ai.run(match.group(2), project, plan_row["data"])
                STORE.save_ai_run(project["id"], plan_row["id"], match.group(2), {}, output)
                return self._redirect(f"/projects/{project['id']}")
            match = re.fullmatch(r"/projects/([a-f0-9]+)/observe", path)
            if match:
                project = STORE.get_project(match.group(1))
                plan_row = STORE.latest_plan(match.group(1))
                if not project or not plan_row:
                    raise ValueError("请先生成迁移计划")
                updated, output = ai.observe(project, plan_row["data"], form.get("output", ""))
                STORE.update_plan(plan_row["id"], updated)
                STORE.save_ai_run(project["id"], plan_row["id"], "observe", {"output": form.get("output", "")}, output)
                return self._redirect(f"/projects/{project['id']}")
        except ValueError as exc:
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
