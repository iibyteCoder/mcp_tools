# 测试计划

## 当前门禁（2026-12-17，3.3.1）

现行契约以代码与 [README.md](../README.md) 为准。本文其余章节按发布时间倒序记录，标题中的版本号/日期表示该次验收的时点；其中的命令、参数、类名、数字都是当时的记录，**不是现行门禁口径**。

```powershell
# 包内非 live 测试（CWD=packages/zentao-cli）
uv run python -m pytest -q -m "not live"
# 仓库根：静态检查（mypy 必须带包级配置，python_version=3.11）
uv run ruff check packages/zentao-cli/src packages/zentao-cli/tests
uv run python -m mypy --config-file packages/zentao-cli/pyproject.toml packages/zentao-cli/src
```

最近一次实测（2026-12-17，W6 工作树）：包内 `481 passed, 7 deselected`（exit 0）；ruff 通过（exit 0）；mypy 通过 137 个源文件（exit 0）。`uv sync` 只在仓库根执行：dev 依赖组定义在根 `pyproject.toml`，在包目录内同步会卸载检查工具。

## 3.2 Bug 创建能力验收（2026-12-15，3.2.0 版本记录）

- 新增覆盖（60 项，`pytest --collect-only` 实测 18 + 15 + 9 + 9 + 9）：`test_bug_options.py` 的表单选项解析与默认值、双信封响应、人员降级、GET-only 与 CLI 契约；`test_bug_creation_plan.py` 的零写计划、服务端权威校验、`openedBuild` 创建页来源与降级、标题/日期归一、`existing_bugs` 边界；`test_bug_creation_apply.py` 的单次写入、三态回读、超时认领恰 1 条、重复 apply 不重写；`test_bug_creation_idempotency.py` 的客户端前置幂等闸门（同名含已关闭与空白归一 → `duplicate_existing` 零上传零 POST、计划后新增同名仍被拦、产品列表读取失败 → `PRECONDITION_FAILED` 不创建、瞬时失败重试一次、唯一标题正常创建）；`test_bug_creation_images.py` 的 PNG 上限与 SHA-256 冻结、上传失败不创建、提交载荷 `uid/files[]`、回读附件与步骤内嵌双条件。
- 自动化只在 MockTransport 上运行，测试目录不向真实禅道发送 POST；真实创建验收见下方结论，不以测试通过代替。

本批实测（源码态运行 `python -m zentao_cli`）：

```text
cwd=packages/zentao-cli: uv run python -m pytest -q -m "not live"
    337 passed, 7 deselected in 60.58s
仓库根:                  uv run python -m pytest tests -q
    6 passed in 0.03s
uv run ruff check packages/zentao-cli/src
    All checks passed
uv run python -m mypy --python-version 3.11 packages/zentao-cli/src
    Success: no issues found in 129 source files
zentao-cli --version
    zentao-cli, version 3.2.0
```

- 真实只读验证（2026-12-15，`company` 配置）：`qa bug options --product-id 62 --project-id 369` 退出码 0，返回 modules=33、types=10（含 `suggest`）、versions=2、severities=4、priorities=4、assignees=9、`assignee_evidence=form-select`、`truncated=[]`，服务器默认 `codeerror/trunk/3/3`；`qa bug create` 计划模式退出码 0，生成 `zentao-cli.bug-create-plan/v1`，`payload.status=active`、`opened_build_source=form-options`、`assignee_evidence=form-select`，`precondition.before_max_bug_id` 记录计划时点产品最大 Bug ID（随产品新增变化，验收后为 74502），全程只读（表单选项、人员、创建页表单与产品 Bug 列表），未提交写请求。
- 真实验收（2026-12-15，产品 62 / 项目 369）：`qa bug create --execute` 创建 Bug 74501，回读 `created` 且 title/product/project/module/type/severity/pri/assignedTo/openedBuild 逐项匹配，状态 active；当时的重复提交又创建了 74502，即服务端去重不可依赖的缺陷现场。客户端前置幂等闸门上线后，同标题再次提交返回 `duplicate_existing`、`bug_id=74502`、`existing=true`、`matched=["title"]`，未产生新 Bug（产品内无 74503）；零上传/零 POST 由 `test_bug_creation_idempotency.py`（`writes=0`、`uploads=0`）与只读 plan 探针（GET 4 / POST 0）共同佐证。两条 Bug 均已 `bydesign` resolve 清理，回读列表仅这两条且状态均为 resolved。
- 版本一致性：`pyproject.toml` 与 `src/zentao_cli/version.py` 均为 3.2.0，`--version` 输出 3.2.0。
- 观察项（不计入门禁结论）：当前环境 ruff 0.15.2 下 `ruff format --check src tests` 仍报 26 个既有文件待格式化（src 19、tests 7）；3.2 门禁不包含格式检查。
- 已知限制：REST v1 无 `bug.options`/`bug.create`；批量创建、生命周期写入（edit/close/activate）、通用 POST、非 PNG 附件未实现。

