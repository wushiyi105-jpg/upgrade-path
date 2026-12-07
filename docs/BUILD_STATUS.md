# Build Status

- 版本：`0.4.4`
- 状态：可运行产品切片，未正式验收
- 分支：`codex/initial-build`
- 代码 SHA：`e5cf8ed07e0b53711be33a62e5bce6aa5f230aa5`
- 作者：罗之之（与用户全局署名偏好 `shiyi` 的冲突未静默改动，见整改报告）

## 远端 CI 证据（代码 SHA e5cf8ed）

- CI run：`47666070384`，结论：全部通过
- lint：`146134203602` 通过；`uv sync --locked` 后跑 `ruff check app tests scripts migrations`，`uv lock --check` 通过
- test (3.10)：`146134203754` 通过，51 个 unittest 全通过，JUnit 已上传
- test (3.12)：`146134203641` 通过，51 个 unittest 全通过，JUnit 已上传
- wheel：`146134203334` 通过；源码树外安装后导入 `app.server`、`app.tools`、`migrations`，并用 wheel 建库到 `0004_preview_trust`
- migration：`146134203616` 通过；0.3.1、0.3.2、早期 0.4.0 空项目默认值、0.4.0 `remote_calls` 回填及未知 schema 拒绝均验证
- ui-evidence：`146134203723` 通过；Chromium 12 张截图，宽度 1280/768/390/360 与实际像素一致，横向溢出均为 0
- JUnit artifact：3.10 `15993997986`，`10,933` bytes，XML SHA-256 `dc80a95512f7d9218d4f480d02ff74e594bace3a1de6fc22e5fa07518d074852`；3.12 `15995035977`，`10,933` bytes，XML SHA-256 `875097017472b4ff7fa743c14477cc4bdbd60d7ce23063a69f1adc5613190a36`
- UI artifact：`15994731937`，`4,992,680` bytes，ZIP SHA-256 `42876e6fbdffa2b3899f52cfc0a004f312793ef95a9a9c27a2faafccdc630498`；manifest `4,831` bytes，SHA-256 `d8959a8a81f7521183010f96ec840ff0be4c6359d7fea83027db9df7796a4a67`
- Migration artifact：`15994179801`，`1,047` bytes；evidence `4,157` bytes，SHA-256 `d4f6b94174532aa20faf446787bcceeff64dad323460b6e14bdaf9f5982becba`
- UI manifest：`commit=e5cf8ed...`，`full_preview_output_chars=3047`，尾部标记 `TAIL-UI-EVIDENCE-MUST-BE-VISIBLE`，`confirmation_exact_digest=true`，导出 `version=0.4.2` 且不含 `sk-`
- UI 逐步截图：`10-observe-step1-1280.png`、`11-observe-step2-1280.png`、`12-observe-step3-390.png`，分别验证当前第 1/3、2/3、3/3 步；确认页同时显示计划 SHA-256 与项目 SHA-256
- 首次提交 `7eed6a7` 的 run `47665740507` 暴露 4 个测试断言问题（旧失效提示措辞、两个多步测试未用 observe 能力）；修正为 `e5cf8ed` 后同一套 51 例在两个 Python 版本均通过，未降低断言。

## 已实现

- 项目、依赖、计划、任务、能力运行、待确认发送、设置均落 SQLite
- 多页工作台：项目台、新建、项目详情、设置、帮助
- 风险评分由规则计算；模型给出放行决策、六阶段任务板与逐依赖兼容性判断，严格校验并绑定请求/输出/项目摘要后保存
- 迁移计划与四项能力（判断、解释、生成、工具观察）默认由 BYOK 模型完成；未配置时明确不可用
- 计划版本与 SHA-256 摘要绑定；预览使用项目/计划快照；确认、领取、终态写回均在事务内比较项目摘要与计划版本，冲突拒绝并保留新计划
- 独立端口/适配器：`app/ports` 声明 `StorePort`/`ModelClient`，`app/adapters` 提供 SQLite 与 OpenAI 兼容 HTTP 实现；`app/store.py`、`app/model.py` 保留兼容导出
- BYOK：AES-GCM 加密 Key、OpenAI 兼容端点、完整不截断发送预览、内容 SHA-256、配置代与 Key 指纹绑定
- 逐步外发确认：观察最多 3 步，每一步展示实际消息并单独确认；首步使用已保存原始消息，工具返回后构造下一步并恢复待确认，取消后不再发送；模型不能改写用户粘贴的观察文本
- 明确标注的离线回退：规则草稿 `model_driven=false`、`provider=local-draft`，不生成或覆盖正式计划
- 超时 1–60 秒、输出上限；每日预算按实际请求尝试的 UTC 自然日计数，`remote_attempts` 追加账本在领取事务内先写入，待确认、取消、失败、过期均不丢失；失败后本地回退
- 待确认发送可取消；运行中的上游请求不可强制终止
- 结果与终态单事务写回，`claim_token` 阻止迟到结果覆盖 failed/expired/completed
- Alembic 版本化迁移：`0001_initial` 可修复 0.3.1 基线，`0002_stepwise_pending` 增加逐步确认字段，`0003_remote_attempts` 修复遗漏列、归一化旧默认值并建立预算账本，`0004_preview_trust` 增加 `preview_schema` 并把缺少可信项目快照/摘要或逐步观察授权的旧 pending/running 标记过期；0.3.1/0.3.2/早期 0.4.0 先识别后按序升级，未知 schema 拒绝且不写版本表
- 预览信任门禁：只有 `preview_schema=1`、项目/计划/消息摘要一致、逐步观察步数与已确认工具轨迹齐全的 pending 才能进入领取；旧数据保留但明确失效，必须重新预览，不会以空项目继续发送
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
