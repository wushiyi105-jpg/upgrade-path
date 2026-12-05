# Upgrade Path

billing-api 1.4.2 → 2.0.0 的迁移计划

## 当前切片

- 业务对象：billing-api 1.4.2 → 2.0.0 的迁移计划
- 主流程：创建迁移计划 → 查看风险分级/步骤 → 运行兼容性评估并保存阻断项
- 运行入口：`python -m app.cli demo` 与 `python -m app.cli serve --port 8080`
- 存储：SQLite，默认 `data/app.db`，可用 `--db` 或 `APP_DB` 指定

## 本地运行

```bash
python -m app.cli demo
python -m app.cli serve --port 8080
```

## 测试

```bash
python -m unittest discover -s tests -v
```

## 边界

当前是快速可运行雏形，只覆盖上述主流程与真实持久化；完整多页工作台、四项模型能力、权限/恢复/并发等按后续规划补齐。不得把当前切片当作正式验收通过。

作者：罗之之 · GitHub @wushiyi105-jpg · 15071889700
