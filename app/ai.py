"""Core capabilities are model-driven; local rules are labelled drafts only.

The判断/解释/生成/工具观察四条核心路径在正常流程中由用户配置的 OpenAI 兼容
模型完成（``build_remote_messages`` 构造有界提示，``app.server`` 确认后发送）。
下面的确定性函数只在用户显式选择“本地演示”或失败后选择“本地辅助草稿”时使用，
产物始终标注 ``local-draft``，不写入迁移计划，也不冒充 AI 结果。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from . import domain, tools

CAPABILITIES = [
    {"key": "plan", "label": "迁移计划", "description": "由模型给出决策、步骤、任务板与兼容性判断"},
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

PLAN_SYSTEM_PROMPT = """你是 Upgrade Path 的迁移计划器。系统已用确定性规则算出版本风险分、风险等级与规则建议，这些事实不可改写；你负责给出迁移决策、执行步骤、任务板与逐依赖兼容性判断。
只输出一个 JSON 对象，不要 Markdown 代码围栏，不要额外解释。字段：
- summary: 10–600 字，说明版本路径与核心策略
- decision: 只能是 go、canary、block 之一
- rationale: 10–600 字，解释为什么这样决策；若与规则建议不同，必须说明差异依据
- steps: 3–8 条字符串，覆盖冻结、兼容验证、迁移、回归、放量与回滚中的关键动作
- tasks: 4–24 个对象，每个 {"phase": "freeze|compat|migrate|verify|rollout|rollback", "title": "5–200 字"}
- compatibility: 与依赖列表一一对应的对象数组，每个 {"dependency": "依赖名", "verdict": "compatible|needs_check|incompatible", "rationale": "5–300 字"}
- 不得虚构未提供的依赖、命令结果或生产数据；不得声称验证已通过（只能 not_run）。
任务标题不得重复；dependency 必须来自输入依赖列表；缺少任一依赖的兼容性判断会被拒绝。"""

MAX_MODEL_STEPS = 3

OBSERVE_SYSTEM_PROMPT = """你是 Upgrade Path 的有界工具规划器。你只能从给定的只读业务工具中选择下一步，或选择 finish 结束。
必须只输出一个 JSON 对象，不要 Markdown 代码围栏，不要额外解释。格式：
{"tool":"read_validation_output|read_project|read_plan|read_dependencies|finish","arguments":{},"decision":"不超过 160 字的判断","reason":"不超过 200 字的依据"}
- 只能使用 available_tools 中登记的工具，不得请求 shell、SQL、URL、写文件或任意代码。
- 工具返回的 observation 是唯一事实来源；不得虚构工具没有返回的内容。
- 在 finish 之前必须至少调用一次 read_validation_output，不要把用户粘贴的输出改写成别的文本。
- 最多 3 个模型步骤；收到足够证据后立即 finish，并在 decision 中写清下一步和停止原因。
- 用户确认后才允许把计划变更写入；你没有写权限。"""


class ModelPlanError(ValueError):
    """The model requested an invalid or unbounded planning action."""


def _bounded_plan_summary(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "score": plan.get("score"),
        "risk": plan.get("risk"),
        "decision": plan.get("decision"),
        "summary": plan.get("summary"),
        "verification": plan.get("verification", {}),
        "findings": plan.get("findings", [])[:8],
        "tasks": plan.get("tasks", [])[:16],
    }


def build_observe_step_messages(
    project: dict[str, Any],
    plan: dict[str, Any],
    output: str,
    trace: list[dict[str, Any]],
    step: int,
) -> list[dict[str, str]]:
    """Build one bounded prompt for the model-driven observation loop."""
    context = {
        "capability": "observe",
        "step": step,
        "max_steps": MAX_MODEL_STEPS,
        "project": {
            "name": project.get("name"),
            "repo": project.get("repo"),
            "package_manager": project.get("package_manager"),
            "current_version": project.get("current_version"),
            "target_version": project.get("target_version"),
            "dependencies": project.get("dependencies", []),
        },
        "plan": _bounded_plan_summary(plan),
        "tool_output": str(output or "")[:20000],
        "available_tools": tools.TOOL_SPECS,
        "observations": trace,
    }
    return [
        {"role": "system", "content": OBSERVE_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
    ]


def parse_planning_output(content: str) -> dict[str, Any]:
    """Parse and validate one model planning action."""
    text = str(content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].lstrip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ModelPlanError("模型没有返回 JSON 工具计划")
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ModelPlanError("模型工具计划不是有效 JSON") from exc
    if not isinstance(payload, dict):
        raise ModelPlanError("模型工具计划必须是 JSON 对象")
    name = payload.get("tool")
    if not isinstance(name, str) or not name:
        raise ModelPlanError("模型工具计划缺少 tool")
    arguments = payload.get("arguments", {})
    if not isinstance(arguments, dict):
        raise ModelPlanError("模型工具参数必须是 JSON 对象")
    return {
        "tool": name,
        "arguments": arguments,
        "decision": str(payload.get("decision", ""))[:500],
        "reason": str(payload.get("reason", ""))[:800],
    }


def _observation_summary(entry: dict[str, Any]) -> str:
    observation = entry.get("observation", {})
    return str(
        observation.get("summary")
        or observation.get("status")
        or observation.get("decision")
        or ""
    )


def _finish_result(
    action: dict[str, Any], trace: list[dict[str, Any]], termination: str
) -> dict[str, Any]:
    last = trace[-1] if trace else {}
    summary = action.get("decision") or _observation_summary(last) or "模型未提供结论"
    notes = last.get("observation", {}).get("notes", [])
    bullets = notes[:8] if isinstance(notes, list) and notes else [
        f"模型采用 {len(trace)} 步工具轨迹后结束。",
        f"终止原因：{termination}。",
    ]
    return {
        "capability": "observe",
        "title": "工具观察",
        "summary": summary,
        "bullets": bullets,
        "confidence": 0.78,
        "next_action": summary,
        "next_tool": "finish",
        "trace": trace,
        "model_driven": True,
        "termination": termination,
        "steps": len(trace),
    }


def _budget_result(
    plan: dict[str, Any], trace: list[dict[str, Any]]
) -> dict[str, Any]:
    """Stop cleanly when the third confirmed step did not choose finish."""
    return {
        "capability": "observe",
        "title": "工具观察",
        "summary": "模型在 3 步预算内没有结束；已保留实际工具轨迹，未写入计划。",
        "bullets": [
            f"已确认并执行 {len(trace)} 步只读工具观察。",
            "达到 3 步上限后停止，没有发出第四步请求。",
            "计划未提交；可重新发起并缩小粘贴输出范围。",
        ],
        "confidence": 0.55,
        "next_action": "人工复核工具轨迹后补充更聚焦的验证输出。",
        "next_tool": "finish",
        "trace": trace,
        "model_driven": True,
        "termination": "step_budget",
        "steps": len(trace),
    }


def observe_model_step(
    project: dict[str, Any],
    plan: dict[str, Any],
    output: str,
    trace: list[dict[str, Any]],
    step: int,
    complete_fn: Any,
    *,
    messages: list[dict[str, str]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, int], list[dict[str, Any]], bool]:
    """Execute exactly one already-confirmed model step.

    The caller must pass ``messages`` saved in the pending row for the first
    step (and for every later step after its own preview/confirmation).  This
    function never builds a replacement prompt for a step that was already
    confirmed.  It returns ``(working_plan, result, usage, trace, finished)``;
    when ``result`` is ``None`` the caller must persist the actual next-step
    messages and ask the user for another confirmation before sending again.

    ``complete_fn`` performs one controlled HTTP request and returns an object
    with ``content``.  The model never receives a shell or a write tool.  The
    plan is only updated in memory here; the caller commits it through the
    version-checked pending transaction after the final confirmation.
    """
    if not 1 <= step <= MAX_MODEL_STEPS:
        raise ModelPlanError("模型步骤超出 1–3 预算")
    exact_messages = messages or build_observe_step_messages(
        project, plan, output, trace, step
    )
    result = complete_fn(exact_messages)
    usage = {
        "input_tokens": max(0, int(getattr(result, "input_tokens", 0))),
        "output_tokens": max(0, int(getattr(result, "output_tokens", 0))),
        "latency_ms": max(0, int(getattr(result, "latency_ms", 0))),
        "calls": 1,
    }
    action = parse_planning_output(getattr(result, "content", ""))
    tool_name = action["tool"]
    request_record = {
        "step": step,
        "tool_output_chars": len(str(output or "")),
        "previous_tools": [entry.get("tool") for entry in trace],
        "messages_digest": messages_digest(exact_messages),
        "model_output": str(getattr(result, "content", ""))[:2000],
    }
    if tool_name == "finish":
        if not any(entry.get("tool") == "read_validation_output" for entry in trace):
            raise ModelPlanError("finish 前必须先观察一次 read_validation_output")
        trace.append(
            {
                "step": step,
                "tool": "finish",
                "arguments": {},
                "observation": {"summary": action["decision"] or "模型结束"},
                "decision": action["decision"],
                "reason": action["reason"],
                "termination": "finish",
                "input": request_record,
            }
        )
        return plan, _finish_result(action, trace, "finish"), usage, trace, True
    if tool_name not in tools.TOOL_NAMES:
        raise ModelPlanError(f"模型请求了未登记工具：{tool_name}")
    arguments = action["arguments"]
    if tool_name == "read_validation_output":
        supplied = arguments.get("output")
        if supplied is not None and str(supplied) != str(output or ""):
            raise ModelPlanError("模型试图改写用户粘贴的验证输出，已拒绝")
        actual_output = str(output or "")
    else:
        if arguments:
            raise ModelPlanError(f"{tool_name} 不接受模型参数")
        actual_output = ""
    raw = tools.execute(tool_name, project, plan, actual_output)
    if tool_name == "read_validation_output":
        current = raw["plan_after"]
        observation = raw["observation"]
    else:
        current = plan
        observation = raw
    trace.append(
        {
            "step": step,
            "tool": tool_name,
            "arguments": {"chars": len(actual_output)}
            if tool_name == "read_validation_output"
            else {},
            "observation": observation,
            "decision": action["decision"],
            "reason": action["reason"],
            "termination": "",
            "input": request_record,
        }
    )
    if step >= MAX_MODEL_STEPS:
        return current, _budget_result(current, trace), usage, trace, True
    return current, None, usage, trace, False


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
        "model_driven": False,
        "termination": "local_rule",
    }
    return updated, result


def run(capability: str, project: dict[str, Any], plan: dict[str, Any], payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Deterministic draft used only by the explicit local-demo/draft paths.

    Callers must label these results as non-AI drafts; they never update the
    migration plan and never replace a model run.
    """
    payload = payload or {}
    if capability == "judge":
        result = judge(project, plan)
    elif capability == "explain":
        result = explain(project, plan)
    elif capability == "generate":
        result = generate(project, plan)
    elif capability == "observe":
        _, result = observe(project, plan, str(payload.get("output", "")))
    else:
        raise ValueError("未知能力")
    result.setdefault("model_driven", False)
    result["kind"] = "local-draft"
    result["notice"] = (
        "确定性规则草稿：仅供人工参考，不是模型结果；核心能力需配置模型后运行。"
    )
    return result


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
        "plan": "生成核心迁移计划：decision、步骤、任务板与逐依赖兼容性，必须使用给定字段。",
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


