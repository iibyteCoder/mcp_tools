# zentao-cli

面向用户、脚本和智能体的禅道 CLI 3.3.1。按业务领域组织命令，支持 Bug 查询、证据导出、稳定账号指派与安全创建、任务查看、编辑与完成、工时登记与本人记录编辑、每日工作汇总。写操作共享冻结计划、操作记录和业务回读核验。

当前已在禅道 12.4.2 Legacy Session API 上完成真实只读验证；任务编辑/完成与工时新增/编辑在本地禅道 12.5.3（`--profile local`）完成过真写回归。REST v1 adapter 已隔离，但尚无真实新版环境验收，且明确报告不支持 Bug workflow。

## 安装

```powershell
# 在仓库根执行：dev 依赖组（pytest/ruff/mypy）只在根 pyproject.toml 定义；
# 在包目录内同步不会安装 dev 组，还会卸载已装的检查工具。
uv sync --all-groups
uv tool install --editable packages\zentao-cli --force
```

Python 口径：本包声明 `requires-python >=3.11`，在 Python 3.11+ 环境运行，类型检查也使用 3.11 口径（包内 `pyproject.toml` 的 `[tool.mypy] python_version = "3.11"`）；仓库其他成员包仍保持 `>=3.10`。

项目使用标准 `src` 布局。无参数显示帮助；REPL 只能通过显式 `zentao-cli debug repl` 启动，智能体应始终使用一次性命令。

## 配置与诊断

```powershell
zentao-cli system profile set `
  --name company `
  --base-url http://zentao.example.test/zentao/user-login.html `
  --account your-account `
  --backend auto `
  --default

zentao-cli --profile company system auth store
zentao-cli --profile company --json system doctor
```

配置文件只保存地址、账号等非敏感信息。密码只能进入操作系统凭据库或临时 `ZENTAO_PASSWORD` 环境变量，不得进入仓库、参数或输出。TOML 读写使用 `tomllib`/`tomli-w`，保存时保留未知顶层键与未知 profile 键，避免覆盖其他工具或更新版本写入的字段。

`credentials.source` 精确返回 `environment|keyring|missing|unavailable`。密码只进操作系统凭据库；Legacy 后端首次登录后把 Session 缓存在 `system profile path` 输出的 `config.toml` 同目录下的 `sessions/<指纹>.json`（POSIX 下 0600，Windows 依赖用户目录 ACL；每次写入前清理已过期项，删除该目录即可强制重新登录），不占用系统凭据库。后续进程先用只读 `my-profile` 验证并复用它，避免每条一次性命令都在 WebUI 形成新的登录记录。本地 Session 最长保留 8 小时，按服务器、账号和后端隔离，并由跨进程锁合并并发冷登录；缓存读写失败只降级为本次不缓存，不使命令失败。REST v1 暂不复用 Session。

`system auth check` 和 doctor 的 `authentication` 返回 `method`（`password-login|cached-session`）、`session_reused` 和安全的 `session_age_seconds`，绝不返回 Session、Cookie 或密码。doctor 复用连接时已经验证的身份；`timings_ms` 分别报告配置、凭据、连接、服务器、身份和总耗时。doctor 与 `org user me` 的身份严格只包含 `id/account/display_name`。`system auth store` 会使旧 Session 失效；`system auth clear` 同时删除本地密码和 Session，但不会向服务端发送 logout。Legacy 只读请求若在命令执行中明确遇到 Session 过期，会在认证锁内刷新并重试一次；写请求不会自动重放。恢复失败统一返回退出码 3 和 `SESSION_EXPIRED`，并给出 `system auth check`/`system auth store` 恢复动作。

v3 采用“领域、单数资源、动作”命令路径；旧版根命令不保留别名。全局参数放在领域之前，`--help` 可离线使用，不读取配置或凭据。

目标命令树：

```text
system doctor
system profile list|show|set|path
system auth store|check|clear
system server probe
org user me
project project list
product product list
project build list
project task list|show|inspect|edit|finish
work effort list|add|edit
work daily show|export
qa bug list|show|export|options|create|assign|resolve|comment
system capability list|show
ops apply|show|verify|resume
system file download
debug raw get
debug repl
```

## 统一机器协议

`--json` 的普通成功和失败都使用 `zentao-cli.response/v2`：

```json
{
  "schema": "zentao-cli.response/v2",
  "ok": true,
  "command": "qa.bug.list",
  "data": {},
  "meta": {"profile": "company", "backend": "legacy"}
}
```

错误包含稳定 `code`、面向人的 `message`、`retryable` 和供智能体自纠的 `details`。任何 `ok:false` 都对应非零退出码。厂商响应只会出现在 `data.vendor`，且所有外部 sink 都递归清理密码、Hash、Token、Cookie、Session、Authorization、Secret 等敏感字段。JSONL 使用 `zentao-cli.stream/v2` 的 `item`、`summary`、`error` 记录；写入文件时，stdout 仍返回稳定摘要。

## 查询与详情

```powershell
# 指派范围
zentao-cli --profile company --json qa bug list `
  --scope assigned --status active --limit 500 --format json

# 多项目 JSONL
zentao-cli --profile company qa bug list `
  --scope project --project-id 494 --project-id 518 `
  --limit 1000 --format jsonl --output .zentao\bugs.jsonl

# 产品范围
zentao-cli --profile company --json qa bug list `
  --scope product --product-id 62 --limit 100

