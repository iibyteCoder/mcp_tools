---
name: zentao-cli
description: 使用本地 zentao-cli 查询、导出、创建禅道 Bug 与查询任务、工时，生成日报，诊断认证与 Session，并通过冻结计划执行已获授权的 Bug 创建、指派、解决、备注写入与任务编辑/完成（finish）。适用于项目、产品、版本目录、Bug 创建表单与受限 Raw GET。
---

# 禅道 CLI 操作

本地导出、附件、命令输入、日报或清理时读取 [本地产物](references/local-artifacts.md)。CLI 拥有原始文件格式和刷新方法。Bug current-fact/evidence 与批次 manifest 的业务语义优先遵循项目 `.dsh/skills` 中的 `resolve-defect`（缺陷生命周期/处置）与 `coordinate-work`（批次编排）；不加载这两个 kit 技能时，按本 Skill 的内联判据独立执行，行为与结果不变。overwrite 按明确文件归属刷新，保留任意本地资产及历史附件；遇到冲突或中断恢复歧义时停止，不先删目录或备份。

v3 命令按“领域、单数资源、动作”组织，不保留旧版根命令别名；全局参数放在领域前。`--help` 离线可用，不读取配置或凭据。智能体只使用一次性命令。无参数只显示帮助；`debug repl` 仅供人工探索。

## 配置、身份与能力

```powershell
zentao-cli --profile company --json system profile show
zentao-cli --profile company --json system server probe
zentao-cli --profile company --json system auth check
zentao-cli --profile company --json system doctor
```

没有配置档时：

```powershell
zentao-cli system profile set --name company --base-url http://host/zentao/user-login.html --account user --backend auto --default
zentao-cli --profile company system auth store
```

密码只能进入 Keyring 或临时 `ZENTAO_PASSWORD`，不得写入参数、仓库、输出或提示词。`system auth store` 是替换凭据，不是刷新命令；只有 `credential_source` 为 `missing|unavailable` 或用户确认密码已变更时，才请用户在本机终端执行。`--password-stdin` 支持管道和 PTY，PTY 会关闭输入回显；仍不得把真实密码放进智能体命令或对话。

优先用 `system doctor` 一次检查配置、凭据来源、服务器、认证、身份和 backend capabilities。凭据来源精确为 `environment|keyring|missing|unavailable`。密码只进系统凭据库；Legacy 首次登录后把 Session 缓存在 `system profile path` 的 `config.toml` 同目录 `sessions/<指纹>.json`（POSIX 0600，Windows 依赖用户目录 ACL，写入前清理过期项，删掉该目录即强制重登；缓存故障只降级不报错）。后续一次性命令通过只读身份请求验证；只有响应含明确且匹配的账号才算有效，登录跳转或缺失身份字段都使缓存失效。缓存最长 8 小时且有跨进程冷登录锁；REST v1 不复用。`authentication.method` 为 `password-login|cached-session`，只附带复用布尔值和安全 age。doctor 复用一次认证连接并返回 `timings_ms`；identity 严格只有 `id/account/display_name`。

缓存失效且凭据可用时，CLI 在认证锁内重新登录。Legacy 只读业务请求若识别到 Session 过期，会强制丢弃旧 Session、刷新并重放一次；第二次仍过期则返回 `SESSION_EXPIRED`。写请求不自动重放。`system auth clear` 同时删除本地密码和 Session，且不向服务端 logout。不得自行导出浏览器 Cookie、手写 Session 文件，或绕过 CLI 重放请求（CLI 自己的 `sessions/*.json` 缓存除外）。若任何输出出现密码 Hash、用户登录 IP 等私密身份字段、Session、Cookie 或完整厂商用户对象，应立即停止使用并视为安全缺陷。`system profile show` 和 `system doctor` 中用于诊断的已配置服务器 `base_url`（可能包含服务器 IP）允许展示。

## 统一机器协议