## 3.1 模块化 CLI 验收（2026-09-22）

- 全局安装为 3.1.0；在仓库外验证版本、根帮助及离线 `system capability show effort.add`。
- 严格模型整理后强制已安装入口的非 live 回归：**228 passed, 7 deselected**；最终日报显式字段映射另通过5项聚焦测试。
- Ruff 检查通过；138 个 Python 文件格式检查通过；119 个源文件在 strict mypy、官方 Pydantic 插件及已整理模块的禁止显式 Any 规则下通过。
- 模型新增验证：运行时 journal 枚举、非法恢复字段拒绝、目录返回模型、未认证诊断的空字段及响应边界可空字段兼容；终端日报测试使用完整合法模型。
- 二次复查覆盖：任务全部状态及多人/父子任务的 inspect/plan 准入一致性、跨项目响应拒绝、显式日报任务数量限制、并发 JSON 导出拒绝覆盖；命令注册与组装迁移后重新验证安装入口。
- 质量重构新增验证：枚举和能力声明输入校验、日报 Decimal 序列化、非法 journal 状态拒绝、旧恢复字段保留、计划类型与原文一致性；原始计划及摘要不变，不确定写入不重发。旧 task-plan/v1 的 planned/sending/unknown 恢复属历史能力，已在 3.3 随兼容管线移除：旧 task-plan/v1 记录在 verify/resume 时返回 `UNSUPPORTED_RECORD`，需用当前版本重新生成计划。
- 新覆盖：三层命令错误路径、离线帮助、服务模块边界迁移、注册式操作分派、冻结解决计划、过期/错账号/旧记录核验、未知写入不重放、可审阅终端计划、完整时间线、任务描述修改、工时本人编辑、小数及服务端联动核验、分页、日报转派任务与部分失败范围。
- 真实只读验证：system doctor 的缓存 Session 复用、project build list、qa bug show 63409、project task list（项目 494）、project task show 51435、work effort list（51435）、work daily show（指定日期和任务）。没有执行真实任务或工时写入。
- 写入端点依据官方 Legacy 12.4.2 源码 commit `93581b34b4edd3d42ab509cb401b946e562afcac`，通过 HTTP fixtures 验证 UTF-8 和具体表单字段；测试没有修改真实禅道记录。
- 范围限制：任务/工时写入针对单人根任务，任务编辑要求 wait/doing/pause，工时拒绝 closed/cancel；REST 任务/工时、多人/父子任务写入和批量日报提交尚未开放。日报 complete 仅表示所声明可见范围内读取完整。

以下为历史版本测试记录。

> 历史章节的命令、参数、类名、版本号均属当时口径，不得作为现行契约引用。已知被现行实现取代的旧口径：旧 `Mutation` 工作流类（现为 `OperationPipeline` + `MutationCoordinator`）；独立确认闸门（原计划要求 apply 带 `confirm`，现由 `--execute` 或 `--plan-out` + `ops apply` 授权）；会话存操作系统凭据库（现为 `system profile path` 同目录 `sessions/*.json` 文件缓存）；包目录内 `uv sync --all-groups` 安装（现只在仓库根执行）。

本文档在测试实现前创建。

## 2.1 安全 Session 复用测试计划（实现前）

本轮继续采用破坏性演进，不增加浏览器 Cookie、明文 Session 文件、常驻进程或旧认证流程兼容层。认证能力作为 `ZentaoGateway.connect()` 内部的深模块实现，presentation、application 和各业务命令不感知缓存细节。

### 公共测试 seam

1. **已安装 CLI 子进程**：连续命令、并发命令、doctor 与 `auth clear` 的登录 POST 数量和结构化结果。
2. **认证运行时**：冷登录、缓存恢复、只读身份验证、过期/错账号回退和认证状态；不测试私有辅助函数。
3. **凭据适配器**：Keyring 中密码与 Session 的隔离、TTL、删除和不可输出性；测试使用隔离 Keyring adapter，不接触真实凭据。
4. **Legacy HTTP seam**：恢复 Session 只允许 GET `my-profile.json`；登录仍严格为 getsession + login；任何业务 POST 都不因 Session 失效自动重放。

### 纵向 tracer bullets