# 按需视图
zentao-cli --profile company --json qa bug show 71482 --view overview
zentao-cli --profile company --json qa bug show 71482 --view description
zentao-cli --profile company --json qa bug show 71482 --view timeline
zentao-cli --profile company --json qa bug show 71482 --view metadata
zentao-cli --profile company --json qa bug show 71482 --view full
zentao-cli --profile company --json qa bug show 71482 --view raw
```

`qa bug list` 永不返回 raw。只有审计解析或寻找尚未结构化的厂商字段时才使用 `--view raw`。

## 导出证据

```powershell
zentao-cli --profile company --concurrency 8 --json qa bug export 71482 71522 `
  --output .zentao\bugs --attachments all

# 仅在确实需要逐文件结果时
zentao-cli --profile company --json qa bug export 71482 --details
```

默认 stdout 只包含 root、请求数、成功数和失败项；`--details` 才展开逐 Bug 文件。每个目录使用 `zentao-bug-export/v7`：

```text
<root>/<bug-id>/
├── README.md
├── description.md
├── timeline.md
├── metadata.json
├── raw.json
├── manifest.json
└── attachments/
```

始终先读 `README.md`，再按导航读取最小必要文件。`raw.json` 是未经领域建模但已经安全净化的厂商事实。

`--overwrite` 只刷新 CLI 保留的六个根文件：`README.md`、`description.md`、`timeline.md`、`metadata.json`、`raw.json`、`manifest.json`。其他本地资产全部保留，包括任意命名的冻结计划、嵌套证据、未知文件和空目录。附件目录是共享空间；只有旧清单中明确登记的附件允许被本次成功下载替换。同路径未知资产、文件/目录冲突、无法识别的旧清单及链接会拒绝刷新，保留原资料。

`--attachments none` 只表示本次不下载，仍保留已有附件。`all` 也不删除未下载、下载失败或已从服务端移除的旧附件；旧清单中的保留项标记 `retained: true`，表示历史本地资料，不代表本次服务器核验。结果中的附件数量只计算本次成功下载；未登记的本地附件作为本地资产保留，不冒充服务器附件。

资料包沿用同级暂存目录构建、备份旧目录、发布和失败回滚。合并在下载完成后执行，保留下载期间更新的本地记录。冲突或合并失败不改原目录；发布失败或任务取消时恢复旧目录。中断后遗留的 `.<id>.<uuid>.backup` 是恢复资料，后续导出会停止并提示核对，不能直接删除后重试。

单文件读取已统一命名：

```powershell
zentao-cli --profile company --json system file download 299343 png `
  --output .zentao\299343.png
