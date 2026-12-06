# Build Status

- 版本：`0.3.1`
- 状态：可运行产品切片，未正式验收
- 分支：`codex/initial-build`
- 代码 SHA：`39e8f1f5499408ea53964eba8661a2b69556153c`（本文件所在提交仅补记证据，不改变运行代码）
- 作者：罗之之（与用户全局署名偏好 `shiyi` 的冲突未静默改动，见整改报告）


## 远端 CI 证据（代码 SHA 39e8f1f）

- CI run：`47621243691`，结论：全部通过
- lint：`145992577404` 通过；`uv lock --check` 通过
- test (3.10)：`145992577469` 通过，24 个 unittest 全通过
- test (3.12)：`145992577364` 通过，24 个 unittest 全通过
- wheel：`145992577152` 通过，源码树外安装并 `upgrade-path --help` / 模块导入成功
- ui-evidence：`145992577353` 通过；Chromium 9 张截图，1280/768/390/360 实际像素宽与视口一致，横向溢出均为 0
- UI artifact：`15975497749`，`3,337,737` bytes，digest `sha256:2f7396baa4b8325ccf0db737f058ec1d6c21089b39518f218fc9732333fcf5ed`
- UI manifest：`commit=39e8f1f...`，`full_preview_output_chars=3047`，尾部标记 `TAIL-UI-EVIDENCE-MUST-BE-VISIBLE`，`confirmation_exact_digest=true`

## 已实现

- 项目、依赖、计划、任务、能力运行、待确认发送、设置均落 SQLite
- 多页工作台：项目台、新建、项目详情、设置、帮助
- 风险评分、放行策略、六阶段任务板
- 四项本地能力：判断、解释、生成、工具观察
- BYOK：AES-GCM 加密 Key、OpenAI 兼容端点、完整不截断发送预览、内容 SHA-256、配置代与 Key 指纹绑定
- 超时 1–60 秒、输出上限、每日调用预算、失败后本地回退
- 待确认发送可取消；运行中的上游请求不可强制终止
- 工具观察按 PASS/FAIL 更新任务状态，只读工具注册表记录两步轨迹并选择不同下一步
- 结果与终态单事务写回，`claim_token` 阻止迟到结果覆盖 failed/expired/completed
- JSON 导出，不包含 API Key
- 单元测试、HTTP 流程、完整预览、迟到写回与合成模型端点测试
- `uv.lock` 与 `uv lock --check`；GitHub Actions：Python 3.10 / 3.12、wheel 外安装、Chromium UI 证据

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