| 顺序 | 首个失败测试 | 完成条件 |
|---|---|---|
| 1 | 两个独立 `auth check` 产生两个 login POST | 冷启动首次登录并保存 Session，第二进程只读验证后复用，总 login POST 为 1 |
| 2 | 缓存过期、损坏或账号不匹配时行为不稳定 | 无效记录原子清除，仅回退一次密码登录；成功后覆盖为新 Session |
| 3 | 多进程冷启动形成登录风暴 | profile 指纹级跨进程锁内二次读取缓存，并发命令总计只登录一次；锁文件不含秘密 |
| 4 | doctor 无法解释认证方式或重复读取身份 | 返回 `password-login|cached-session`、`session_reused` 和安全 age；连接验证得到的身份供 doctor 复用 |
| 5 | 清凭据后旧 Session 仍可用 | `auth store` 使旧 Session 失效；`auth clear` 同时清密码和 Session；输出只包含布尔结果 |

### 不可回退的安全验收

- Session ID、Session 名、Cookie 和 Keyring 键不得进入配置、stdout/stderr、证据包或异常详情；递归外送策略继续兜底。
- 缓存严格按规范化服务器、账号和 backend 隔离，使用不可逆指纹命名；本地最大 TTL 为 8 小时，每次进程复用前仍执行只读身份验证。
- 缓存验证失败只能触发一次认证刷新；禁止在任意业务请求失败后透明重放，尤其禁止重新提交 resolve POST。
- `server probe`、配置命令和其他无需认证的命令不得读取或创建 Session。
- 真实环境验收只允许 doctor、auth check 和读取命令；不得执行真实 Bug apply。

## 2.0 安全性与目录能力优化测试计划（实现前）

本轮仍采用破坏性替换，不保留 v1 输出或旧字段兼容层。功能按四个内聚模块组织，并只通过公共 seam 测试：

1. **安全外送模块**：统一处理身份白名单、递归敏感字段过滤、错误文本过滤、JSON/JSONL、人类输出和 v7 证据包；任何外部 sink 不得自行实现脱敏。
2. **连接诊断模块**：统一解析 `environment|keyring|missing|unavailable` 凭据来源，并由单一运行时生成 doctor 报告与阶段耗时，不重复读取凭据或预先重复探测。
3. **Build 目录与解决模块**：`BuildReference`、目录读取、唯一名称解析、inspect 候选和 resolve 规范化计划是一项能力；presentation 不接触厂商 build 结构。
4. **安全 Raw 读取模块**：统一可靠 JSON 解码、递归脱敏、摘要、JSON Pointer 投影、大小限制与原子文件输出；Raw 表示“未领域建模”，不表示“未经安全处理”。

### 纵向 tracer bullets

| 顺序 | 首个失败测试 | 完成条件 |
|---|---|---|
| 1 | doctor/user/raw/错误/证据包中的嵌套秘密全部被替换 | `zentao-cli.response/v2`、`stream/v2` 与 `zentao-bug-export/v7` 共用一个安全外送策略；doctor 身份严格只有白名单字段 |
| 2 | `BUILD_NOT_ALLOWED` JSON 为 `ok:false` 时子进程返回非零 | 任一结构化失败均非零，任一成功均为零，无 traceback 或重复信封 |
| 3 | doctor 凭据来源准确且报告各阶段耗时 | 凭据只解析一次；有凭据时复用一个认证运行时，不先执行重复 probe；无凭据时保持只读 probe |
| 4 | inspect 返回带 ID/名称/项目的 builds，显示名可生成规范化计划 | `builds list` 支持项目或产品二选一及 search；ID/唯一完整名称可解析，歧义和未知值稳定失败，POST 仍只接收规范 ID |
| 5 | Raw 中文字节、摘要、投影、超限和文件输出均有字面值测试 | 默认摘要不灌入大对象；full 显式开启；投影使用 JSON Pointer；文件 UTF-8 原子落盘；所有结果仍脱敏 |

### 不可回退的安全验收

- inspect 与 plan 永不 POST；真实环境不运行 apply。apply 仍要求具体 Bug ID 二次确认、字段白名单、超时先回读和写后完整验证。
- 敏感键按大小写、camelCase、连字符和下划线归一化识别；覆盖 password/hash、token、cookie、authorization、session、zentaosid、secret 和 api key 家族。字符串中的凭据查询参数与认证头也必须清理。
- `user me` 与 doctor identity 只返回 `id/account/display_name`；IP、邮箱、手机号、登录历史及厂商用户对象不得进入输出。
- `ok:false` 与进程退出码零的组合永远非法，并以实际 console entrypoint 子进程测试锁定。
- Build 名称只做 trim/casefold 后的完整匹配，不做模糊猜测；同名必须返回候选列表。`trunk` 继续合法。
- 乱码修复以捕获的响应字节为依据；正确 UTF-8 中文不得经过启发式二次转码。