```

## 安全解决 Bug

先使用正式版本目录，不要通过 Raw 猜 ID：

```powershell
zentao-cli --profile company --json project build list --project-id 494 --search 1.1
zentao-cli --profile company --json project build list --product-id 62 --search v1.1.1
```

`project-id` 与 `product-id` 必须二选一。inspect 的 `allowed_builds` 返回 `id/name/project_id/product_id`；`--build` 接受 ID、`trunk` 或唯一完整显示名。名称歧义时必须改用 ID，绝不模糊猜测。计划同时展示原始输入、最终 ID 和名称，POST 只提交最终 ID。

默认生成冻结计划；`--inspect` 读取前置事实，`--execute` 显式生成并执行同一计划。需要审批或跨进程执行时导出计划后使用 `ops apply`：

```powershell
zentao-cli --profile company --json qa bug resolve 70455 --inspect

zentao-cli --profile company --json qa bug resolve 70455 --plan-out resolve-plan.json `
  --resolution fixed --build trunk --comment "修复完成"

zentao-cli --profile company --json ops apply --plan-file resolve-plan.json
```

支持 `fixed|bydesign|duplicate|external|notrepro|postponed|willnotfix`。`fixed` 必须指定字符串 build，`trunk` 合法；`duplicate` 必须指定 `--duplicate-bug`。

apply 固定执行：读取当前事实 → 校验状态、权限、能力和参数 → 核对冻结计划的服务器、账号、目标和前置条件 → 只向 `bug-resolve-{id}.json` POST 白名单字段 → 回读 → 验证状态、解决方案、版本、人员和 Resolved 历史。POST 超时后先回读，绝不盲目重发；已达到相同目标返回幂等成功，不同目标或状态冲突则拒绝。

未经用户明确批准具体 Bug ID，不得执行 `ops apply` 或 `--execute`。真实自动化验收只允许 `--inspect`、`--plan` 和其他只读命令。

Bug 指派使用稳定账号，不根据显示名称猜测负责人。默认只生成冻结计划；核对计划后再使用同一计划执行：

```powershell
zentao-cli --profile company --json qa bug assign 73882 --assignee songmd --plan-out assign-plan.json
zentao-cli --profile company --json ops apply --plan-file assign-plan.json
```

指派计划只提交 `assignedTo` 字段，执行前校验 Bug 的冻结前置字段，执行后回读确认负责人账号且其他业务字段未被改变。POST 超时或回读失败时先用 `ops verify` 只读核验；`ops resume` 遵循操作记录，仅在尚未提交时继续，已尝试写入不会自动重发；REST v1 不支持该操作。

## 创建 Bug

`qa bug create` 默认只生成冻结计划，不发送 POST；`--execute` 才按同一计划提交一次，也可以把 `--plan-out` 保存的计划交给 `ops apply --plan-file` 执行。创建与任务、工时、备注、解决写入共用冻结计划、操作记录和业务回读核验；`qa bug options` 只读发现创建表单。两者都只支持 Legacy 后端，REST v1 返回 `CAPABILITY_UNAVAILABLE`。

```powershell
# 只读：模块树、类型、严重度、优先级、影响版本、可指派账号与服务器默认值
zentao-cli --profile company --json qa bug options --product-id 62 --project-id 369

# 默认只生成冻结计划（零 POST），可先审阅再执行
zentao-cli --profile company --json qa bug create --product-id 62 --project-id 369 `
  --title "课堂报告页面加载失败" --steps-file .zentao\steps.txt `
  --module-id 3874 --type codeerror --severity 3 --priority 3 `
  --assigned-to your-account --opened-build trunk `
  --plan-out .zentao\bug-create-plan.json

# 显式执行：同一计划只写入一次
zentao-cli --profile company --json ops apply --plan-file .zentao\bug-create-plan.json
```

参数：`--product-id`、`--title` 必需；`--steps` 与 `--steps-file` 必须且只能二选一；`--type`、`--severity 1-4`、`--priority 1-4`、`--assigned-to`、`--module-id`、`--project-id`、`--branch`、`--opened-build`（可重复）、`--mailto`（可重复）、`--keywords`、`--deadline`、`--image`（可重复，PNG）、`--plan-out`、`--execute`。`--plan-out` 拒绝覆盖已存在文件；`--execute` 是生成同一计划并立即执行的便捷入口。

