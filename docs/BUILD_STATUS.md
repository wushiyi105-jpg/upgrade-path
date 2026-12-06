# Build Status

- 版本：`0.3.2`
- 状态：可运行产品切片，未正式验收
- 分支：`codex/initial-build`
- 代码 SHA：`825bae85d0a09af657a777856fb8970a7dde311f`
- 作者：罗之之（与用户全局署名偏好 `shiyi` 的冲突未静默改动，见整改报告）


## 远端 CI 证据（代码 SHA 825bae8）

- CI run：`47630293157`，结论：全部通过
- lint：`146021044289` 通过；`uv sync --locked` 后跑 `ruff check app tests`，`uv lock --check` 通过
- test (3.10)：`146021044086` 通过，33 个 unittest 全通过，JUnit 已上传
- test (3.12)：`146021044316` 通过，33 个 unittest 全通过，JUnit 已上传
- wheel：`146021044313` 通过，`uv build --wheel` 后在源码树外安装并 `upgrade-path --help` / 模块导入成功
- ui-evidence：`146021044342` 通过；Chromium 9 张截图，1280/768/390/360 实际像素宽与视口一致，横向溢出均为 0
- JUnit artifact：3.10 `15979562230`，`1,400` bytes，digest `sha256:4726fd20b2666ad3ca117b21e3be5e2722998b954422f3546cfd21b18b4a37b2`；3.12 `15978933224`，`1,402` bytes，digest `sha256:31aefccc4f77653a8d85052754c6846ec483b11b2a51d8d1cb2936e19af2fc60`
- UI artifact：`15979169129`，`3,404,199` bytes，digest `sha256:038170d820c3a25a2a2474e3a0cfad92f06cdc00f66ef995133c709ff389f38b`
- UI manifest：`commit=825bae8...`，`full_preview_output_chars=3047`，尾部标记 `TAIL-UI-EVIDENCE-MUST-BE-VISIBLE`，`confirmation_exact_digest=true`

## 已实现

- 项目、依赖、计划、任务、能力运行、待确认发送、设置均落 SQLite
- 多页工作台：项目台、新建、项目详情、设置、帮助
- 风险评分、放行策略、六阶段任务板
- 四项本地能力：判断、解释、生成、工具观察
- 计划版本与 SHA-256 摘要绑定；预览使用计划快照；确认、领取、终态写回均在事务内比较版本，冲突拒绝并保留新计划
- BYOK：AES-GCM 加密 Key、OpenAI 兼容端点、完整不截断发送预览、内容 SHA-256、配置代与 Key 指纹绑定
- 有界模型工具循环：最多 3 步，只允许 `read_project`、`read_plan`、`read_dependencies`、`read_validation_output` 与 `finish`；先实际观察再决定下一步，记录输入、参数、观察、决策与终止原因；模型不能改写用户粘贴的观察文本
- 明确标注的离线回退：无 BYOK 时使用本地规则，结果 `model_driven=false`
- 超时 1–60 秒、输出上限、每日调用预算、失败后本地回退
- 待确认发送可取消；运行中的上游请求不可强制终止
- 结果与终态单事务写回，`claim_token` 阻止迟到结果覆盖 failed/expired/completed
- JSON 导出，不包含 API Key
- 单元测试、HTTP 流程、完整预览、计划冲突屏障、模型工具循环、迟到写回与合成模型端点测试
- `uv.lock` 与 `uv lock --check`；GitHub Actions：锁定安装、Python 3.10 / 3.12 JUnit、wheel 外安装、Chromium UI 证据

## 未实现

- 独立 `ports/adapters` 包与 Alembic 迁移；当前端口为 `model.complete/store`，适配器为 SQLite/HTTP/AES-GCM，迁移为 `_init` 加 `ALTER TABLE`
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