## 1.0 系统化重构测试计划（实现前）

本轮是破坏性整体替换：不保留旧命令名、旧参数或旧机器输出兼容层。测试只通过以下已确认的 seam 观察行为，不锁定包内实现细节：

1. **Presentation seam**：已安装的 `zentao-cli` 命令、Click 测试入口，以及 `zentao-cli.response/v1` / `zentao-cli.stream/v1` 输出。
2. **Application seam**：连接与身份、目录发现、Bug 读取、证据导出、Bug 解决用例的公开接口；测试注入外部禅道 port，不模拟内部模块调用顺序。
3. **Domain seam**：查询、结果、错误和解决计划模型及其业务不变量。
4. **Adapter seam**：Legacy、REST v1 与受控 `httpx.MockTransport` 之间的协议；厂商字段只能在 adapter/解析层出现。
5. **Evidence seam**：v6 资料包目录、文档、清单和原始证据；保留现有 Windows 原子替换重试行为。

### 实施阶段与 tracer bullets

| 阶段 | 首个失败测试 | 最小可观察结果 | 完成条件 |
|---|---|---|---|
| 1. 结果与错误协议 | `config show --json` 返回统一成功信封 | `schema/ok/command/data/meta` 稳定且脱敏 | 普通 JSON、错误 JSON、JSONL item/summary/error 共用单一实现 |
| 2. 命令框架 | 无参数显示帮助，`config list` 替换 `config profiles` | 目标命令树可从任意目录调用 | 所有旧命令已迁移，无默认 REPL、无兼容别名 |
| 3. 查询用例 | `bugs list --scope ...` 返回不含 raw 的摘要 | application 用例持有分页、筛选和并发语义 | presentation 不解析厂商字段，不直接创建后端 |
| 4. 能力 adapters | `server probe` 报告每项 backend capability | 六个能力 port 可独立发现与替换 | Legacy/REST 差异明确，raw 仍严格只读 |
| 5. 证据与文件 | `bugs export` 默认仅返回 root/数量/失败 | v6 内容不回退，`--details` 才展开文件 | `files download`、`--attachments all|none` 和原子落盘通过 |
| 6. Bug 解决 | `bugs resolve ID --inspect/--plan/--apply` 强制三选一 | 确定性计划、确认、白名单 POST、回读验证 | 幂等、冲突、超时核验、构建/重复 Bug 规则全部通过 |
| 7. 发布验收 | 强制调用全局已安装命令 | 仓库外目录仍得到同一协议 | Ruff、format、Mypy、全套测试与真实只读 E2E 全通过 |

### 测试清单计划

- `test_domain.py`：约 18 个测试，覆盖稳定响应、错误、能力、查询和解决计划模型。
- `test_application.py`：约 24 个异步测试，覆盖五类用例、分页/并发、doctor 复用和解决状态机。
- `test_adapters.py`：约 22 个测试，覆盖 Legacy/REST 认证、读取、能力发现、厂商防腐层、白名单 POST 与超时后先回读。
- `test_presentation.py`：约 24 个 Click/子进程契约测试，覆盖完整目标命令树、专用人类输出、JSON/JSONL 和错误退出码。
- `test_evidence.py`：约 14 个测试，承接并扩展当前导出、附件失败隔离、Windows 原子替换重试和 v6 文件验证。
- `test_full_e2e.py`：计划 7 个真实只读测试；绝不对真实 Bug 执行 apply。

测试数量是实现前估计；最终以逐个 red→green 垂直切片产生的行为测试为准，不为达到数量而测试私有函数。

### 统一机器输出契约

- 每个普通 JSON 成功结果必须是 `zentao-cli.response/v1` 信封，并包含准确的 `command`；连接后的命令在 `meta` 提供 profile/backend。
- 每个预期错误必须包含稳定 `code`、人类可读 `message`、布尔 `retryable` 和可供智能体自纠的 `details`，且沿用稳定退出码分类。
- 厂商原始响应只允许位于 `data.vendor`；`bugs list` 默认摘要和错误详情都不得泄露 Session、Token、密码或带查询参数的内网 URL。
- JSONL 每行使用 `zentao-cli.stream/v1`；成功流至少包含 `item` 和最终 `summary`，失败流包含 `error`，写文件后 stdout 仍返回稳定摘要。
- 人类输出按命令专门渲染；测试关键标题、列和空态，不依赖 Rich 控制字符或通用递归字典布局。

### 命令契约测试