`--json` 以 UTF-8 返回 `zentao-cli.response/v2`，成功包含 `schema/ok/command/data/meta`；错误包含稳定 `code/message/retryable/details`，且 `ok:false` 必然对应非零退出码。调用方捕获字节流时必须显式按 UTF-8 解码，不得依赖 Windows 本地代码页。厂商响应只会位于 `data.vendor`，含义是“未领域建模但已递归净化敏感字段”。Legacy 响应会优先按 JSON 自带的 UTF-8/BOM 解码，失败后再使用声明 charset 和 GB18030；登录与解决表单固定使用 UTF-8。

JSONL 使用 `zentao-cli.stream/v2`，逐行区分 `item`、`summary`、`error`。写入文件时，文件末尾含 summary，stdout 另返回普通稳定摘要。

## 定位项目和产品

```powershell
zentao-cli --profile company --json project project list --search 课堂
zentao-cli --profile company --json product product list --search 教学
```

先取得稳定 ID，不要根据名称猜 ID。

正式查询版本目录，不要为寻找 Build ID 使用 Raw：

```powershell
zentao-cli --profile company --json project build list --project-id 494 --search 1.1
zentao-cli --profile company --json project build list --product-id 62 --search v1.1.1
```

项目与产品必须二选一。结果提供 `id/name/project_id/product_id`。

## 获取 Bug

```powershell
# 指派范围
zentao-cli --profile company --json qa bug list --scope assigned --status active --limit 500 --format json

# 多项目 JSONL
zentao-cli --profile company qa bug list --scope project `
  --project-id 494 --project-id 518 --limit 1000 `
  --format jsonl --output .zentao/tasks/<task-id>/runs/<run-id>/bugs.jsonl

# 产品范围
zentao-cli --profile company --json qa bug list --scope product --product-id 62 --limit 100
```

`qa bug list` 默认是紧凑摘要，永不包含 raw。

按任务选择最小详情视图：

```powershell
zentao-cli --profile company --json qa bug show 71482 --view overview
zentao-cli --profile company --json qa bug show 71482 --view description
zentao-cli --profile company --json qa bug show 71482 --view timeline
zentao-cli --profile company --json qa bug show 71482 --view metadata
zentao-cli --profile company --json qa bug show 71482 --view full
zentao-cli --profile company --json qa bug show 71482 --view raw
```

- `overview`：分诊核心字段、上下文、生命周期和计数。
- `description`：复现正文及相关附件索引。
- `timeline`：评论、操作和字段变更。
- `metadata`：结构化索引，不含正文和时间线。
- `full`：完整稳定结构化详情，不含厂商 raw。
- `raw`：仅用于解析审计或寻找未结构化字段；源事实位于 `data.vendor`。

