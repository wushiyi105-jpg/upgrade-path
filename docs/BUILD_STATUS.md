# Build Status

- 版本：`0.3.1`
- 状态：可运行产品切片，未正式验收
- 分支：`codex/initial-build`
- HEAD / CI：以远端分支最新提交与 GitHub Actions 为准
- 作者：罗之之

## 已实现

- 项目、依赖、计划、任务、能力运行、待确认发送、设置均落 SQLite
- 多页工作台：项目台、新建、项目详情、设置、帮助
- 风险评分、放行策略、六阶段任务板
- 四项本地能力：判断、解释、生成、工具观察
- BYOK：AES-GCM 加密 Key、OpenAI 兼容端点、完整不截断发送预览、内容 SHA-256、配置代与 Key 密文指纹绑定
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
