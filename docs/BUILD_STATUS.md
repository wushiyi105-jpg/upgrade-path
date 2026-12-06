# Build Status

- 版本：`0.4.2`
- 状态：可运行产品切片，未正式验收
- 分支：`codex/initial-build`
- 代码 SHA：本轮 0.4.2 提交后回填
- 作者：罗之之（与用户全局署名偏好 `shiyi` 的冲突未静默改动，见整改报告）

## 远端 CI 证据（0.4.2，待回填）

- 本轮代码 SHA、run ID、JUnit/wheel/migration/UI 证据在远端 CI 完成后回填。
- wheel job 建库断言到 `0004_preview_trust`，`alembic heads` 唯一 head。
- 迁移证据覆盖 0.3.1、0.3.2、早期 0.4.0 空项目默认值、未知签名拒绝、账本保留。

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
- Alembic 版本化迁移：`0001_initial` 可修复 0.3.1 基线，`0002_stepwise_pending` 增加逐步确认字段，`0003_remote_attempts` 修复遗漏列、归一化旧默认值并建立预算账本，`0004_preview_trust` 增加 `preview_schema` 并把缺少可信项目快照/摘要或逐步观察授权的旧 pending/running 标记过期；0.3.1/0.3.2/早期 0.4.0 先识别后按序升级，未知 schema 拒绝且不写版本表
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