`qa bug options` 只发送 GET。模块、类型、严重度、优先级、影响版本和可指派账号以服务端表单为权威来源：本地不设类型硬白名单（服务端返回的 `suggest` 等值照常可用），默认类型/版本/等级取服务端选项；`assignee_evidence` 为 `form-select|unavailable`，`truncated` 标出被截断的集合。人员列表不可用时降级为 `unavailable`，不阻断表单选项，也不在本地拒绝 `--assigned-to`。

创建语义：

- 计划冻结白名单载荷与前置状态（产品、项目、模块、`before_max_bug_id`、`existing_bugs` 同标题候选、影响版本来源）；每次重新生成计划都是新的业务意图，同一计划重复执行只做核验、不重写。
- `openedBuild` 只以创建页表单为准；创建页不可读时依次降级为字段选项 `field-options` 或 `unvalidated`，不拿上游字段端点的少量选项误拒表单合法值。`branch` 仍按服务端版本选项校验。
- 回读结果有三种：`created`（本次新建）、`duplicate_existing`（同名 Bug 已存在，返回既有 ID）、`unknown`（无法证明，命令以稳定错误失败，不重发）。
- 执行前是客户端前置幂等闸门：先按产品最近 Bug 列表（有界扫描最近 50 条）做标题归一化精确匹配（含已关闭/已解决），已有同名 Bug 时**不上传附件、不发 POST**，返回 `outcome=duplicate_existing`、`bug_id`=既有 ID、`matched=["title"]`、`existing=true`；计划生成后才出现的同标题 Bug 同样在执行时被拦下，不会写入第二份。
- POST 超时或结果不确定时先回读产品最近 Bug：仅当「标题相同 + 打开者是当前账号 + ID 大于冻结的 `before_max_bug_id`」恰好命中 1 条才认领为 `created`（`adopted: true`）；多条候选或无法唯一定位时返回 `WRITE_OUTCOME_UNKNOWN`，绝不自动重发。
- 无法确认是否已有同标题 Bug（产品列表读取失败且重试一次仍失败）时返回 `PRECONDITION_FAILED` 且不创建；认证失败仍按认证错误上报。
- 图片仅 PNG：单张 ≤ 10 MiB、最多 10 张；计划冻结每张的路径、字节数和 SHA-256，执行时字节变化即拒绝。图片先逐张上传再提交同一表单；上传未成功则不创建（`OPERATION_NOT_SUBMITTED`）。回读同时校验图片文件 ID 出现在附件中，且 `file-read-{id}.png` 出现在步骤正文。
- 标题必须单行且 ≤ 255 字符，步骤 ≤ 20 000 字符，截止日期为 ISO 日期（`YYYY-MM-DD`）；`--opened-build`、`--mailto`、`--keywords` 支持逗号或空格分隔并去重（上限 5/5/10）。
- 类型、模块、等级、指派账号不在服务端选项内时分别返回 `TYPE_NOT_AVAILABLE`、`MODULE_NOT_IN_TREE`、`LEVEL_NOT_AVAILABLE`、`ASSIGNEE_NOT_AVAILABLE`。
- 不支持批量创建、`edit/close/activate` 等生命周期写入、REST 写和非 PNG 附件。`system capability show bug.create` 报告 legacy-only、单目标、服务端权威、`png` 附件与 10 张/10 MiB 上限；`bug.options` 报告 legacy-only、服务端权威，`limits.includes` 声明 `modules/types/versions`，命令同时返回严重度、优先级与可指派账号。

`qa bug create` 与 `qa bug options` 的真实服务覆盖以本批验收报告为准；能力目录当前把它们标记为 `controlled-tests`。

## 备注、图片与操作恢复

```powershell
zentao-cli --profile company --json system capability list
zentao-cli --profile company --json qa bug comment 63409 --inspect
zentao-cli --profile company --json qa bug comment 63409 --plan `
  --body-file note.txt --attachment screen.png --plan-out comment-plan.json