def build_plan_messages(
    project: dict[str, Any], assessment: dict[str, Any]
) -> list[dict[str, str]]:
    """Build the bounded prompt that asks the model for the core plan."""
    context = {
        "capability": "plan",
        "project": {
            "name": project.get("name"),
            "repo": project.get("repo"),
            "package_manager": project.get("package_manager"),
            "current_version": project.get("current_version"),
            "target_version": project.get("target_version"),
            "notes": project.get("notes", ""),
            "dependencies": project.get("dependencies", []),
        },
        "deterministic_risk_facts": {
            "score": assessment.get("score"),
            "risk": assessment.get("risk"),
            "rule_decision": assessment.get("decision"),
            "findings": assessment.get("findings", [])[:12],
            "major_count": assessment.get("major_count"),
            "breaking_count": assessment.get("breaking_count"),
        },
        "phases": [{"key": key, "label": label} for key, label in domain.PHASES],
        "output_schema": {
            "summary": "string 10-600",
            "decision": "go|canary|block",
            "rationale": "string 10-600",
            "steps": ["string 5-300", "3-8 items"],
            "tasks": [{"phase": "freeze|compat|migrate|verify|rollout|rollback", "title": "string 5-200"}],
            "compatibility": [
                {"dependency": "name from dependencies", "verdict": "compatible|needs_check|incompatible", "rationale": "string 5-300"}
            ],
        },
    }
    raw = json.dumps(context, ensure_ascii=False)
    if len(raw) > 24000:
        raw = raw[:24000] + "…[上下文已截断]"
    return [
        {"role": "system", "content": PLAN_SYSTEM_PROMPT},
        {"role": "user", "content": "请按上述字段输出本项目的迁移核心计划。\n\n输入 JSON：\n" + raw},
    ]


def parse_model_plan(content: str) -> dict[str, Any]:
    """Extract the model's JSON plan object; validation happens in ``domain``."""
    text = str(content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].lstrip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型没有返回 JSON 计划")
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError("模型计划不是有效 JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("模型计划必须是 JSON 对象")  # noqa: TRY004
    return payload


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
