# Upgrade Path

依赖与 API 升级的迁移工作台：把版本变化变成风险判断、六阶段任务板、迁移命令与可复核的验证记录。

当前版本 `0.2.0`，是可运行产品切片，**不是正式商用验收**。

## 为什么不是一张表单

- 项目、依赖、计划、任务、能力运行记录与设置都落 SQLite
- 风险分不是只看版本号：主版本、破坏性标记、依赖数量和验证状态一起评分
- 每个依赖生成冻结、兼容性、迁移、验证、灰度、回滚六阶段任务
- 工具观察接受粘贴的测试/迁移输出，按 PASS/FAIL 更新任务状态
- 页面明确区分“已完成切片”和“未实现边界”

## 页面

- `/` 项目台：项目、计划、阻断与任务统计
- `/projects/new` 新建升级项目
- `/projects/<id>` 项目工作台：依赖表、风险证据、任务板、四项能力
- `/settings` 模型与边界
- `/help` 使用说明
- `/api/health` 健康检查

## 四项能力

| 能力 | 当前实现 |
|---|---|
| 判断 | 本地规则给出 go / canary / block 与风险分 |
| 解释 | 逐条解释主版本、破坏性、组合风险与验证状态 |
| 生成 | 生成包管理器升级命令与迁移检查清单 |
| 工具观察 | 解析粘贴的 PASS/FAIL 输出并回写任务板 |

四项能力均标注“本地模拟”，不调用外部模型、不使用真实 Key。真实模型连接、BYOK 加密、发送确认、预算与取消仍是未实现项。

## 本地运行

```bash
python -m pip install -e .
python -m app.cli demo
python -m app.cli serve --port 8080
```

默认数据库 `data/app.db`，可用 `--db` 或 `APP_DB` 指定。

## 测试

```bash
python -m unittest discover -s tests -v
```

本仓的 CI 在 Python 3.10 与 3.12 上运行领域、持久化与 HTTP 流程测试。

## 目录

```text
app/domain.py   版本、依赖、风险、计划、任务、观察
app/ai.py       四项本地能力
app/store.py    SQLite 持久化
app/server.py   多页工作台与 JSON 导出
app/cli.py      demo / list / serve
docs/           产品、页面、能力、构建状态与参考
tests/          领域、存储、HTTP 流程测试
```

## 边界

- 不自动修改生产仓库或数据库
- 不执行用户粘贴的命令
- 没有多人权限、审批流、并发租约
- 没有真实模型连接与同 SHA 四档 UI 证据
- 当前不是正式验收通过

作者：罗之之 · GitHub @wushiyi105-jpg · 15071889700
