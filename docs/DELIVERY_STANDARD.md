# Upgrade Path 商用交付对照（0.4.2）

对照 `D:\agent-portfolio\新项目立项与商用交付标准.md` v1.4。这里记录实际路径、已实现证据和仍未关闭的边界，不能把“有页面”当成“商用验收通过”。

## 立项页

- 核心用户与时机：准备升级依赖或 API 的小型研发团队，在合并升级前需要判断风险、生成迁移步骤、确认验证结果。
- 首版主流程：新建项目 -> 生成迁移计划 -> 判断/解释/生成 -> 工具观察 -> 导出；BYOK 是可选分支，先预览再确认。
- 再次打开入口：项目台 `/` 的项目列表和最近能力运行记录；项目详情 `/projects/<id>` 固定链接。
- 明确不做：不改生产仓库、不执行粘贴命令、不做多人权限与账单。

## 结构与依赖对照

| 标准层 | 本项目实际路径 | 状态 |
|---|---|---|
| 领域 | `app/domain.py`：版本、依赖、风险评分、计划、任务和观察规则，纯函数 | 已实现；没有独立 `domain/` 目录 |
| 用例 | `app/ai.py` 组织能力与逐步确认；`app/adapters/sqlite_store.py` 的领取/终态事务；`app/server.py` 路由编排 | 部分实现；路由仍承担接口编排，业务规则在领域/AI 层 |
| 端口 | `app/ports/__init__.py`：`StorePort`、`ModelClient` 协议 | 已实现；只声明实际调用的方法 |
| 适配器 | `app/adapters/sqlite_store.py`（SQLite）、`app/adapters/openai_http.py`（OpenAI 兼容 HTTP）、`app/security.py`（AES-GCM） | 已实现；`app/store.py`、`app/model.py` 保留兼容导出 |
| 接口 | `app/server.py`（HTML/JSON 路由）、`app/cli.py`（CLI）、`app/domain.py`（业务结果） | 已实现；没有 FastAPI |
| 迁移 | `migrations/versions/0001_initial.py`、`0002_stepwise_pending.py`、`0003_remote_attempts.py`、`0004_preview_trust.py`；`app/migrations.py` 先按表/列签名识别 0.3.1/0.3.2，再按序运行 Alembic；未知 schema 拒绝且不写版本表 | 已实现；CI 单独执行 0.3.1、0.3.2、0.4.0 空项目默认值、账本回填与未知 schema 证据 |
| 依赖 | `pyproject.toml` 运行依赖（含 Alembic）+ `uv.lock`；dev 组含 ruff 与 JUnit reporter | 已实现；CI 用 `uv sync --locked` |
| 主流程/导出 | `tests/test_server.py` 合成 HTTP 主流程；`/projects/<id>/export` JSON；UI 证据脚本保存 `export.json` | 已实现；真实用户试用与真实模型验收未完成 |

明确保留的未完成项：登录/多人权限、生产执行器、真实模型验收。独立 `ports/`/`adapters/` 与 Alembic 版本化迁移已在本版补齐，不再列为未完成。

## 页面与用户

| 页面 | 路径 | 角色 | 主要内容 | 主操作 | 状态 | 手机方案 | 前后页 |
|---|---|---|---|---|---|---|---|
| 项目台 | `/` | 本机单用户 | 项目、计划、阻断、最近运行 | 打开项目 / 新建 | 空态、正常、失败提示 | 单列卡片，主操作在首屏 | 新建、项目详情 |
| 新建项目 | `/projects/new` | 本机单用户 | 名称、仓库、版本、依赖 | 保存项目 | 输入错误就地提示 | 单列表单，字段不横向滚动 | 返回项目台 / 去项目详情 |
| 项目工作台 | `/projects/<id>` | 本机单用户 | 依赖、风险证据、任务板、四项能力、发送确认 | 生成计划 / 运行能力 / 确认发送 | 空计划、部分结果、外部失败、回退 | 单列卡片，任务板可纵向阅读 | 返回项目台 / 设置 / 导出 |
| 发送确认 | `/projects/<id>?pending=<id>` | 本机单用户 | 当前第 N/3 步完整消息、工具轨迹、摘要、端点、模型、预算 | 确认本步 / 取消 / 失败回退 | 待确认、运行中、失败、过期、逐步推进 | 详情折叠，按钮保持 44px | 返回项目详情 |
| 设置 | `/settings` | 本机单用户 | 模式、端点、模型、Key、超时、预算 | 保存 / 测试连接 | 已保存、Key 掩码、连接失败 | 单列表单 | 返回项目详情 / 帮助 |
| 帮助 | `/help` | 访客 | 主流程、BYOK 四步、边界 | 返回工作台 | 静态 | 单列 | 项目台 |
| 健康检查 | `/api/health` | 运维 | 版本与状态 | 无 | 200/503 | 不适用 | 不适用 |
| 导出 | `/projects/<id>/export` | 本机单用户 | 项目、计划、运行记录 JSON | 下载 | 空项目/正常 | 浏览器下载 | 项目详情 |

页面角色只有“本机单用户/访客/运维”，没有登录、团队和按用户隔离；这是明确未实现项，不是隐藏能力。

