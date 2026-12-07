"""Upgrade Path domain model.

The module is intentionally dependency-free: it can run in CI without a model
provider or network access. Model-facing capabilities live in ``app.ai``;
local rules remain the deterministic fallback and BYOK is opt-in.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

TITLE = "Upgrade Path"
VERSION = "0.4.4"
TAGLINE = "把依赖升级拆成可执行迁移路径，并给出兼容性风险、阻断项与回退边界。"

PHASES = [
    ("freeze", "冻结与备份"),
    ("compat", "兼容性验证"),
    ("migrate", "迁移实施"),
    ("verify", "回归验证"),
    ("rollout", "灰度放量"),
    ("rollback", "回滚准备"),
]

RISK_LEVELS = ("low", "medium", "high")
PLAN_DECISIONS = ("go", "canary", "block")
COMPAT_VERDICTS = ("compatible", "needs_check", "incompatible")
PHASE_KEYS = {key for key, _ in PHASES}


def _sha256(value: object) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _bounded_text(value: Any, field: str, low: int, high: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"模型计划的 {field} 必须是字符串")  # noqa: TRY004
    text = value.strip()
    if not low <= len(text) <= high:
        raise ValueError(f"模型计划的 {field} 长度必须在 {low}–{high} 字之间")
    return text



def _parse_version(value: str) -> tuple[int, int, int]:
    text = str(value).strip().lstrip("vV")
    if not text:
        raise ValueError("版本不能为空")
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.-]+)?", text)
    if not match:
        raise ValueError("版本必须是 major.minor.patch，可带 -pre 或 +build")
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def version_tuple(value: str) -> tuple[int, int, int]:
    return _parse_version(value)


def normalize_version(value: str) -> str:
    return ".".join(str(part) for part in _parse_version(value))


def upgrade_kind(current: str, target: str) -> str:
    cur = _parse_version(current)
    tgt = _parse_version(target)
    if tgt == cur:
        return "none"
    if tgt < cur:
        return "downgrade"
    if tgt[0] > cur[0]:
        return "major"
    if tgt[1] > cur[1]:
        return "minor"
    return "patch"


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on", "breaking"}


def parse_dependencies(raw: Any) -> list[dict[str, Any]]:
    """Parse dependency lines.

    Accepted format: ``name | current | target | breaking``. A comma is also
    accepted as the separator. ``breaking`` is optional.
    """
    if raw is None or str(raw).strip() == "":
        return []
    if isinstance(raw, list):
        rows = raw
    else:
        rows = str(raw).splitlines()
    dependencies: list[dict[str, Any]] = []
    for index, row in enumerate(rows, 1):
        if isinstance(row, dict):
            name = str(row.get("name", "")).strip()
            current = str(row.get("current_version", row.get("current", ""))).strip()
            target = str(row.get("target_version", row.get("target", ""))).strip()
            breaking = _truthy(row.get("breaking", False))
            note = str(row.get("note", "")).strip()
        else:
            text = str(row).strip()
            if not text or text.startswith("#"):
                continue
            parts = [part.strip() for part in re.split(r"\s*[|,]\s*", text, maxsplit=3)]
            if len(parts) < 3:
                raise ValueError(f"第 {index} 行依赖缺少字段，格式为 name | current | target | breaking")
            name, current, target = parts[:3]
            breaking = _truthy(parts[3]) if len(parts) > 3 else False
            note = ""
        if not name:
            raise ValueError(f"第 {index} 行依赖名不能为空")
        if not (current and target):
            raise ValueError(f"{name} 的当前版本和目标版本不能为空")
        _parse_version(current)
        _parse_version(target)
        dependencies.append(
            {
                "name": name,
                "current_version": normalize_version(current),
                "target_version": normalize_version(target),
                "breaking": breaking,
                "note": note,
                "upgrade_type": upgrade_kind(current, target),
            }
        )
    return dependencies


def validate_project(payload: dict[str, Any]) -> dict[str, Any]:
    name = str(payload.get("name", "")).strip()
    if not name:
        raise ValueError("项目名不能为空")
    current = str(payload.get("current_version", "")).strip()
    target = str(payload.get("target_version", "")).strip()
    if not current or not target:
        raise ValueError("当前版本与目标版本不能为空")
    _parse_version(current)
    _parse_version(target)
    if _parse_version(target) < _parse_version(current):
        raise ValueError("目标版本不能低于当前版本")
    dependencies = parse_dependencies(payload.get("dependencies", ""))
    return {
        "name": name,
        "repo": str(payload.get("repo", "")).strip(),
        "package_manager": str(payload.get("package_manager", "pip")).strip() or "pip",
        "current_version": normalize_version(current),
        "target_version": normalize_version(target),
        "notes": str(payload.get("notes", "")).strip(),
        "dependencies": dependencies,
    }


def risk_assessment(project: dict[str, Any]) -> dict[str, Any]:
    dependencies = project.get("dependencies", [])
    score = 8
    findings: list[dict[str, str]] = []
    breaking_count = 0
    major_count = 0
    for dep in dependencies:
        kind = dep.get("upgrade_type") or upgrade_kind(dep["current_version"], dep["target_version"])
        if kind == "major":
            score += 28
            major_count += 1
            findings.append(
                {
                    "dependency": dep["name"],
                    "level": "high",
                    "message": f"{dep['current_version']} → {dep['target_version']} 跨主版本，必须检查公开 API 与序列化契约。",
                }
            )
        elif kind == "minor":
            score += 10
            findings.append(
                {
                    "dependency": dep["name"],
                    "level": "medium",
                    "message": "次版本升级，重点检查新增弃用警告与配置默认值。",
                }
            )
        elif kind == "patch":
            score += 3
        elif kind == "downgrade":
            score += 22
            findings.append(
                {
                    "dependency": dep["name"],
                    "level": "high",
                    "message": "目标是降级版本，需要确认数据格式与已写入产物兼容。",
                }
            )
        if dep.get("breaking"):
            score += 18
            breaking_count += 1
            findings.append(
                {
                    "dependency": dep["name"],
                    "level": "high",
                    "message": "已标记破坏性变更，必须建立迁移补丁与回滚脚本。",
                }
            )
    if major_count > 1:
        score += 8
        findings.append(
            {
                "dependency": "组合风险",
                "level": "high",
                "message": f"同时存在 {major_count} 个主版本跳跃，建议拆批升级而不是一次放量。",
            }
        )
    if len(dependencies) > 5:
        score += 5
        findings.append(
            {
                "dependency": "组合风险",
                "level": "medium",
                "message": "依赖数量较多，建议按调用链分组，减少一次变更的爆炸半径。",
            }
        )
    score = max(0, min(100, score))
    if score >= 50:
        risk, decision = "high", "block"
    elif score >= 30:
        risk, decision = "medium", "canary"
    else:
        risk, decision = "low", "go"
    return {
        "score": score,
        "risk": risk,
        "decision": decision,
        "findings": findings,
        "major_count": major_count,
        "breaking_count": breaking_count,
    }


def build_plan(project: dict[str, Any]) -> dict[str, Any]:
    """Deterministic rule draft.

    This is never the formal migration plan of the product path: the real
    ``POST /projects/{id}/plan`` asks the configured model for the decision,
    steps, task board and compatibility verdicts, validates them and only then
    saves a model plan.  This function remains for the explicit local-draft
    fallback, the CLI demo and unit fixtures, and is labelled as a draft.
    """
    assessment = risk_assessment(project)
    dependencies = project.get("dependencies", [])
    tasks: list[dict[str, Any]] = []
    for dep in dependencies:
        name = dep["name"]
        target = dep["target_version"]
        tasks.extend(
            [
                {
                    "phase": "freeze",
                    "title": f"冻结 {name} 当前版本并记录锁文件",
                    "status": "pending",
                    "evidence": "",
                },
                {
                    "phase": "compat",
                    "title": f"为 {name} 建立契约与回归用例",
                    "status": "pending",
                    "evidence": "",
                },
                {
                    "phase": "migrate",
                    "title": f"升级 {name} 到 {target} 并提交迁移补丁",
                    "status": "pending",
                    "evidence": "",
                },
                {
                    "phase": "verify",
                    "title": f"运行 {name} 双版本回归并记录差异",
                    "status": "pending",
                    "evidence": "",
                },
                {
                    "phase": "rollout",
                    "title": f"灰度 5% 并观察 {name} 相关错误率",
                    "status": "pending",
                    "evidence": "",
                },
                {
                    "phase": "rollback",
                    "title": f"准备 {name} 回滚脚本与数据校验",
                    "status": "pending",
                    "evidence": "",
                },
            ]
        )
    if not dependencies:
        tasks.append(
            {
                "phase": "compat",
                "title": "补充至少一个依赖或 API 变更对象",
                "status": "pending",
                "evidence": "",
            }
        )
    steps = [
        "冻结发布窗口，记录当前版本、锁文件与数据库快照",
        "按依赖分组运行契约测试，先处理主版本与已标记破坏性变更",
        "提交迁移补丁，保持一次提交只改变一组依赖",
        "双版本回归通过后灰度 5%，观察错误率、延迟与关键业务指标",
        "达到回滚阈值立即执行回滚脚本，并保留失败证据",
    ]
    summary = (
        f"{project['name']}: {project['current_version']} → {project['target_version']}，"
        f"风险 {assessment['score']}/100，建议 {assessment['decision']}"
    )
    return {
        "summary": summary,
        "score": assessment["score"],
        "risk": assessment["risk"],
        "decision": assessment["decision"],
        "rule_decision": assessment["decision"],
        "decision_source": "rules",
        "model_override": False,
        "findings": assessment["findings"],
        "phases": [{"key": key, "label": label} for key, label in PHASES],
        "steps": steps,
        "tasks": tasks,
        "verification": {"status": "not_run", "passed": 0, "failed": 0, "notes": []},
        "kind": "local-draft",
        "draft": True,
        "notice": "确定性规则草稿：不是模型生成的正式计划，仅供人工参考，也不代表模型决策。",
        "meta": {
            "provider": "local-draft",
            "model_driven": False,
            "prompt_version": "",
            "validator": "rules",
        },
    }


def validate_model_plan(
    project: dict[str, Any],
    payload: Any,
    *,
    model: str,
    request_digest: str,
    output_digest: str,
) -> dict[str, Any]:
    """Validate a model-proposed core plan and assemble the saved plan.

    The deterministic risk score and findings stay in ``risk_assessment``: they
    are factual calculations over the dependency list.  The migration decision,
    ordered steps, task board and per-dependency compatibility verdicts must
    come from the model and pass strict structure/enumeration checks.  Anything
    invalid is rejected before a plan row is written.
    """
    if not isinstance(payload, dict):
        raise ValueError("模型计划必须是 JSON 对象")  # noqa: TRY004
    summary = _bounded_text(payload.get("summary"), "summary", 10, 600)
    rationale = _bounded_text(payload.get("rationale"), "rationale", 10, 600)
    decision = str(payload.get("decision", "")).strip()
    if decision not in PLAN_DECISIONS:
        raise ValueError("模型计划的 decision 必须是 go、canary 或 block")

    steps_raw = payload.get("steps")
    if not isinstance(steps_raw, list) or not 3 <= len(steps_raw) <= 8:
        raise ValueError("模型计划的 steps 必须是 3–8 条字符串")
    steps: list[str] = []
    for index, item in enumerate(steps_raw, 1):
        steps.append(_bounded_text(item, f"steps[{index}]", 5, 300))

    tasks_raw = payload.get("tasks")
    if not isinstance(tasks_raw, list) or not 4 <= len(tasks_raw) <= 24:
        raise ValueError("模型计划的 tasks 必须是 4–24 个任务")
    tasks: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    for index, item in enumerate(tasks_raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f"模型计划的 tasks[{index}] 必须是对象")  # noqa: TRY004
        phase = str(item.get("phase", "")).strip()
        if phase not in PHASE_KEYS:
            raise ValueError(f"模型计划的 tasks[{index}].phase 不是已登记阶段")
        title = _bounded_text(item.get("title"), f"tasks[{index}].title", 5, 200)
        if title in seen_titles:
            raise ValueError(f"模型计划的任务标题重复：{title}")
        seen_titles.add(title)
        tasks.append({"phase": phase, "title": title, "status": "pending", "evidence": ""})

    dependencies = project.get("dependencies", [])
    known = {dep["name"] for dep in dependencies}
    compatibility_raw = payload.get("compatibility", [])
    if not isinstance(compatibility_raw, list):
        raise ValueError("模型计划的 compatibility 必须是数组")  # noqa: TRY004
    compatibility: list[dict[str, str]] = []
    seen_deps: set[str] = set()
    for index, item in enumerate(compatibility_raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f"模型计划的 compatibility[{index}] 必须是对象")  # noqa: TRY004
        name = str(item.get("dependency", "")).strip()
        if name not in known:
            raise ValueError(f"模型计划引用了未登记的依赖：{name or '（空）'}")
        if name in seen_deps:
            raise ValueError(f"模型计划重复判断依赖：{name}")
        seen_deps.add(name)
        verdict = str(item.get("verdict", "")).strip()
        if verdict not in COMPAT_VERDICTS:
            raise ValueError(f"模型计划对 {name} 的 verdict 不是 compatible/needs_check/incompatible")
        compatibility.append(
            {
                "dependency": name,
                "verdict": verdict,
                "rationale": _bounded_text(item.get("rationale"), f"compatibility[{index}].rationale", 5, 300),
            }
        )
    if known - seen_deps:
        missing = "、".join(sorted(known - seen_deps))
        raise ValueError(f"模型计划缺少依赖兼容性判断：{missing}")
    if not known and compatibility:
        raise ValueError("项目没有依赖时模型不应虚构兼容性对象")

    assessment = risk_assessment(project)
    return {
        "summary": summary,
        "score": assessment["score"],
        "risk": assessment["risk"],
        "decision": decision,
        "rule_decision": assessment["decision"],
        "decision_source": "model",
        "model_override": decision != assessment["decision"],
        "rationale": rationale,
        "findings": assessment["findings"],
        "phases": [{"key": key, "label": label} for key, label in PHASES],
        "steps": steps,
        "tasks": tasks,
        "compatibility": compatibility,
        "verification": {"status": "not_run", "passed": 0, "failed": 0, "notes": []},
        "kind": "model-plan",
        "draft": False,
        "meta": {
            "provider": "byok",
            "model": model,
            "model_driven": True,
            "prompt_version": "plan-v1",
            "validator": "strict-v1",
            "request_digest": request_digest,
            "output_digest": output_digest,
            "project_digest": _sha256(project),
        },
    }


def task_progress(plan: dict[str, Any]) -> dict[str, int]:
    tasks = plan.get("tasks", [])
    done = sum(1 for task in tasks if task.get("status") == "done")
    blocked = sum(1 for task in tasks if task.get("status") == "blocked")
    return {"total": len(tasks), "done": done, "blocked": blocked, "pending": len(tasks) - done - blocked}


def apply_observation(plan: dict[str, Any], output: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Parse a pasted CI/test transcript and update verification state.

    This is the tool-observation capability's deterministic fallback. It does
    not execute commands; it records what the operator observed.
    """
    updated = dict(plan)
    updated["tasks"] = [dict(task) for task in plan.get("tasks", [])]
    text = str(output or "")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    passed = sum(1 for line in lines if re.search(r"\b(PASS|PASSED|OK)\b", line, re.IGNORECASE))
    failed = sum(1 for line in lines if re.search(r"\b(FAIL|FAILED|ERROR)\b", line, re.IGNORECASE))
    if not lines:
        raise ValueError("请粘贴测试或迁移工具输出")
    status = "pass" if failed == 0 and passed > 0 else ("fail" if failed else "partial")
    notes = lines[-12:]
    updated["verification"] = {
        "status": status,
        "passed": passed,
        "failed": failed,
        "notes": notes,
    }
    if status == "pass":
        for task in updated["tasks"]:
            if task.get("phase") in {"compat", "verify"} and task.get("status") != "blocked":
                task["status"] = "done"
                task["evidence"] = "observation:pass"
    elif status == "fail":
        for task in updated["tasks"]:
            if task.get("phase") in {"compat", "verify"}:
                task["status"] = "blocked"
                task["evidence"] = "observation:fail"
    return updated, {
        "status": status,
        "passed": passed,
        "failed": failed,
        "summary": f"观察完成：{passed} 条通过、{failed} 条失败，验证状态 {status}",
        "notes": notes,
    }


def toggle_task(plan: dict[str, Any], index: int) -> dict[str, Any]:
    updated = dict(plan)
    updated["tasks"] = [dict(task) for task in plan.get("tasks", [])]
    if index < 0 or index >= len(updated["tasks"]):
        raise ValueError("任务不存在")
    task = updated["tasks"][index]
    task["status"] = "pending" if task.get("status") == "done" else "done"
    if task["status"] == "done" and not task.get("evidence"):
        task["evidence"] = "manual"
    return updated


def demo() -> dict[str, Any]:
    project = validate_project(
        {
            "name": "billing-api",
            "repo": "acme/billing-api",
            "package_manager": "pip",
            "current_version": "1.4.2",
            "target_version": "2.0.0",
            "notes": "季度依赖升级",
            "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking\nfastapi | 0.95.0 | 0.115.0\npydantic | 1.10.0 | 2.7.0 | breaking",
        }
    )
    plan = build_plan(project)
    updated, observation = apply_observation(
        plan,
        "PASS test_contract_billing\nPASS test_serializer\nPASS test_rollback",
    )
    return {
        "project": project,
        "plan": updated,
        "observation": observation,
        "progress": task_progress(updated),
    }
