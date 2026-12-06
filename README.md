# Upgrade Path

依赖与 API 升级的迁移工作台：把版本变化变成风险判断、六阶段任务板、迁移命令与可复核的验证记录。

当前版本 `0.4.2`，是可运行产品切片，**不是正式商用验收**。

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
| 工具观察 | 只读工具注册表解析 PASS/FAIL，记录轨迹并按结果选择下一步 | 每一步实际消息都先预览并单独确认；模型依据实际工具返回选择下一步，最多 3 步 |

BYOK Key 只写不回显，AES-GCM 加密存 SQLite；发送预览展示完整、不截断的消息，保存内容 SHA-256、配置代次、Key 指纹、端点、模型、超时与输出上限；确认时在同一事务复核，任一变化即拒绝发送。预览同时绑定项目快照、计划版本和内容 SHA-256，项目或计划在预览后变化时旧结果不会覆盖当前状态。工具观察最多 3 步，但**每一步都单独展示实际消息并等待确认**：首步使用首次确认保存的原始消息；工具返回后，用实际 observation 构造下一步消息，绝不自动续发。模型只能使用四个登记只读工具，不能改写用户粘贴的观察文本或直接写计划。每日预算按实际请求尝试的 UTC 自然日计数，`remote_attempts` 追加账本在领取事务内先写入，待确认、取消、失败、过期均不会丢失已发生调用；结果与终态一次事务写回，迟到结果不能覆盖已恢复状态。开始的上游请求不能中途撤销，失败后可回退本地能力。

数据库启动时运行 Alembic。现有 0.3.1 与 0.3.2 旧库会先按表/列签名识别，再按 `0001_initial` → `0002_stepwise_pending` → `0003_remote_attempts` → `0004_preview_trust` 顺序升级；0.3.1 缺失的计划版本和待确认快照列会补齐，0.3.2/早期 0.4.0 的旧 pending/running 若没有可信项目快照、发送摘要或逐步授权，会保留记录但标记为过期并要求重新预览，未知 schema 直接报错且不写版本表。

## 本地运行

```bash
uv sync --locked
uv run python -m app.cli demo
uv run python -m app.cli serve --port 8080
```

没有 uv 时也可用 `python -m pip install -e .`。

默认数据库 `data/app.db`，可用 `--db` 或 `APP_DB` 指定。BYOK 加密密钥默认存数据库同目录 `.byok.key`；部署可用 32 字节 base64/hex 的 `UPGRADE_PATH_SECRET_KEY` 覆盖。

## 测试

```bash
uv sync --locked
uv run python -m xmlrunner discover -s tests -v --output-file artifacts/junit/local.xml
```

本仓的 CI 先用 `uv sync --locked` 安装锁定依赖，再在 Python 3.10 与 3.12 上运行领域、持久化、HTTP 流程、逐步确认、完整预览、计划版本冲突、模型工具循环、迟到写回与合成模型端点测试，并分别上传 JUnit；另有 Alembic 旧库迁移、wheel 外安装和 Chromium UI 证据 job。`uv.lock` 由 `uv lock --check` 校验。

## 目录

```text
app/domain.py          版本、依赖、风险、计划、任务、观察
app/ai.py              本地能力与 BYOK 提示词/解析、逐步发送与摘要
app/tools.py           只读业务工具注册表与观察轨迹
app/ports/             模型与存储端口协议
app/adapters/          SQLite、OpenAI 兼容 HTTP 具体适配器
app/migrations.py      Alembic 启动迁移与基线处理
app/security.py        服务端 Key 加密
app/store.py           SQLite 适配器兼容导出
app/server.py          多页工作台与 JSON 导出（接口层）
app/cli.py             demo / list / serve
migrations/            Alembic 版本化迁移（0001 基线、0002 逐步确认）
docs/                  产品、页面、能力、构建状态、商用交付对照与参考
tests/                 领域、存储、HTTP、逐步确认与合成模型端点测试
```

## 边界

- 不自动修改生产仓库或数据库
- 不执行用户粘贴的命令
- 没有登录、多人权限、审批流、数据隔离、并发租约
- 真实模型只有合成端点协议测试；没有真实用户试用、账单对账与商用验收
- 开始的上游模型请求不能中途强制终止
- 当前不是正式商用验收通过；详细对照见 `docs/DELIVERY_STANDARD.md`

作者：罗之之 · GitHub @wushiyi105-jpg · 15071889700
