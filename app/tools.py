"""Registered read-only business tools used by the observation capability.

The model and the local fallback can only choose a tool from this registry.  A
tool accepts fixed business arguments, never a shell command, URL, SQL string or
arbitrary callable.  All tools are read-only; changing a plan happens in the
server's confirmed application path, not inside a tool.
"""
from __future__ import annotations

from typing import Any

from . import domain

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "read_project",
        "description": "读取当前项目的版本路径、包管理器与备注",
        "read_only": True,
        "arguments": {},
    },
    {
        "name": "read_plan",
        "description": "读取当前计划的分数、策略、验证状态与待办任务",
        "read_only": True,
        "arguments": {},
    },
    {
        "name": "read_dependencies",
        "description": "读取依赖名称、当前/目标版本与是否破坏性变更",
        "read_only": True,
        "arguments": {},
    },
    {
        "name": "read_validation_output",
        "description": "解析用户粘贴的测试或迁移输出，得到通过/失败计数",
        "read_only": True,
        "arguments": {"output": "用户主动粘贴的文本"},
    },
]

TOOL_NAMES = {item["name"] for item in TOOL_SPECS}


def _summary_from_plan(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "score": plan.get("score", 0),
        "decision": plan.get("decision", "canary"),
        "verification": plan.get("verification", {}),
        "pending_tasks": sum(1 for task in plan.get("tasks", []) if task.get("status") == "pending"),
        "blocked_tasks": sum(1 for task in plan.get("tasks", []) if task.get("status") == "blocked"),
    }


def execute(name: str, project: dict[str, Any], plan: dict[str, Any], output: str = "") -> dict[str, Any]:
    """Execute one registered tool with bounded, typed business inputs."""
    if name not in TOOL_NAMES:
        raise ValueError(f"工具未登记：{name}")
    if name == "read_project":
        return {
            "project": {
                "name": project.get("name"),
                "repo": project.get("repo"),
                "current_version": project.get("current_version"),
                "target_version": project.get("target_version"),
                "package_manager": project.get("package_manager"),
            }
        }
    if name == "read_plan":
        return _summary_from_plan(plan)
    if name == "read_dependencies":
        return {
            "dependencies": [
                {
                    "name": dep.get("name"),
                    "current_version": dep.get("current_version"),
                    "target_version": dep.get("target_version"),
                    "upgrade_type": dep.get("upgrade_type"),
                }
                for dep in project.get("dependencies", [])
            ]
        }
    # read_validation_output is the only tool with user-provided text; it is
    # parsed as data and never executed.
    updated, observation = domain.apply_observation(plan, output)
    return {"observation": observation, "plan_after": updated}


def observe_flow(
    project: dict[str, Any], plan: dict[str, Any], output: str
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], str]:
    """Read validation output, then choose a different next tool by its result."""
    first = execute("read_validation_output", project, plan, output)
    observation = first["observation"]
    updated = first["plan_after"]
    trace: list[dict[str, Any]] = [
        {
            "step": 1,
            "tool": "read_validation_output",
            "arguments": {"chars": len(str(output or ""))},
            "observation": observation,
        }
    ]
    if observation["status"] == "pass":
        next_tool = "read_plan"
        next_action = "验证通过：读取计划后进入灰度 5%，并保留失败回滚阈值。"
    elif observation["status"] == "fail":
        next_tool = "read_dependencies"
        next_action = "验证失败：读取依赖定位失败项，先修复再重新验证，不进入灰度。"
    else:
        next_tool = "read_project"
        next_action = "输出只提供部分证据：读取项目范围，补充缺失的测试或迁移结果。"
    second = execute(next_tool, project, updated)
    trace.append(
        {
            "step": 2,
            "tool": next_tool,
            "arguments": {},
            "observation": second,
        }
    )
    return updated, observation, trace, next_action
