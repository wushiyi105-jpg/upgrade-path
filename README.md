# Upgrade Path

依赖与 API 升级的迁移工作台：把版本变化变成风险判断、六阶段任务板、迁移命令与可复核的验证记录。

当前版本 `0.3.0`，是可运行产品切片，**不是正式商用验收**。

## 为什么不是一张表单

- 项目、依赖、计划、任务、能力运行记录、待确认发送与设置都落 SQLite
- 风险分不是只看版本号：主版本、破坏性标记、依赖数量和验证状态一起评分
- 每个依赖生成冻结、兼容性、迁移、验证、灰度、回滚六阶段任务
- 工具观察接受粘贴的测试/迁移输出，按 PASS/FAIL 更新任务状态
- 可选 BYOK：Key 服务端加密，发送前展示范围并等待确认，带超时、预算与本地回退
- 页面明确区分“已完成切片”和“未实现边界”

## 页面

- `/` 项目台：项目、计划、阻断与任务统计
- `/projects/new` 新建升级项目
- `/projects/<id>` 项目工作台：依赖表、风险证据、任务板、四项能力与发送确认
- `/settings` 模型与边界：本地模拟 / BYOK、连接检查
- `/help` 使用说明
- `/api/health` 健康检查

## 四项能力

| 能力 | 本地模式 | BYOK 模式 |
|---|---|---|
| 判断 | 本地规则给出 go / canary / block 与风险分 | 确认后由兼容模型给出判断 |
| 解释 | 逐条解释主版本、破坏性、组合风险与验证状态 | 确认后由模型解释风险 |
| 生成 | 生成包管理器升级命令与迁移检查清单 | 确认后由模型生成命令与清单 |
| 工具观察 | 解析粘贴的 PASS/FAIL 输出并回写任务板 | 确认后由模型解释，任务状态仍由确定性解析回写 |

BYOK Key 只写不回显，AES-GCM 加密存 SQLite；发送预览绑定端点、模型、Key 指纹、超时与输出上限；每日调用预算在预览和确认两处检查。开始的上游请求不能中途撤销，失败后可回退本地能力。

## 本地运行

```bash
python -m pip install -e .
python -m app.cli demo
python -m app.cli serve --port 8080
```

默认数据库 `data/app.db`，可用 `--db` 或 `APP_DB` 指定。BYOK 加密密钥默认存数据库同目录 `.byok.key`；部署可用 32 字节 base64/hex 的 `UPGRADE_PATH_SECRET_KEY` 覆盖。

## 测试

```bash
python -m unittest discover -s tests -v
```

本仓的 CI 在 Python 3.10 与 3.12 上运行领域、持久化、HTTP 流程与合成模型端点测试。

## 目录

```text
app/domain.py   版本、依赖、风险、计划、任务、观察
app/ai.py       本地能力与 BYOK 提示词/解析
app/model.py    OpenAI 兼容受控 HTTP 客户端
app/security.py 服务端 Key 加密
app/store.py    SQLite 持久化与发送确认
app/server.py   多页工作台与 JSON 导出
app/cli.py      demo / list / serve
docs/           产品、页面、能力、构建状态与参考
tests/          领域、存储、HTTP 与合成模型端点测试
```

## 边界

- 不自动修改生产仓库或数据库
- 不执行用户粘贴的命令
- 没有多人权限、审批流、并发租约
- 真实模型只有合成端点协议测试，没有同 SHA 四档 UI 与商用验收证据
- 开始的上游模型请求不能中途强制终止
- 当前不是正式验收通过

作者：罗之之 · GitHub @wushiyi105-jpg · 15071889700
