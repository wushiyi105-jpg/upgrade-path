# Build Status

- 版本：`0.4.0`
- 状态：可运行产品切片，未正式验收
- 分支：`codex/initial-build`
- 代码 SHA：`03dd4dd8a9d0a3d5e6a94c5fe293abe6aa8b915d`
- 作者：罗之之（与用户全局署名偏好 `shiyi` 的冲突未静默改动，见整改报告）


## 远端 CI 证据（代码 SHA 03dd4dd）

- CI run：`47646331820`，结论：全部通过
- lint：`146072023312` 通过；`uv sync --locked` 后跑 `ruff check app tests scripts migrations`，`uv lock --check` 通过
- test (3.10)：`146072023399` 通过，36 个 unittest 全通过，JUnit 已上传
- test (3.12)：`146072023262` 通过，36 个 unittest 全通过，JUnit 已上传
- wheel：`146072023420` 通过；源码树外安装后导入 `app.server`、`app.tools`、`migrations`，并用 wheel 建库到 `0002_stepwise_pending`
- migration：`146072023098` 通过；旧 0.3.2 样本升级到 `0002_stepwise_pending`，项目和计划保留，五个新列存在
- ui-evidence：`146072023256` 通过；Chromium 12 张截图，宽度 1280/768/390/360 与实际像素一致，横向溢出均为 0
- JUnit artifact：3.10 `15986421766`，`1,503` bytes，XML SHA-256 `2a38aa771c22dfcbc8332e3f514fef5dc4317d067a4e2027c40bc107b99e3d91`；3.12 `15985734894`，`1,508` bytes，XML SHA-256 `8aa18a7691547dd04857823fcd9ede275040768cbd7451a3af96dbed98e2a25c`
- UI artifact：`15985869862`，`4,950,071` bytes；manifest SHA-256 `a9e1aa19c11d329b3ea90c00ce901f57b01f49f1f585c69a063bd29174dd4077`
- Migration artifact：`15985214869`，`501` bytes；evidence SHA-256 `447067a6bd55ce8c98ef6cb9ba8a686ea874677b6f59c4380f82880f78e7b0a0`
- UI manifest：`commit=03dd4dd...`，`full_preview_output_chars=3047`，尾部标记 `TAIL-UI-EVIDENCE-MUST-BE-VISIBLE`，`confirmation_exact_digest=true`，导出 `version=0.4.0` 且不含 `sk-`
- UI 逐步截图：`10-observe-step1-1280.png`、`11-observe-step2-1280.png`、`12-observe-step3-390.png`，分别验证当前第 1/3、2/3、3/3 步

## 已实现

- 项目、依赖、计划、任务、能力运行、待确认发送、设置均落 SQLite
- 多页工作台：项目台、新建、项目详情、设置、帮助
- 风险评分、放行策略、六阶段任务板
- 四项本地能力：判断、解释、生成、工具观察
- 计划版本与 SHA-256 摘要绑定；预览使用项目/计划快照；确认、领取、终态写回均在事务内比较项目摘要与计划版本，冲突拒绝并保留新计划
- 独立端口/适配器：`app/ports` 声明 `StorePort`/`ModelClient`，`app/adapters` 提供 SQLite 与 OpenAI 兼容 HTTP 实现；`app/store.py`、`app/model.py` 保留兼容导出
- BYOK：AES-GCM 加密 Key、OpenAI 兼容端点、完整不截断发送预览、内容 SHA-256、配置代与 Key 指纹绑定
- 逐步外发确认：观察最多 3 步，每一步展示实际消息并单独确认；首步使用已保存原始消息，工具返回后构造下一步并恢复待确认，取消后不再发送；模型不能改写用户粘贴的观察文本
- 明确标注的离线回退：无 BYOK 时使用本地规则，结果 `model_driven=false`
- 超时 1–60 秒、输出上限、每日调用预算按实际远端请求计数、失败后本地回退
- 待确认发送可取消；运行中的上游请求不可强制终止
- 结果与终态单事务写回，`claim_token` 阻止迟到结果覆盖 failed/expired/completed
- Alembic 版本化迁移：`0001_initial` 为 0.3.2 基线，`0002_stepwise_pending` 增加逐步确认字段；旧库无版本表时先 stamp 基线再升级
- JSON 导出，不包含 API Key；UI 证据同时保存导出文件摘要
- 单元测试、HTTP 流程、逐步确认、完整预览、计划冲突屏障、模型工具循环、迟到写回与合成模型端点测试
- `uv.lock` 与 `uv lock --check`；GitHub Actions：锁定安装、Python 3.10 / 3.12 JUnit、旧库迁移、wheel 外安装、Chromium UI 证据

## 未实现

- 运行中请求强制取消、断点续传
- 生产环境执行器与真实工具调用
- 登录、多人权限、按用户数据隔离、审批流与并发租约
- 真实用户试用、真实模型验收与账单对账
- 商用验收

## 本地入口

```bash
uv sync --locked
uv run python -m app.cli demo
uv run python -m app.cli serve --port 8080
```

测试由远端 CI 运行；本地开发只做语法检查和手工产品入口验证。BYOK 测试只连合成 HTTP 端点。