每次新接手、返工或跨批次重新激活都先读当前 `overview`、`description` 和 `timeline`；最新测试评论或激活动作指向附件时再取附件。旧导出和原始标题不能代替当前主张。刷新判据、附件条件与对照前次解决主题的方法见[当前问题刷新门](references/claim-and-build-facts.md#当前问题刷新门)。

统计“被测试同事重新激活”时必须读取 `timeline`，按动作链而不是当前状态或处理次数判断：先找到此前的开发提交/解决动作，再找到后续激活迁移，并核对操作者属于测试责任方。用户要求返工、重复评论、重新分配、任务 Attempt 增加或当前再次为 active 都不能单独证明测试重新激活。输出保留相关 action id、操作者和迁移时间，避免把业务返工误报为测试回归。

## 安全指派单个 Bug

指派只接受禅道稳定账号，不按显示名称猜测负责人。默认生成冻结计划；只有用户授权覆盖具体 Bug ID 和目标账号后，才执行同一计划：

```powershell
zentao-cli --profile company --json qa bug assign 73882 --assignee songmd --plan-out assign-plan.json
zentao-cli --profile company --json ops apply --plan-file assign-plan.json
```

计划固定服务器范围、当前操作账号、目标 Bug 的业务前置字段和目标账号；POST 只提交 `assignedTo`，写后回读确认负责人账号和非目标业务字段均未改变。`--execute` 只是生成同一计划并立即执行的便捷入口。Legacy 支持 `bug-assignTo-{id}.json`；REST v1 明确返回 `CAPABILITY_UNAVAILABLE`。POST 超时或回读失败时先 `ops verify`，禁止盲目重发；未提交的操作才允许按操作记录恢复。

## 导出修复证据

普通查询和核查使用 show 的所需视图及相关附件即可，不默认执行 export 或下载所有附件。只有离线恢复、跨工作区交接或明确需要资料包时才导出；下面的导出命令不是每个 Bug 的前置步骤。

先从当前业务工作区解析证据根目录；不因历史任务曾在 slot 执行而迁移或搜索其他 run 目录：

```powershell
$worktreeRoot = (git rev-parse --show-toplevel).Trim()
if ($LASTEXITCODE -ne 0 -or -not $worktreeRoot) { throw '无法解析当前 Git worktree 根目录' }
$zentaoEvidenceRoot = Join-Path $worktreeRoot '.zentao'
```

当前 Bug 的导出、读取和恢复默认只使用 `$zentaoEvidenceRoot`。Bug 目录可同时包含 CLI 原始导出和 Harness 持续更新的 `current-fact.md`、`evidence/`、任意命名的冻结计划及其他本地资产；`--overwrite` 的文件归属、附件保留与中断恢复遵循[本地产物](references/local-artifacts.md)。切换工作区且交接明确引用旧 `runs/ZENTAO-*/reports` 时，允许一次性按 Bug ID 把报告复制进对应资料包；迁移必须验证 ID 集合、拒绝覆盖、校验内容并保留源文件。之后不再把新报告写回旧 runs。

```powershell
zentao-cli --profile company --concurrency 8 --json qa bug export 71482 71522 `
  --output "$zentaoEvidenceRoot\bugs" --attachments all
```

默认只返回 root、数量和失败；只有确实需要逐文件结果才传 `--details`。每个目录使用 `zentao-bug-export/v7`，严格按最小读取集展开：

- `README.md`：始终先读且通常只读它。
- `description.md`：实现或复现时读取。
- `timeline.md`：需要业务结论、评论或状态变化时读取。
- `metadata.json`：需要结构化项目、产品、版本、人员、状态或附件 ID 时读取。
- `attachments/`：只有 Markdown 引用相关截图或任务确实需要视觉证据时打开对应文件。
- `raw.json`：仅在怀疑结构化遗漏或解析错误时读取；它已经递归清理密码/Hash、Session、Token、Cookie、Authorization 和 Secret。
- `manifest.json`：仅核验文件、字节数或附件失败时读取。

不要在开始分析时加载 `raw.json` 或遍历整个附件目录。历史阅读顺序为“事件主线 → 评论 → 按需字段变化”。

资料包先在暂存目录完整构建并合并本地资产，再通过可恢复的目录事务提交；目录交换存在短暂不可见间隙。附件会自动重试一次；空文件或 HTTP 失败时保留其他证据，并在 `failed_attachments` 与 `attachment_failures` 中记录。失败、强制中断和恢复歧义按[本地产物](references/local-artifacts.md)处理，不删除恢复资产。

Windows 短暂占用会短退避重试；持续失败保持原资料包，不留下半成品。

只下载已知文件：

```powershell
zentao-cli --profile company --json system file download 299343 png --output .zentao/tasks/<task-id>/runs/<run-id>/attachment-299343.png
```

## 安全解决单个 Bug

默认生成冻结计划；先 inspect 按需取得事实，再用 `--plan-out` 保存计划。已有授权覆盖目标与具体写入内容时，可执行同一计划，无须再次询问：

```powershell
zentao-cli --profile company --json qa bug resolve 70455 --inspect

zentao-cli --profile company --json qa bug resolve 70455 --plan-out .zentao/resolve-plan.json `
  --resolution fixed --build trunk --comment "修复完成"

zentao-cli --profile company --json ops apply --plan-file .zentao/resolve-plan.json
```

规则：

- resolution 只允许 `fixed|bydesign|duplicate|external|notrepro|postponed|willnotfix`。
- `fixed` 必须指定字符串 `--build`；接受 Build ID、`trunk` 或唯一完整显示名。歧义时必须改用 ID，禁止模糊猜测。
- 产品 Build 的候选与交付事实只来自版本目录或 inspect 的 `allowed_builds`，不用 Raw 或显示名猜测；判据与失败处理见 [Build 选择](references/claim-and-build-facts.md#build-选择)。
- `duplicate` 必须指定 `--duplicate-bug`。
- `inspect` 和 `plan` 绝不发送 POST。
- 写入必须有覆盖当前业务动作、具体 Bug ID 和内容的用户授权；本会话已有明确授权继续有效，不重复确认。`ops apply --plan-file` 校验服务器、账号、目标和前置条件。`--execute` 是生成同一计划并执行的便捷入口，授权边界相同。
- 多 Bug 写入必须按准确 ID 集合逐项授权并给出 closure；CLI 逐字段检查本次 payload 在现有授权内，变化超出授权时返回所有者重新审查。判据见 [多 Bug 写入集合与审查](references/batch-scope-and-note-contract.md#多-bug-写入集合与审查)。
- apply 前逐字核对冻结的 `plan.payload`，中文 `comment` 必须与获批文本完全一致；出现替换字符或乱码时停止，不发送 POST。
- apply 仅向 `bug-resolve-{id}.json` 提交 UTF-8 白名单字段，随后回读验证状态、解决方案、版本、人员、Resolved 历史和备注原文；同时比较写前写后的其他业务字段与 action history，记录服务器自动产生的伴随变化（如测试任务关联字段）。备注不一致返回 `WRITE_VERIFICATION_FAILED`。出现未预期的伴随变化时先核实其来源与影响，再继续后续 Bug；不能把白名单请求字段误当作服务端全部副作用。
- POST 超时后先回读，绝不盲目重试；相同目标已解决返回幂等成功，状态或目标冲突则拒绝。
- 不支持批量解决、通用 POST、Raw 写入或顺带创建版本。独立备注及 PNG 证据使用下节的专用命令。

未经用户明确批准具体 Bug ID，禁止在真实禅道执行 `ops apply`、可能继续写入的 `ops resume` 或 `--execute`。真实验证只允许 inspect、plan 和只读命令。

## 安全创建单个 Bug

用户要求“提 Bug”“报 Bug”“记录一个缺陷”只授权对明确产品创建一条 Bug；目标产品、标题、步骤和影响范围仍要有依据，不得凭空捏造复现内容。默认只生成冻结计划，核对后再执行。

```powershell
zentao-cli --profile company --json qa bug options --product-id 62 --project-id 369
zentao-cli --profile company --json qa bug create --product-id 62 --project-id 369 `
  --title "课堂报告页面加载失败" --steps-file .zentao/steps.txt `
  --module-id 3874 --type codeerror --severity 3 --priority 3 `
  --assigned-to your-account --opened-build trunk `
  --plan-out .zentao/bug-create-plan.json
zentao-cli --profile company --json ops apply --plan-file .zentao/bug-create-plan.json
```

规则：

- 表单是唯一权威：类型、模块、严重度、优先级、影响版本和可指派账号以 `qa bug options` 与创建页为准，不用本地枚举拒绝服务端合法值（如 `suggest`）。人员端点不可用时 `assignee_evidence=unavailable`，不据此拦 `--assigned-to`。
- 默认零 POST；`--execute` 或 `ops apply` 按同一计划只提交一次。`--steps` 与 `--steps-file` 必须二选一，`--plan-out` 不覆盖已有文件。
- 回读三态：`created`（含超时后按“标题相同 + 当前账号 + ID 大于冻结边界”恰 1 条认领）、`duplicate_existing`（返回既有同名 Bug）、无法证明时稳定错误。不得重发；先 `ops verify` 只读核验。
- 执行前是客户端前置幂等闸门：计划的前置状态含 `existing_bugs`（同标题候选 ID 列表）；执行时按产品最近 Bug 列表（有界扫描最近 50 条）做标题归一化精确匹配（含已关闭/已解决），已有同名时**不上传附件、不发 POST**，返回 `outcome=duplicate_existing`、既有 `bug_id`、`matched=["title"]`、`existing=true`；计划后才出现的同标题 Bug 同样被拦。无法读取列表（重试一次仍失败）返回 `PRECONDITION_FAILED` 且不创建；认证失败按认证错误上报。
- 每次新计划都是新的业务意图，不能拿它掩盖尚未查清的结果。
- 影响版本只以创建页表单为准；创建页不可读时降级为 `field-options` 或 `unvalidated`，不因上游字段端点的少量选项误拒。
- 图片仅 PNG、单张 ≤ 10 MiB、最多 10 张；计划冻结 SHA-256，上传未成功则不创建。
- 仅 Legacy 后端。不支持批量创建、`edit/close/activate` 等生命周期写入、REST 写和非 PNG 附件；旧版操作记录不再核验（`UNSUPPORTED_RECORD`），需重新生成计划。

## 独立备注、PNG 证据与本人备注编辑

用户要求“备注到这个 Bug”即授权对明确目标追加该次工作结论和相关证据，不需要再次询问。只备注时不能用 resolve 代替。

备注面向测试人员，须写清结论、证据、影响面和下一步；合同见 [面向测试人员的备注合同](references/batch-scope-and-note-contract.md#面向测试人员的备注合同)。本工具维护 UTF-8 正文、字段与图片格式。

```powershell
zentao-cli --profile company --json system capability list
zentao-cli --profile company --json qa bug comment 63409 --inspect
zentao-cli --profile company --json qa bug comment 63409 --plan `
  --body-file .zentao/bugs/63409/note.txt `
  --attachment .zentao/bugs/63409/evidence/screen.png `
  --plan-out .zentao/bugs/63409/comment-plan.json
zentao-cli --profile company --json ops apply --plan-file .zentao/bugs/63409/comment-plan.json
zentao-cli --profile company --json ops verify OPERATION_UUID
```

先核对计划里的目标、正文、图片顺序和摘要，再使用同一计划 apply。正文 UTF-8，图片目前仅 PNG，最多 10 张、每张 10 MiB；可重复传 attachment。计划和操作记录存在用户数据目录 `zentao-cli/operations`，不保存 Session/Cookie/album。未知对象权限不能当作已获服务器授权；后端拒绝时正常停止该写入。

写后验证 Commented action、作者、原文、真实图片 src 与下载 SHA-256，并检查 Bug 业务字段未改变。编辑器内嵌图不在普通附件列表中；不要因此误判失败，也不能用图片 alt 里的文件名证明图片可显示。

`--edit-action ACTION_ID` 用于生成编辑本人独立备注的计划：目标必须是当前账号在该 Bug 下创建的 `commented` action；`resolved` 等生命周期动作不支持编辑。编辑会替换完整正文和图片引用，未列入新计划的旧图片引用不会保留。先前独立备注写入有误时优先修复本人刚写的记录，避免重复追加正文。

超时、部分上传、进程中断后先 `ops show/verify`，禁止盲目重发。`ops resume UUID` 只继续尚未写入的备注计划，或核验已发送的步骤；不自动重传未知图片，不跨进程恢复 album，不自动删除孤立图片。每次新 plan 是新的业务意图，不能用它掩盖不确定的旧请求。确需在已查明失败原因后重新提交时，保留旧操作记录并说明已发生及未确定的副作用。

## 任务写操作

`project task edit <id>` 用字段补丁改任务，也可只写一条独立备注；`project task finish <id>` 是终态动作：任务变 `done`、完成备注必填，之后只能在禅道侧重新激活。两者默认只冻结计划，`ops apply --plan-file` 或 `--execute` 才发送一次 POST；执行前确认用户授权覆盖具体任务 ID 与内容，本会话已有明确授权继续有效。字段表、动作表、载荷与错误码见[任务写入](references/task-write.md)。

```powershell
zentao-cli --profile company --json project task finish 54084 `
  --comment-file done.md --finished-date 2026-12-16 --consumed-hours 0 --plan-out finish-plan.json
zentao-cli --profile company --json ops apply --plan-file finish-plan.json
zentao-cli --profile company --json project task edit 54084 --comment "已核对任务范围" --plan-out edit-plan.json
```

- `edit` 接受 `--name`、`--description-file`、`--assigned-to`、`--pri`、`--estimate`、`--remaining`、`--real-started`、`--deadline` 八个字段；`finish` 只接受 `--assigned-to`，完成日期与新增消耗走 `--finished-date`（默认当天）和 `--consumed-hours N`（本次新增消耗，默认 0）。`consumed` 是求和后的总值：CLI 提交 `consumed=base+N`；`currentConsumed` 在 N>0 时为 `N`，N=0 时为 `"0.0"`（12.5.3 拒绝 `"0"` 与省略）；服务端只认 `consumed`，完成页的 `currentConsumed` 只是 UI 输入。完成后 `left=0`。其余字段不是它的参数（传入即用法错误），计划阶段失败一律零 POST。
- 状态不能当字段改：命令不提供 `--status`，状态只能由动作命令改变。
- apply 前重读同一份快照，漂移返回 `PRECONDITION_FAILED`；回读按补丁值与动作期望（`finish` 校验 `status/finishedDate/consumed/left` 和新 `finished` 历史备注）判定，不符返回 `WRITE_VERIFICATION_FAILED`（POST 已发出、回读未证明全部生效；禁止自动重发，先用 `project task show`/`ops show` 只读确认，再用独立授权动作补齐）。
- 幂等：目标态已满足（已 `done`，或字段已等于目标且无新备注）在计划阶段判 `already_satisfied` 且零 POST；同一计划重复 apply 只回读核验。POST 超时先回读，达成目标态才算成功，否则 `WRITE_OUTCOME_UNKNOWN`，均不重发。
- 厂商在 HTTP 200 内层返回 `result=fail` 属明确拒绝（例如 12.5.3 的 `"本次消耗"不能为0`）：CLI 返回 `API_ERROR`（退出码 4），journal 记 `rejected`，不重发；之后对同一记录 `ops apply`/`ops verify` 返回 `PRECONDITION_FAILED`，需重新生成计划。
- `finish` 不生成工时记录，只改任务 `consumed`/`left`/`status`；需要 effort 行时先 `work effort add --hours N --remaining 0`，再 `finish --consumed-hours 0`，避免重复计数。真机观测：任务 `done` 后补 effort 会刷新 `finishedDate`，所以 effort 先行、finish 收尾。
- 只有单人根任务且状态为 `wait/doing/pause` 可写；多人、子任务、`closed/cancel` 返回 `TASK_WRITE_UNSUPPORTED`。finish 是终态写入，不可自动回滚。

## 任务、工时与日报

```powershell
# 默认查询指派给当前账号的可见任务；也可指定项目和指派账号
zentao-cli --profile company --json project task list --project-id 494 --assigned-to me --limit 100
zentao-cli --profile company --json project task inspect 123
zentao-cli --profile company --json work effort list --task-id 123 --account your-account --date 2026-09-04
zentao-cli --profile company --json work effort add --task-id 123 --date 2026-09-04 `
  --hours 2.5 --remaining 4 --content "完成接口排查" --plan-out effort-plan.json
zentao-cli --profile company --json work effort edit 789 --task-id 123 --date 2026-09-04 `
  --hours 2 --remaining 4 --content "修正本人当日记录" --plan-out effort-edit-plan.json
zentao-cli --profile company --json work daily show --project-id 494 --date 2026-09-04 --account your-account
zentao-cli --profile company --json work daily export --task-id 123 --task-id 456 `
  --date 2026-09-04 --format markdown --output .zentao/tasks/<task-id>/runs/<run-id>/daily.md
```

工时新增和工时编辑默认只生成计划；使用 `ops apply --plan-file` 或显式 `--execute` 执行前，核对当前用户授权覆盖具体任务、记录、日期和内容。缺少这些信息时先完成只读查询和可审阅计划，再问缺失的业务信息，不把 CLI 能执行当作用户授权。已有明确授权继续有效。

任务与工时写入都支持 Legacy 12.4.2 的单人根任务；工时写入拒绝 closed/cancel。多人及父子任务写入、REST 任务/工时未支持。`remaining` 是重新估计；服务端可能联动状态和指派，核对计划 effects。日报支持 `--project-id`、`--task-id`；不指定范围则枚举可见项目。`complete: false` 时 `hours` 只是部分读取记录之和，不能当作全日总工时；读取范围不涵盖不可见项目。

`work effort edit` 仅允许修改本人记录。剩余工时是显式估计，不从原估计机械扣减已用工时。工时使用 Decimal，日报按工作日期和作者汇总，不能用记录创建时间代替工作日期。日报可重复指定 `--project-id` 或 `--task-id`；未指定时覆盖可见项目，需在报告中如实说明查询范围。后端不支持的写入显式失败，不能用 Raw 路由规避。未知写入结果先 `ops show` 和 `ops verify`，不生成新计划掩盖旧请求。

## 安全 Raw GET

```powershell
zentao-cli --profile company --json debug raw get product-all.json
zentao-cli --profile company --json debug raw get product-all.json --select /products/62
zentao-cli --profile company --json debug raw get product-all.json --view full --output .zentao/tasks/<task-id>/runs/<run-id>/product-all.json
```

Raw 默认返回结构摘要；`--select` 使用标准 JSON Pointer；只有显式 `--view full` 才向 stdout 返回完整结果，默认上限 256 KiB，大结果使用投影或 UTF-8 原子文件输出。`debug raw get` 拒绝绝对 URL 且只提供 GET。不得利用未记录的 GET 路由产生服务端修改。旧版禅道查看详情可能把通知标记为已读，这是服务端既有行为。

## 失败处理

优先根据 `error.code`、`retryable` 和进程退出码自纠，不要解析 message 文本。常见退出码仍为：2 配置、3 认证、4 API/网络、5 导出。CLI 已自动恢复一次 Legacy 只读请求；若仍返回 `SESSION_EXPIRED`，立即停止排查业务数据或接口解析，并执行一次 `system auth check`。若 `system profile show` 仍显示 Keyring 凭据可用，只报告实际认证失败，不得宣称 Keyring 无法复用；只有凭据 `missing|unavailable` 或用户确认密码变化时才转向 `system auth store`。批量导出只重试 `failed` 项；`WRITE_OUTCOME_UNKNOWN` 和认证过期的写请求禁止盲目重发。

网络分页、批量详情和附件流使用原生 asyncio；普通磁盘文件保持同步流式和原子落盘。并发通常从 4 或 8 开始，受服务端 Session 锁限制，不要盲目调大。

内网禅道在浏览器可访问、CLI 却返回代理网关错误或 502 时，先检查当前进程继承的 `HTTP_PROXY / HTTPS_PROXY / NO_PROXY`，再把已核对的禅道主机仅追加到本次进程的 `NO_PROXY` 后重跑 `system doctor`。不要持久修改系统代理，不要把浏览器成功当作 CLI 已恢复，也不要在 doctor 仍失败时继续业务写入；写入结果不确定时仍按 `ops show/verify` 或独立回读处理。

<!-- zentao-tester-note-policy:start -->

包含 SQL 正文、富文本或格式不确定时读取 [格式与回读](references/comment-format-and-readback.md)。