zentao-cli --profile company --json ops apply --plan-file comment-plan.json
zentao-cli --profile company --json ops show OPERATION_UUID
zentao-cli --profile company --json ops verify OPERATION_UUID
```

正文以 UTF-8 文件或 `--body` 输入，纯文本安全转义；去除空行及每行首尾空白，中文内容不做模糊匹配。plan 保存目标、当前账号/服务器指纹、规范化正文、业务字段和图片 SHA-256。plan/inspect 不发生远端写入；本地计划与执行记录保存在系统用户数据目录下的 `zentao-cli/operations`，默认保留，不自动删除。记录包含业务正文；不含 Session、Cookie 或上传 album 标识。

可重复传入 `--attachment`，目前最多 10 张 PNG、每张最多 10 MiB。apply 前冻结图片字节，逐张上传后提交备注，再核对目标 action 的真实图片 src 和下载内容 SHA-256。Legacy 的普通附件列表会排除编辑器内嵌图片，因此不能以是否出现在该列表判断成功。

编辑本人已有备注：在生成计划时增加 `--edit-action ACTION_ID`。它替换该备注的完整正文和内嵌图片，不保留未列入新计划的图片引用；不会删除旧文件。计划冻结旧备注摘要，执行前检查归属、类型及内容未变化。只允许该 Bug 下当前账号创建的 Commented 记录。

同一计划重复 apply 会读取本地记录并验证，绝不盲目重发。每次新建 plan 都代表新的业务意图，即使正文相同也不是重试。请求超时、部分上传或崩溃后先用 `ops verify`，它只读取远端。`ops resume UUID` 仅能继续尚未写入的备注计划，或验证已尝试的提交；不能跨进程重建已丢失的上传 album，不自动重传或清理孤立文件。resolve 也使用冻结计划与执行记录，不提供自动重发。

旧版本（2.2）操作记录不再核验：`ops verify`/`ops resume` 对缺少当前 `schema_version` 的操作记录（解决、备注、创建）统一返回 `UNSUPPORTED_RECORD`，需用当前版本重新生成计划。

独立备注、本人备注编辑及图片发布已在 Legacy 12.4.2 上实际核验。REST v1 暂不支持这些写入。`system capability` 给出操作级实现能力和限制，不能代表当前对象授权；未知权限如实报告 unknown。

当前扩展规则与模块边界见 [ZENTAO.md](ZENTAO.md) 与下方架构说明。

## 任务、工时与日报

```powershell
zentao-cli --profile company --json project task list --project-id 494 --limit 100
zentao-cli --profile company --json project task inspect 123
zentao-cli --profile company --json project task edit 123 --name "新标题" --assigned-to account `
  --pri 2 --estimate 12 --remaining 8 --real-started 2026-12-16 --deadline 2026-12-20 `
  --description-file task.md --comment "调整任务范围" --plan-out task-plan.json
zentao-cli --profile company --json project task finish 123 --comment-file done.md `
  --finished-date 2026-12-16 --consumed-hours 0 --plan-out finish-plan.json
zentao-cli --profile company --json ops apply --plan-file finish-plan.json
zentao-cli --profile company --json work effort list --task-id 123 --account your-account --date 2026-09-04
zentao-cli --profile company --json work effort add --task-id 123 --date 2026-09-04 `
  --hours 2.5 --remaining 4 --content "完成接口排查" --plan-out effort-plan.json
zentao-cli --profile company --json work daily show --task-id 123 --task-id 456 `
  --date 2026-09-04 --account your-account
zentao-cli --profile company --json work daily export --task-id 123 --date 2026-09-04 `
  --format markdown --output daily.md