- 根命令无参数显示帮助并成功退出；只有显式 `repl` 才进入交互模式。
- 目标树严格为 `doctor`、`config list|show|set|path`、`auth store|check|clear`、`server probe`、`user me`、`projects list`、`products list`、`bugs list|show|export|resolve`、`files download`、`raw get`、`repl`。
- `bugs list` 强制使用 `--scope assigned|project|product` 表达范围，并验证范围 ID 的必需/互斥关系；默认结果不含 raw。
- `bugs show --view overview|description|timeline|metadata|full|raw` 的每个视图都有独立已知字面值断言；raw 只嵌套于 `data.vendor`。
- `bugs export --attachments all|none` 默认给出紧凑摘要；`--details` 才包含逐 Bug/逐文件信息。
- `files download` 替换 `files get`；旧的 `config profiles`、`files get`、`bugs show --raw` 和隐式范围参数应作为未知用法失败。
- `doctor` 组合配置、凭据来源、探测、认证、身份和能力结果；其 application 测试验证结果语义，不断言内部调用次数。

### Bug 解决安全与状态机测试

- `--inspect`、`--plan`、`--apply` 必须且只能选择一个；inspect 只读取事实，plan 只生成确定性计划，两者均不发送 POST。
- 支持的 resolution 严格为 `fixed|bydesign|duplicate|external|notrepro|postponed|willnotfix`。
- `fixed` 缺少字符串 build 返回 `BUILD_REQUIRED` 和 `allowed_builds`；`trunk` 必须合法。`duplicate` 缺少目标返回稳定错误；其他 resolution 不接受无关字段。
- apply 必须在目标、权限、状态和服务端前置条件上完全一致，任何不一致都在 POST 前拒绝（原计划要求独立的 `confirm` 闸门；该参数在 3.3 已删除，现行授权入口是 `--execute` 或 `--plan-out` + `ops apply`）。
- Legacy adapter 只允许向 `bug-resolve-{id}.json` 提交白名单字段 `resolution/resolvedBuild/duplicateBug/assignedTo/comment`；不存在通用 POST、批量解决或 raw 写入口。
- POST 成功后必须回读并验证状态、解决方案、版本、人员和 Resolved action/history，只有全部一致才返回 `verified: true`。
- POST 超时后先 GET：若目标已经生效则返回已验证结果；若未生效则返回不可盲重试的稳定错误。相同目标已解决返回幂等结果，目标不同返回冲突。
- 所有真实 E2E 仅执行 inspect 和 plan；除非用户明确批准具体 Bug ID，不存在真实 apply 测试入口或环境开关。

### 真实只读端到端计划

真实环境仍使用安全配置档或显式测试环境变量取得凭据，不写入仓库、不回显秘密：

1. `doctor`/`server probe`：验证 12.4.2 连通性、认证、身份和 capability 报告。
2. `projects list`/`products list`：验证目录稳定 ID 与统一响应信封。
3. `bugs list --scope assigned`：验证自动分页、紧凑摘要和 JSONL summary。
4. `bugs show`：分别验证 overview、timeline、metadata、full；仅为解析审计读取 raw view。
5. `bugs export`：验证真实 v6 资料包、附件字节、失败隔离和紧凑 stdout。
6. `files download`/`raw get`：只读取已知文件与已批准 GET 路由，验证绝对 URL 拒绝。
7. `bugs resolve --inspect` 与 `--plan`：选取只读样本验证计划；测试代码硬性禁止 `--apply`。

### 完成记录规则

只有实际通过的命令才写入本文档结果区。最终记录 `uv run pytest -v --tb=no` 完整测试名、通过率和耗时，以及 Ruff、format、Mypy、可编辑安装、强制全局命令和真实只读 E2E 的准确结果。REST v1 若仍没有真实环境，必须继续明确记录为未覆盖限制。

## 2.1 安全 Session 复用测试结果

执行日期：2026-08-14。

- 总计收集 103 项：96 项本地/模拟/子进程测试，7 项需要显式真实 E2E 环境变量的只读测试。
- 两个独立 CLI 进程只冷登录一次；4 进程并发冷启动连续压力运行 5 轮，每轮都恰好一次登录。
- 覆盖有效缓存复用、8 小时 TTL、过期/服务端拒绝/错账号刷新、无密码 doctor、`auth clear` 失效、Session `repr` 防泄漏和不透明锁文件名。
- 并发测试捕获并修复了“等待锁前取时导致新 Session 被误判为未来”的竞态；Windows 锁保留稳定文件身份。
- 所有 `@contextmanager` 实现与测试夹具均使用 `Generator[..., None, None]`，不再使用已弃用的 `Iterator[...]` 返回注解。

```text
uv run pytest -m "not live" -q
96 passed, 7 deselected in 53.70s

uv run ruff format --check src tests  -> 61 files already formatted
uv run ruff check src tests           -> All checks passed
uv run mypy src                       -> Success: no issues found in 49 source files
uv tool install --editable . --force  -> zentao-cli 2.1.0 + filelock 3.32.3
```

