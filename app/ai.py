"""Local, deterministic implementations of the four product capabilities.

No network or real model key is used here. The UI labels these outputs as
"本地模拟", so a green CI run never implies a live model was called.
"""
from __future__ import annotations

from typing import Any

from . import domain

CAPABILITIES = [
    {"key": "judge", "label": "判断", "description": "判断是否放行、灰度或阻断"},
    {"key": "explain", "label": "解释", "description": "解释风险来源与判断依据"},
    {"key": "generate", "label": "生成", "description": "生成迁移命令与检查清单"},
    {"key": "observe", "label": "工具观察", "description": "解析测试/迁移工具输出并回写任务"},
]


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
    for item in _finding_lines(plan)[:6]:
        bullets.append(item)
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
    updated, observation = domain.apply_observation(plan, output)
    result = {
        "capability": "observe",
        "title": "工具观察",
        "summary": observation["summary"],
        "bullets": observation["notes"] or ["没有可展示的输出行"],
        "confidence": 0.9 if observation["status"] == "pass" else 0.7,
        "next_action": "继续灰度" if observation["status"] == "pass" else "先修失败项再验证",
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