```

任务编辑、任务完成、工时新增和本人记录编辑默认生成计划，显式 `--execute` 才执行。`project task edit` 接受 `--name`、`--description-file`、`--assigned-to`、`--pri 1-4`、`--estimate`、`--remaining`、`--real-started`、`--deadline`，并可用 `--comment/--comment-file` 只写一条独立备注；`project task finish` 是终态动作，任务变 `done`、完成备注必填（`--comment` 或 `--comment-file`），完成日期默认当天、`--consumed-hours N` 表示本次新增消耗（默认 0）；`consumed` 是求和后的总值，服务端只认它，完成页的 `currentConsumed` 只是 UI 输入（页面 JS 会在提交前改写为 `base+currentConsumed`），3.3.1 起 CLI 直接提交 `consumed=base+N`：`currentConsumed` 在 N>0 时为 `N`，N=0 时为 `"0.0"`（12.5.3 拒绝 `"0"` 与省略），完成后 `left=0`；完成后只能在禅道侧重新激活。`finish` 只接受 `--assigned-to`，其余字段不是它的参数。两者计划 schema 为 `zentao-cli.task-write/v1`：计划阶段零 POST，apply 前重读快照，回读按补丁值与动作期望校验，目标态已满足时返回 `already_satisfied` 且零 POST，POST 超时先回读不重发；命令不提供 `--status`，状态只能由动作命令改变。旧 `zentao-cli.task-plan/v1` 记录在 `ops verify`/`ops resume` 时返回 `UNSUPPORTED_RECORD`，请重新生成计划。

`finish` 只改任务的 `consumed`/`left`/`status`，不生成工时记录；需要 effort 行时先 `work effort add --hours N --remaining 0`，再 `finish --consumed-hours 0`，避免重复计数（真机观测：任务 `done` 后补 effort 会刷新 `finishedDate`，故 effort 先行、finish 收尾）。写入后回读不符返回 `WRITE_VERIFICATION_FAILED`：此时 POST 已发出但未能证明全部生效，禁止自动重发；先用 `project task show` 或 `ops show` 只读确认，再用独立授权的动作补齐（如 `work effort add`）。HTTP 200 外层 `status=success` 但 `data` 内层 `result=fail` 属厂商明确拒绝（如 12.5.3 拒绝 `"本次消耗"不能为0`）：返回 `API_ERROR`（退出码 4）、journal 记 `rejected`、不调用回读也不重发；之后对同一记录 `ops apply`/`ops verify` 返回 `PRECONDITION_FAILED`，需重新生成计划。

工时写入要求明确填写剩余工时估计，不会把已用工时机械地从旧估计中扣除。`work effort edit EFFORT_ID` 使用与新增相同的任务、日期、工时和工作内容参数，仅允许编辑当前账号自己的记录。日报按工作日期和作者汇总指定项目或任务范围；未指定范围时查询可见项目；多任务工时以 Decimal 累加，不根据记录创建时间推断工作日期。后端不支持的行为显式失败。本地 12.5.3 真写回归覆盖 `task edit`、`work effort add` 与 `task finish`（见 [tests/TEST.md](tests/TEST.md)）；`company` 未执行写。

任务列表默认筛选本人，`--assigned-to all` 查询全部指派人。日报枚举全部状态和指派人的任务，再按工时作者筛选，防止漏掉已转派、已关闭任务。`complete: false` 表示范围内存在失败或截断，`hours` 只是已读取记录的合计。范围仅涵盖账号可见数据。

当前写入适配器基于 Legacy 12.4.2 路由：任务编辑与完成支持未开始、进行中或暂停的单人根任务；工时写入不支持多人、父子任务及已关闭/取消任务。任务状态和指派可能随剩余工时发生服务端联动，计划展示影响，执行后核验。REST 的任务/工时暂未实现。客户端使用 Decimal；禅道数据库使用 FLOAT，任意精度不能保证，回读不符时不标记成功。本地禅道 12.5.3 已完成真写回归（`task edit` / `work effort add` / `task finish` 各一次；`task finish` 默认 0 工时与 `--consumed-hours 1` 均回读 verified）；`company` 未执行写。

## 安全 Raw 读取

```powershell
zentao-cli --profile company --json debug raw get product-all.json
zentao-cli --profile company --json debug raw get product-all.json --select /products/62
zentao-cli --profile company --json debug raw get product-all.json --view full --output .zentao\product-all.json
```

Raw 默认只返回 `type/count/keys` 摘要；字段投影采用标准 JSON Pointer。只有显式 `--view full` 才向 stdout 返回完整安全结果，默认限制 256 KiB；大结果应使用 `--select` 或 `--output`。文件统一按 UTF-8 原子写入。`debug raw get` 只接受相对路径且只提供 GET；不存在通用 POST、批量解决或绕过授权的入口。

## 架构

```text
presentation -> resource modules -> models / ports
                         ^
                    resource adapters
