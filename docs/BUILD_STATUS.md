# Build Status

- 版本：`0.4.1`
- 状态：可运行产品切片，未正式验收
- 分支：`codex/initial-build`
- 代码 SHA：`005c3323e67c4356dda6691a7f792d779ffa29c1`
- 作者：罗之之（与用户全局署名偏好 `shiyi` 的冲突未静默改动，见整改报告）

## 远端 CI 证据（代码 SHA 005c332）

- CI run：`47654234005`，结论：全部通过
- lint：`146096890565` 通过；`uv sync --locked` 后跑 `ruff check app tests scripts migrations`，`uv lock --check` 通过
- test (3.10)：`146096890777` 通过，46 个 unittest 全通过，JUnit 已上传
- test (3.12)：`146096890794` 通过，46 个 unittest 全通过，JUnit 已上传
- wheel：`146096890789` 通过；源码树外安装后导入 `app.server`、`app.tools`、`migrations`，并用 wheel 建库到 `0003_remote_attempts`
- migration：`146096890829` 通过；0.3.1、0.3.2、0.4.0 `remote_calls` 回填及未知 schema 拒绝均验证
- ui-evidence：`146096890734` 通过；Chromium 12 张截图，宽度 1280/768/390/360 与实际像素一致，横向溢出均为 0
- JUnit artifact：3.10 `15989641906`，`9,900` bytes，XML SHA-256 `90adfcfa05e7b378d7ba7c33e21884dcfc8c99d20c15d90a5050be7e79a44eb8`；3.12 `15989288855`，`9,900` bytes，XML SHA-256 `33a50d9e7571ef010b77e4880dafb195e5afe1be8205ad5c2760604cc5384b4d`
- UI artifact：`15989323807`，`4,958,128` bytes；manifest `4,831` bytes，SHA-256 `1d0027664ccf45eee34803d5c7e33f75482c0df762977bd9161cc52b24305cd0`
- Migration artifact：`15989328591`，`929` bytes；evidence `3,458` bytes，SHA-256 `e9931566f481b5f8f9ee1f435a2b5f0d20c5b410b9c45b5b93e102e7eb34c21e`
- UI manifest：`commit=005c332...`，`full_preview_output_chars=3047`，尾部标记 `TAIL-UI-EVIDENCE-MUST-BE-VISIBLE`，`confirmation_exact_digest=true`，导出 `version=0.4.1` 且不含 `sk-`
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
- 超时 1–60 秒、输出上限；每日预算按实际请求尝试的 UTC 自然日计数，`remote_attempts` 追加账本在领取事务内先写入，待确认、取消、失败、过期均不丢失；失败后本地回退
- 待确认发送可取消；运行中的上游请求不可强制终止
- 结果与终态单事务写回，`claim_token` 阻止迟到结果覆盖 failed/expired/completed
- Alembic 版本化迁移：`0001_initial` 可修复 0.3.1 基线，`0002_stepwise_pending` 增加逐步确认字段，`0003_remote_attempts` 修复遗漏列、归一化旧默认值并建立预算账本；0.3.1/0.3.2 先识别后按序升级，未知 schema 拒绝且不写版本表
- JSON 导出，不包含 API Key；UI 证据同时保存导出文件摘要
- 单元测试、HTTP 流程、逐步确认、完整预览、计划冲突屏障、模型工具循环、旧库迁移、多步预算、取消/失败、跨日与并发领取测试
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
