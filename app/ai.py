"""Deterministic local capabilities plus bounded BYOK prompt construction.

Local output never uses a network or real key and is labelled "本地模拟" in the
UI.  BYOK prompts are built here, but no request is sent until the user
confirms the saved preview in ``app.server``.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from . import domain, tools

CAPABILITIES = [
    {"key": "judge", "label": "判断", "description": "判断是否放行、灰度或阻断"},
    {"key": "explain", "label": "解释", "description": "解释风险来源与判断依据"},
    {"key": "generate", "label": "生成", "description": "生成迁移命令与检查清单"},
    {"key": "observe", "label": "工具观察", "description": "解析测试/迁移工具输出并回写任务"},
]

SYSTEM_PROMPT = """你是 Upgrade Path 的升级迁移评审助手。你只基于用户提供的项目、依赖、迁移计划与工具输出作答，不虚构未提供的命令结果或生产数据。
必须只输出一个 JSON 对象，不要 Markdown 代码围栏，不要额外解释。JSON 字段：
- title: 不超过 60 字的标题
- summary: 不超过 300 字的结论
- bullets: 3 到 8 条字符串，给出可核验的理由或步骤
- next_action: 不超过 120 字的下一步
- code: 可选字符串；只有“生成”能力可以放迁移命令，其他能力留空
风险判断必须说明主版本、破坏性标记、依赖数量和验证状态的影响。不能把未运行的验证说成通过。"""


def _finding_lines(plan: dict[str, Any]) -> list[str]:
    findings = plan.get("findings", [])
    if not findings:
        return ["没有命中主版本、破坏性变更或组合风险规则。"]
    return [f"{item['dependency']}：{item['message']}" for item in findings]


def judge(project: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    decision = plan.get("decision", "canary")
    label = {"go": "可以进入常规发布", "canary": "只能灰度验证", "block": "先阻断并补证据"}[decision]
    score = plan.get("score", 0)
    reasons = _finding_lines(plan)[:5]
    bullets = [
        f"风险分 {score}/100，策略为 {decision}。",
        f"主版本跳跃 {domain.risk_assessment(project)['major_count']} 个，破坏性标记 {domain.risk_assessment(project)['breaking_count']} 个。",
        "验证状态为 " + plan.get("verification", {}).get("status", "not_run") + "。",
    ]
    return {
        "capability": "judge",
        "title": "升级判断",
        "summary": f"{project['name']}：{label}",
        "bullets": bullets + reasons,
        "confidence": 0.86 if score >= 40 else 0.78,
        "next_action": "先补齐阻断证据" if decision == "block" else "按任务板推进灰度",
    }


def explain(project: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    deps = project.get("dependencies", [])
    bullets = [
        f"本次从 {project['current_version']} 升到 {project['target_version']}，共 {len(deps)} 个依赖对象。",
        "风险不是由版本号单独决定：主版本、破坏性标记、依赖数量和验证状态会一起进入评分。",
    ]
    bullets += _finding_lines(plan)[:6]
    if plan.get("verification", {}).get("status") != "pass":
        bullets.append("当前还没有通过的工具观察，不能把计划状态当成验证通过。")
    return {
        "capability": "explain",
        "title": "风险解释",
        "summary": f"为什么是 {plan.get('score', 0)} 分：{len(plan.get('findings', []))} 条风险证据",
        "bullets": bullets,
        "confidence": 0.82,
        "next_action": "逐条补证据，而不是只看总分",
    }


def generate(project: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    manager = project.get("package_manager", "pip")
    commands: list[str] = []
    for dep in project.get("dependencies", []):
        name = dep["name"]
        target = dep["target_version"]
        if manager in {"npm", "pnpm", "yarn"}:
            tool = {"npm": "npm install", "pnpm": "pnpm add", "yarn": "yarn add"}[manager]
            commands.append(f"{tool} {name}@{target}")
        elif manager in {"poetry"}:
            commands.append(f"poetry add {name}=={target}")
        else:
            commands.append(f"python -m pip install -U '{name}=={target}'")
    if not commands:
        commands.append("# 先补充依赖或 API 变更对象")
    checklist = [
        "在一个独立分支完成升级，提交锁文件差异",
        "先跑契约测试，再跑完整回归；失败时保留最小复现",
        "准备回滚提交与数据库快照，禁止直接覆盖生产数据",
        "灰度 5% 观察错误率、P95 延迟与业务成功率",
        "达到阈值立即回滚，并把失败输出交给工具观察能力",
    ]
    return {
        "capability": "generate",
        "title": "迁移生成",
        "summary": f"为 {project['name']} 生成 {len(commands)} 条升级命令与 {len(checklist)} 项检查",
        "bullets": commands + checklist,
        "code": "\n".join(commands),
        "confidence": 0.74,
        "next_action": "复制命令到独立分支执行，不要在本机生产环境直接跑",
    }


def observe(project: dict[str, Any], plan: dict[str, Any], output: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run the registered read-only observation tools, then choose the next step.

    The trace is deliberately kept in the result so the page can show which
    business tool was called, what it returned, and why the next action changed.
    """
    updated, observation, trace, next_action = tools.observe_flow(project, plan, output)
    result = {
        "capability": "observe",
        "title": "工具观察",
        "summary": observation["summary"],
        "bullets": observation["notes"] or ["没有可展示的输出行"],
        "confidence": 0.9 if observation["status"] == "pass" else 0.7,
        "next_action": next_action,
        "next_tool": trace[-1]["tool"] if trace else "",
        "trace": trace,
    }
    return updated, result


