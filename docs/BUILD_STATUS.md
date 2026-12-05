# Build Status

- 版本：`0.2.0`
- 状态：可运行产品切片，未正式验收
- 分支：`codex/initial-build`
- HEAD：`4545b0e8f2b53fab121af125740c66a04d6adabb`
- CI：`47557163283` success（Python 3.10 / 3.12）
- 测试：14 个，0 失败
- 作者：罗之之

## 已实现

- 项目、依赖、计划、任务、能力运行、设置均落 SQLite
- 多页工作台：项目台、新建、项目详情、设置、帮助
- 风险评分、放行策略、六阶段任务板
- 四项本地能力：判断、解释、生成、工具观察
- 工具观察按 PASS/FAIL 更新任务状态
- JSON 导出
- 单元测试与 HTTP 流程测试
- GitHub Actions：Python 3.10 / 3.12

## 未实现

- 真实模型适配器、BYOK 加密、发送确认、预算与取消
- 多人权限、审批流、并发租约
- 生产环境执行器与真实工具调用
- 同 SHA 的四档 UI 截图与正式证据包
- 商用验收

## 本地入口

```bash
python -m app.cli demo
python -m app.cli serve --port 8080
```

测试由远端 CI 运行；本地开发只做语法检查和手工产品入口验证。