真实 `company` 配置只读验证：连续两次 `auth check` 均报告 `cached-session`，未触发新密码登录；doctor 报告 `authenticated=true`、`session_reused=true`，身份字段严格为 `id/account/display_name`，总耗时约 2.9 秒。未执行 `--apply` 或任何 Bug 写操作。当前 shell 未提供 `ZENTAO_E2E_*`，因此本轮没有重复运行 7 项完整真实套件，以免绕过新 Session 复用路径制造额外登录记录；其最近一次基线仍为 7/7 通过。

已知限制：REST v1 不复用 Legacy Session，且仍没有真实新版禅道环境验收；业务请求失败后不会透明重新认证或重放。

## 2.0 安全性与目录能力优化测试结果

执行日期：2026-08-14。

### 测试规模与结果

- 总计收集 93 项：86 项本地/模拟/子进程契约测试，7 项真实只读 E2E。
- `test_security.py` 覆盖递归键和值脱敏及业务字段误杀边界；JSON、JSONL、人类错误、原子 JSON 文件和 v7 证据包均在最终外送 seam 应用同一策略。
- `test_diagnostics.py` 与 doctor 子进程测试覆盖严格身份白名单、准确凭据来源、单认证运行时和各阶段耗时。
- Build 测试覆盖正式目录、项目/产品范围、搜索、结构化候选、ID/唯一完整名称解析、歧义/未知拒绝及规范 ID 计划。
- Raw 测试覆盖错误 charset 下的 UTF-8 中文、默认摘要、RFC JSON Pointer 投影、stdout 限制、UTF-8 原子文件和递归脱敏。
- 真实 workflow 只执行 inspect/plan；没有执行 `--apply`，没有修改任何真实 Bug。

```text
uv run pytest -m "not live" -q --tb=short
86 passed, 7 deselected in 72.99s (0:01:12)

uv run pytest -q --tb=short
93 passed in 82.05s (0:01:22)
```

### 静态质量、安装与仓库外烟测

```text
uv run ruff format --check .  -> 60 files already formatted
uv run ruff check .           -> All checks passed
uv run mypy src               -> Success: no issues found in 48 source files
uv tool install --editable . --force
zentao-cli --version           -> zentao-cli, version 2.0.0
```

从仓库外目录使用 `company` 配置完成真实 doctor、激活 Bug 摘要、结构化 inspect、正式 `builds list`、显示名 Build plan、错误 Build plan 和 Raw 摘要验证：凭据来源为 `keyring`；显示名计划同时返回规范 ID/名称；`BUILD_NOT_ALLOWED` 的退出码为 1；Raw 默认只返回对象摘要。全部是 GET 或 plan，没有业务写请求。

已知限制：REST v1 adapter 继续只有单元/契约覆盖，没有可用的真实新版禅道环境；其 Bug workflow 仍明确不可用，不存在兼容或降级写入。

## 1.0 系统化重构测试结果

执行日期：2026-08-14。

### 实际测试清单

- `test_adapters.py`：4 个测试。
- `test_application.py`：6 个测试函数；参数化后收集 7 项。
- `test_core.py`：32 个测试函数；参数化后收集 34 项。
- `test_domain.py`：10 个测试。
- `test_presentation.py`：9 个测试。
- `test_full_e2e.py`：7 个真实只读测试。
- 总计收集 71 项，其中本地/模拟 64 项，真实只读 7 项。

### 本地、契约与模拟 workflow

```text
uv run pytest -m "not live" -v --tb=no
collected 71 items / 7 deselected / 64 selected
64 passed, 7 deselected in 10.30s
```

覆盖目标命令树、无参数帮助、统一 response/stream 协议、稳定错误、脱敏、配置、Legacy/REST capability、分页与有界并发、六种详情视图、v6 证据、附件失败隔离、Windows 原子替换重试，以及 resolve 参数规则、零写 inspect/plan、单次白名单 POST、冲突、幂等、超时回读和写后历史验证。

### 真实禅道只读 E2E

```text
tests/test_full_e2e.py::test_live_probe PASSED
tests/test_full_e2e.py::test_live_authentication_and_identity PASSED
tests/test_full_e2e.py::test_live_catalogs_and_assigned_bug_inventory PASSED
tests/test_full_e2e.py::test_live_bug_detail_and_bounded_batch PASSED
tests/test_full_e2e.py::test_live_export_via_cli PASSED
tests/test_full_e2e.py::test_live_doctor_via_cli PASSED
tests/test_full_e2e.py::test_live_resolution_inspect_and_plan_are_read_only PASSED
7 passed in 35.00s
```

