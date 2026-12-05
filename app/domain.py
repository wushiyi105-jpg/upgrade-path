import json

TITLE = "Upgrade Path"
TAGLINE = "把依赖升级拆成可执行迁移路径，并给出兼容性风险与回退边界。"
KIND = "migration_plan"
FIELDS = [
    {"name": "project", "label": "项目", "type": "text", "required": True, "placeholder": "例如 billing-api"},
    {"name": "current_version", "label": "当前版本", "type": "text", "required": True, "placeholder": "1.4.2"},
    {"name": "target_version", "label": "目标版本", "type": "text", "required": True, "placeholder": "2.0.0"},
    {"name": "dependency", "label": "依赖 / API", "type": "text", "required": True, "placeholder": "sqlalchemy"},
    {"name": "breaking_changes", "label": "已知破坏性变更（勾选）", "type": "checkbox"},
]
ACTIONS = [{"value": "assess", "label": "运行兼容性评估"}]


def _parse(value):
    text = str(value).strip().lstrip("vV")
    parts = text.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ValueError("版本必须是 major.minor.patch")
    return tuple(int(part) for part in parts)


def create(p, existing=None):
    current = _parse(p.get("current_version", ""))
    target = _parse(p.get("target_version", ""))
    if target < current:
        raise ValueError("目标版本不能低于当前版本")
    breaking = str(p.get("breaking_changes", "")).lower() in ("on", "true", "1", "yes")
    if target[0] > current[0]:
        upgrade_type = "major"
    elif target[1] > current[1]:
        upgrade_type = "minor"
    else:
        upgrade_type = "patch"
    risk = "high" if upgrade_type == "major" or breaking else ("medium" if upgrade_type == "minor" else "low")
    steps = [
        "冻结发布并记录当前版本",
        "备份数据库与配置",
        f"升级 {p.get('dependency', '依赖')} 到 {target[0]}.{target[1]}.{target[2]}",
        "运行兼容性测试与回滚演练",
        "观察错误率后再放量",
    ]
    return {
        "project": p.get("project", ""),
        "dependency": p.get("dependency", ""),
        "from": ".".join(map(str, current)),
        "to": ".".join(map(str, target)),
        "upgrade_type": upgrade_type,
        "risk": risk,
        "steps": steps,
        "status": "planned",
        "summary": f"{p.get('project', '')}: {current} → {target} / {risk} risk",
    }


def act(record, action, form):
    if action != "assess":
        raise ValueError("未知操作")
    result = dict(record["result"])
    result["compatibility"] = "需要完整回归与双写验证" if result["risk"] == "high" else "按现有测试集回归即可"
    result["blockers"] = ["major 升级需确认下游兼容"] if result["risk"] == "high" else []
    result["status"] = "assessed"
    result["summary"] = f"{result['project']}: {result['from']} → {result['to']} / {result['compatibility']}"
    return result


def demo():
    created = create({"project": "billing-api", "current_version": "1.4.2", "target_version": "2.0.0", "dependency": "sqlalchemy", "breaking_changes": "on"})
    record = {"id": "demo", "payload": {}, "result": created}
    return {"created": created, "action": act(record, "assess", {})}