def run(capability: str, project: dict[str, Any], plan: dict[str, Any], payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = payload or {}
    if capability == "judge":
        return judge(project, plan)
    if capability == "explain":
        return explain(project, plan)
    if capability == "generate":
        return generate(project, plan)
    if capability == "observe":
        _, result = observe(project, plan, str(payload.get("output", "")))
        return result
    raise ValueError("未知能力")


def build_remote_messages(
    capability: str,
    project: dict[str, Any],
    plan: dict[str, Any],
    payload: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Build a bounded, redacted prompt for one BYOK capability run."""
    payload = payload or {}
    if capability not in {item["key"] for item in CAPABILITIES}:
        raise ValueError("未知能力")
    context = {
        "capability": capability,
        "project": {
            "name": project.get("name"),
            "repo": project.get("repo"),
            "package_manager": project.get("package_manager"),
            "current_version": project.get("current_version"),
            "target_version": project.get("target_version"),
            "notes": project.get("notes", ""),
            "dependencies": project.get("dependencies", []),
        },
        "plan": {
            "score": plan.get("score"),
            "risk": plan.get("risk"),
            "decision": plan.get("decision"),
            "summary": plan.get("summary"),
            "findings": plan.get("findings", [])[:12],
            "tasks": plan.get("tasks", [])[:24],
            "verification": plan.get("verification", {}),
        },
    }
    if capability == "observe":
        context["tool_output"] = str(payload.get("output", ""))[:20000]
    instructions = {
        "judge": "判断当前计划应 go、canary 还是 block，并给出依据。",
        "explain": "解释风险分与阻断证据，不要只复述总分。",
        "generate": "生成可复制的升级命令与迁移检查清单，命令只供展示。",
        "observe": "只根据粘贴的工具输出和已登记只读工具的结果判断验证状态与下一步，不执行命令，不调用未登记工具。",
    }[capability]
    raw = json.dumps(context, ensure_ascii=False)
    if len(raw) > 24000:
        raw = raw[:24000] + "…[上下文已截断]"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": instructions + "\n\n输入 JSON：\n" + raw},
    ]


def messages_digest(messages: list[dict[str, str]]) -> str:
    """Return the immutable digest of the exact messages that will be sent."""
    canonical = json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def preview_messages(messages: list[dict[str, str]]) -> str:
    """Return the full, untruncated content shown before confirmation.

    The caller must send exactly these messages.  The page shows the full text in
    a scrollable details block and the request stores ``messages_digest``; a
    preview that is shortened would make the user unable to inspect the tail.
    """
    parts: list[str] = []
    for message in messages:
        parts.append(f"[{message.get('role', 'unknown')}]\n{message.get('content', '')}")
    return "\n\n".join(parts)


def parse_model_output(capability: str, content: str) -> dict[str, Any]:
    """Parse a confirmed model response into the UI's bounded output shape."""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].lstrip()
    start, end = text.find("{"), text.rfind("}")
    payload: dict[str, Any] = {}
    if start >= 0 and end > start:
        try:
            candidate = json.loads(text[start : end + 1])
            if isinstance(candidate, dict):
                payload = candidate
        except json.JSONDecodeError:
            payload = {}
    bullets = payload.get("bullets")
    clean_bullets = (
        [str(item)[:1000] for item in bullets[:10]]
        if isinstance(bullets, list)
        else [text[:1000]] if text else ["模型没有返回可展示内容。"]
    )
    title = payload.get("title")
    summary = payload.get("summary")
    next_action = payload.get("next_action")
    code = payload.get("code")
    result = {
        "capability": capability,
        "title": str(title)[:120] if isinstance(title, str) and title else {"judge": "升级判断", "explain": "风险解释", "generate": "迁移生成", "observe": "工具观察"}[capability],
        "summary": str(summary)[:1200] if isinstance(summary, str) and summary else text[:1200],
        "bullets": clean_bullets,
        "confidence": 0.7,
        "next_action": str(next_action)[:300] if isinstance(next_action, str) and next_action else "人工复核模型输出后再执行",
    }
    if isinstance(code, str) and code.strip():
        result["code"] = code[:12000]
    return result