真实环境验证了禅道 12.4.2 Legacy Session API、目录、自动分页、详情、真实附件导出、doctor capability，以及 resolve inspect/plan。测试代码和执行命令均未包含 `--apply`，没有修改任何真实 Bug。

### 静态质量与安装

```text
uv run ruff format --check src tests  -> 49 files already formatted
uv run ruff check src tests           -> All checks passed
uv run mypy --strict src              -> Success: no issues found in 42 source files
uv tool install --editable . --force  -> zentao-cli 1.0.0 installed
```

从仓库外目录调用全局命令，验证 `zentao-cli --version` 为 1.0.0，根帮助和 `bugs resolve` 可见；使用安全 `company` 配置完成 doctor、active 清单、inspect 和 postponed plan，全部成功且 plan 不含 `verified`，证明没有进入写流程。

已知限制：REST v1 adapter 具有单元/契约覆盖，但仍没有真实新版禅道环境；其 `bug_workflow` 明确为 false，不提供兼容或降级写入。

## 0.3 完整详情测试计划

- 服务端详情响应作为原始证据保存，键、嵌套结构和值不得被规范化过程改写。
- 稳定详情模型结构化呈现产品、项目、模块路径、计划、需求、任务和版本上下文。
- 每条操作记录包含操作者账号与姓名、时间、中文动作名称、评论 HTML/纯文本/Markdown，以及全部字段变更历史。
- 附件统一发现正文内嵌文件、评论内嵌文件和 `bug.files` 元数据，按文件去重并保留全部来源。
- `bugs show` 默认输出精简的完整结构化视图，`--raw` 明确输出未经改写的服务器响应。
- 原始响应完整保留，同时把稳定元数据、复现内容、时间线和附件拆分为独立读取单元。
- Markdown 必须可读地覆盖核心字段、生命周期、上下文、复现步骤、附件、评论、操作历史和未提升的其他原始字段。

## 0.4 渐进式资料包测试计划

- `README.md` 只承担分诊摘要与文件导航，不包含复现全文、评论全文或厂商原始字段。
- `description.md` 只包含复现信息和正文附件链接，不混入操作时间线。
- `timeline.md` 只包含评论、操作记录和字段变更，不混入庞大字段目录。
- `metadata.json` 只提供稳定核心信息、上下文、生命周期、附件索引和数量统计。
- `raw.json` 单独保存完整原始响应；常规分析无需加载它，但信息仍零损失可审计。
- v6 清单明确每个文件的用途，使智能体能够按需加载而非一次吞入全部内容。

## 0.2 异步批量能力测试计划

- Pydantic 模型校验配置、查询范围、分页上限和规范化结果，禁止意外字段。
- 异步客户端自动认证，按页迭代并在达到 `limit` 后立即停止。
- 项目与产品目录兼容禅道 12.x 以 ID 为键的对象响应。
- Bug 查询统一支持“指派给我”、单个或多个项目、单个或多个产品。
- JSONL 逐条写出，不要求先把全部 Bug 收集到内存。
- 多 Bug 详情和导出采用有界并发；单个任务失败时返回可定位的失败项。
- 附件使用 HTTP 流写入临时文件后原子替换，不在内存中保存完整文件。
- 原有登录、详情、原始只读 GET、配置安全和资料包格式继续兼容。

## 测试清单

- `test_core.py`：34 个确定性的单元测试和 CLI 测试。
- `test_full_e2e.py`：计划 5 个显式连接真实禅道服务的测试。

## 单元测试计划

### 配置

- 规范化安装根地址、登录页地址和 `api.php` 地址。
- 拒绝不支持的 URL 协议。
- 多配置档 TOML 往返一致，且绝不持久化密码。
- 正确保存并选择默认配置档。

### 旧版 API 客户端

- 解码旧版接口二次编码的响应体。
- 拒绝失败响应和畸形响应。
- 使用 Session 登录并保持 Cookie。
- 按页码、每页数量和排序字段读取“指派给我”的 Bug。
- 不改变服务端事实，仅在本地按状态过滤。
- 获取 Bug 详情和经过认证的文件字节。
- 拒绝 `raw get` 访问绝对 URL。

### 导出

- 保持顺序并去重 `{文件ID.扩展名}` 引用。
- 把描述 HTML 和图片占位符转换为可读 Markdown。
- 生成稳定清单、原始 JSON、HTML、Markdown 和经过验证的附件。
- 拒绝意外覆盖非空导出目录。

### 已安装命令