composition -> typed services + operations registry
```

- `presentation/`：Click 入口、response/stream 协议、渲染器注册和显式 REPL。
- `presentation/work_commands.py`：任务、工时与日报命令适配；`bootstrap/work.py`：组装相关服务。跨资源命令和生产组装不放在单个资源模块内。
- `presentation/creation_commands.py`：Bug 创建表单发现与创建命令适配；创建复用备注的编辑器图片上传状态机，不新增第二套上传实现。
- `modules/`：资源服务、模型、ports、Legacy/REST adapter 与专用渲染器；Bug 的创建、解决、备注、视图和证据导出均在 Bug 模块内。
- `application/`：类型化服务容器和 raw 读取投影，不再汇集业务方法。
- `platform/operations/`：显式操作注册和共享执行、核验、恢复入口。
- `domain/`：共享配置、身份、结果、错误和文件传输模型；业务模型归各资源模块。
- `adapters/`：HTTP、认证与 Session、只读 raw/文件传输、配置和探测。连接后端接口不再包含 Bug 或目录业务；本地文件的原子替换与流式 `.part` 提交统一在根级 `files.py`。
- `workflows/daily/`：组合任务、工时公共服务生成日报，业务事实保存在禅道。
- `rendering/`：与资源无关的共享终端渲染原语（`render_table`）；Bug 证据文档归 `modules/bugs/`。
- `composition.py`：唯一生产组装入口。

根包只公开 `CommandResult`、`CommandError` 和版本；内部 adapter 不作为稳定 Python 兼容接口。各架构包的公共面是 `__init__.py` 的 `__all__`，跨包 import 只走门面；规则见 [ZENTAO.md](ZENTAO.md) 的「包公共面（`__init__.py`）」一节。

共享机制暂不并入 `libs/db-cli-kit`：`files.py` 的 `write_json_atomic` 以同目录硬链接实现 no-overwrite，而流式写入按 `.part` 覆盖并在 Windows 占用时短退避重试；kit 的 `AtomicJsonStore` 是加进程锁的 JSON 对象读改写，两者的锁与错误语义不同。profile 是保留未知键的 TOML 文档，凭据键为 `name:account@base_url` 复合键并需要四态来源与 Session 文件缓存降级，也不匹配 `KeyringSecretStore` 的名单值键模型。本轮只统一 `JsonObject` 类型别名（`domain/json.py`）；如后续要求收敛到 kit，需单独立项处理锁、错误码与持久化契约。

业务枚举由所属资源模块管理，执行状态与恢复协议由 `platform/operations/models.py` 统一管理；数值限制使用具名常量。任务和工时的计划、前置条件与预期结果在服务内部保持明确类型，通过共享 `OperationPipeline` 和 `MutationCoordinator` 执行。日报使用独立报告模型和 Decimal 工时；能力目录组合各模块的类型化声明并校验重复操作。Pydantic 负责输入及持久化边界校验，字典序列化集中在协议边界。

目录查询返回资源模型元组；身份、诊断、文件下载和 Raw 查询分别返回明确模型。操作记录使用 `JournalRecord`、`JournalStepRecord` 等结构，恢复文件先经过 Pydantic 校验；动态载荷限定为经过验证的 `JsonValue` / `JsonObject`。CLI 回调使用泛型及 `ParamSpec` 保留签名，响应边界统一序列化业务模型并保留原有可空字段。

类型检查启用官方 `pydantic.mypy` 插件和带类型的模型构造函数。已整理的应用、操作、目录、任务、工时、日报及相关命令模块禁止显式 `Any` 和由缺失导入产生的 `Any`；其他历史模块仍受全局 strict mypy 检查。

## 开发与验证

门禁命令与最近一次实测见 [tests/TEST.md](tests/TEST.md)「当前门禁」：`uv lock --check` → ruff → mypy（包级配置）→ 仓库根 `pytest tests -q` → 包内 `pytest -m "not live"` → 架构测试。`uv sync` 只在仓库根执行；`mypy` 必须带 `--config-file packages/zentao-cli/pyproject.toml`（`python_version=3.11`）。

真实服务测试从 `ZENTAO_E2E_BASE_URL`、`ZENTAO_E2E_ACCOUNT`、`ZENTAO_E2E_PASSWORD` 取得临时凭据。该套件只读，不调用 `ops apply`、`ops resume` 或 `--execute`。强制使用已安装入口时设 `CLI_ANYTHING_FORCE_INSTALLED='1'`。