## 数据、事务与迁移

- SQLite 表：`projects`、`plans`、`ai_runs`、`pending_runs`、`settings`、`remote_attempts` 和 `alembic_version`；稳定 ID、外键、唯一约束和服务层校验在 `app/adapters/sqlite_store.py`。
- 事务：设置保存、预览创建、确认领取、结果 + 终态写回使用 `BEGIN IMMEDIATE`。确认后的 `claim_token` 与 `status='running'` 是唯一写回条件，迟到结果不能覆盖已恢复的 failed/expired 或已完成行。
- 配置代：每次保存设置递增 `config_generation`，预览保存代次、Key 指纹、端点、模型、输出上限和内容摘要；确认时在同一事务内复核，任一变化即拒绝发送。
- 每日预算：`remote_attempts` 追加账本在领取事务内、网络请求前写入实际 UTC 尝试时间；pending、expired、cancelled、failed、completed 都保留计数，多步待确认不能隐藏已发生请求；跨日按 UTC 自然日重新计数，旧 `remote_calls` 在升级时保守回填。
- 项目/计划快照：预览保存项目摘要、计划版本/摘要与项目快照；确认时复核当前项目摘要，最终提交再比较计划版本/摘要。项目或计划在预览后修改时旧结果被拒绝，返回失败记录而不是覆盖。
- 工具规划：BYOK 观察最多 3 步，但每一步单独确认；首步发送首次保存的原始消息，工具实际返回后构造下一步消息并恢复待确认，取消后不发送下一步。每步记录确认消息、内容摘要、模型输出、工具实际返回、决策与终止原因；模型不能改写用户粘贴的观察文本或直接写计划。
- 迁移：Alembic `0001_initial` 检测已有表并补齐 0.3.1 缺失的计划版本/待确认快照列，`0002_stepwise_pending` 增加项目快照、步数、轨迹和实际远端调用计数，`0003_remote_attempts` 修复遗漏列、归一化旧默认值并建立追加式预算账本，`0004_preview_trust` 为旧 `pending/running` 增加预览版本门禁并对缺少可信项目快照/摘要、发送摘要或逐步授权的行标记过期。启动时先识别 0.3.1/0.3.2，再按序升级；旧 pending 明确失效并保留记录，未知或不完整 schema 报错且不写 `alembic_version`。`scripts/migration_evidence.py` 在 CI 中验证项目/计划/设置保留、写入与重启、旧 pending 状态及 0.4.0 空项目默认值。
- 保留/删除：本机数据目录由 `--db`/`APP_DB` 指定；清空 Key 只删除 `api_key_enc`/`key_hint`，不删除业务记录。没有自动保留期和删除工作流。

## 模型与工具

- 四项能力：判断、解释、生成、工具观察；本地确定性回退和 BYOK 共用同一业务结果结构。
- 工具注册表：`app/tools.py` 只登记 `read_project`、`read_plan`、`read_dependencies`、`read_validation_output`，全部只读；不接受 shell、URL、SQL 或任意可调用对象。
- 观察轨迹：BYOK 走 `app/ai.py:observe_model_step` 的逐步确认循环，模型依据上一步实际工具返回选择下一步；本地 PASS/FAIL/部分结果规则保留为 `model_driven=false` 的回退。页面展示工具、决策和终止原因，测试用两种观察证明 `read_plan` 与 `read_dependencies` 的不同选择。
- 模型边界：合成 OpenAI-compatible HTTP 端点验证请求/响应、非法工具、预算、超时和回退；不使用真实 Key。模型输出只生成草稿/建议，计划变更要用户确认后才写入。
- 不做：模型结果直接付款、发送、改权限或执行生产命令。

## 验证与证据

- 远端 CI 用 `uv sync --locked` 安装锁定依赖，运行 Python 3.10/3.12 的 JUnit 测试：领域、存储、HTTP 流程、合成模型端点、工具注册表、完整预览、计划版本冲突与迟到写回测试。
- 两个 Python 版本分别上传可下载 JUnit artifact；wheel job 构建后在源码树外安装并检查 CLI/模块导入。
- UI：Chromium 1280/768/390/360，记录 viewport 与 PNG 实际像素宽高、`scrollWidth/clientWidth`、长输出尾部可见、发送确认摘要和模型工具轨迹截图。
- 本地复验：只做 `compileall`、`ruff`、`uv lock --check`；不在本机运行项目 unittest/E2E，不把本机结果冒充远端门禁。

## 仍未关闭

- 没有登录、账户恢复、多人角色、按用户数据隔离、审批流和并发租约。
- 真实旧版本生产库只通过构造的 0.3.1/0.3.2 与 0.4.0 样本验证；没有真实客户数据库升级演练。
- 没有真实模型同 SHA 验收、真实用户试用、账单对账和生产执行器。
- 没有将上传/附件、通知重试、后台任务进度做成完整队列。
- BYOK 连接检查会向用户配置端点发一条固定请求；这是用户主动操作，不是自动重试。

## 商用判断

当前是可运行、可验证、可交接的产品切片，仍不是商用验收通过。上述未关闭项需要后续版本或明确排除后才可对外声明正式商用。