- 优先从 PATH 解析 `zentao-cli`，开发环境才回退到当前模块。
- 从任意工作目录通过子进程验证 `--help` 和 JSON 格式的 `server probe`。
- 验证配置输出绝不包含注入的密码。

## 真实端到端测试计划

显式运行该套件时必须提供 `ZENTAO_E2E_BASE_URL`、`ZENTAO_E2E_ACCOUNT` 和 `ZENTAO_E2E_PASSWORD`，缺少任一变量即测试失败。

1. **兼容性探测**：无需登录检测服务、版本线索和旧版接口。
2. **认证与身份**：调用真实 Session API 登录，并核对当前账号。
3. **Bug 清单**：读取至多 100 条 Bug，验证字段、状态和分页信息。
4. **Bug 详情**：选择清单中的 Bug，核对详情 ID 和操作历史。
5. **真实导出**：选择包含截图的 Bug，下载真实文件，校验清单、非空字节和 PNG 文件头，并打印资料包路径供人工检查。

## 真实工作流

**场景：为代码智能体准备一个指派 Bug**

- 探测兼容性并认证。
- 列出激活状态的指派 Bug。
- 读取完整 Bug 和操作历史。
- 导出原始事实、可读复现步骤和截图。
- 验证所有清单文件真实存在且附件非空。

## 测试结果

执行日期：2026-08-13。

### 单元测试与命令子进程测试

```text
collected 34 items
34 passed
```

覆盖 Pydantic 配置与查询校验、Session 认证、自动分页、过滤后继续翻页、多项目/多产品查询、两种目录响应、异步并发上限、JSONL 增量输出、完整详情装配、评论与历史、三类附件发现、原始响应不变性、结构化/原始 CLI 模式、事务式资料包、覆盖替换、失败清理、绝对 URL 拒绝、错误消息 Session 脱敏、命令帮助和密码防泄漏。

### 真实禅道端到端测试

```text
tests/test_full_e2e.py::test_live_probe PASSED
tests/test_full_e2e.py::test_live_authentication_and_identity PASSED
tests/test_full_e2e.py::test_live_catalogs_and_assigned_bug_inventory PASSED
tests/test_full_e2e.py::test_live_bug_detail_and_bounded_batch PASSED
tests/test_full_e2e.py::test_live_export_via_cli PASSED
5 passed in 34.89s
```

真实环境验证了禅道 12.4.2 的 Session API、项目与产品目录、指派 Bug 清单、有界批量详情、结构化评论与字段变更、正文/评论附件合并、原始响应完整保留、真实截图流式下载和 v6 渐进式 CLI 导出。另行实测了项目 494 与产品 62 的范围查询。

### 并发实测

同一真实禅道 Session 下读取 4 个详情（包含重复 ID，用于保持请求内容一致）：

```text
concurrency=1: 7083 ms
concurrency=4: 5012 ms
speedup:       1.41x
```

原生异步在当前服务器上有实际收益，但受 PHP Session 和服务端处理限制，不应假设并发数与加速比线性增长。

### 静态质量

```text
ruff check: 通过
ruff format --check: 通过
mypy --strict: 通过
```

当前缺口：REST v1 适配器已有单元级结构保障，但尚未连接一套真实的新版禅道环境验收；所有写入功能均刻意不在当前范围内。

### v6 全量资料包验收

- 当前指派的 69 个激活 Bug 已全部覆盖导出为 v6。
- 69 个目录必需文档零缺失，旧 `bug.md`、`bug.json`、`description.html` 零残留。
- `README.md` 平均约 1 KB，`raw.json` 平均约 12 KB；常规分诊无需加载完整原始响应。
- 4 个禅道图片接口返回空文件，均在各自清单中记录明确文件 ID；其余文档和附件成功保留。

### 2.2 写入扩展验收（2026-09-04）

- 工作区和强制全局安装命令两轮非 live 回归均为 134 passed、7 deselected；ruff、格式检查、strict mypy 通过。
- 新增覆盖：备注/图片/本人备注编辑、零写计划、字段保持、图片文件变化、同一操作去重、旧历史误判、上传中断、崩溃恢复、进程锁、两类上传响应及实际图片 src 核验。
- 全局安装版本为 2.2.0，从仓库外成功执行版本查询及只读 operations verify。
- 用户明确授权的真实业务交付单独执行：63409 的 action 743431，最终内嵌图片 309359/309360/309361，下载 SHA-256 与本地截图一致，Bug 状态及业务字段未变；真实写入不进入自动化测试套件。
- 已核实 Legacy 编辑器图片不会进入普通附件列表。错误图片引用在原备注上修复；早期上传的未知结果保留操作记录，没有自动清理远端文件。
- REST 写入、普通附件、其他生命周期命令与批量写入仍未实现。
