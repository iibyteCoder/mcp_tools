# zentao-cli 2.2 能力扩展设计（历史记录）

日期：2026-09-04。本文保留 2.2 版本的设计依据与实施背景，不再作为当前命令或扩展规范。文中旧命令不可用于 3.0。

当前模块边界、命令和扩展入口以 [README](README.md)、[ZENTAO.md](ZENTAO.md) 及 `docs/superpowers/specs/2026-09-04-zentao-cli-v3-design.md` 为准。3.0 已采用业务领域分组、资源模块和注册式操作恢复。

## 1. 目标与范围

让 CLI 能持续增加禅道业务能力：查询所需目录、追加沟通和证据、修改业务字段、执行状态流转，并准确说明服务器是否支持、执行了什么、是否验证成功及失败后如何继续。

本次设计覆盖扩展机制与实施顺序。首个交付是独立备注及截图证据，第二个消费者是已有 resolve 流程；用这两种不同操作验证公共机制，再扩展指派、编辑和状态流转。Bug 63409 是首个真实业务验收目标，不进入通用代码或测试常量。

已有读取、认证、导出、输出和组装模块继续使用。删除、权限管理、任意 HTTP 写入、通用脚本执行及批量写入暂不开放；后续新增资源也必须有业务契约与验证依据。

## 2. 已核实的基础与缺口

现有 `presentation → application → domain` 分层、`ZentaoApplication`、两个 backend adapter、唯一认证协调模块及 response/v2 均可保留。

resolve 的只读 `--inspect` 由 `BugResolutionService.inspect()` 直接 GET（`gateway.bug` → `resolution_facts` → capabilities），所有写入统一走 `OperationRegistry → BugResolutionService → OperationPipeline` 单管线，不保留第二套执行分支或 re-export。2.2 时存在以下扩展缺口：

- `bug_workflow: true` 实际仅证明 resolve 可用，不能代表 comment、edit、activate 或 close。
- `ResolvePlan.payload` 带厂商字段，计划与执行重新组装，尚无持久化的冻结计划及内容一致性校验。
- resolve 的“目标状态相同”可以帮助识别重复调用，但同样的判断不适用于备注追加、创建记录和多步附件上传。
- 当前验证会查找已有 Resolved 历史；扩展时必须区分本次产生的历史与过去相似的历史，不能复用为所有写入的完成判据。
- 现有文件能力只有下载；截图上传、与业务对象关联、部分完成和后续恢复尚无契约。
- 所有能力集中于布尔矩阵，未区分实现支持、部署版本验证、当前账号权限与当前对象可操作性。

对禅道 12.4.2 官方源码的核实：

- `bug.edit($bugID, $comment = false)` 在 comment 为真时跳过 Bug update 和普通 saveUpload；只提交 comment 可以产生 Commented 历史。
- `file.ajaxUpload($uid)` 接收 imgFile，上传成功后把图片加入 Session 中对应 uid 的 album。
- `action.create` 接收 uid 时处理备注图片 URL 并关联业务对象。备注及图片因此至少涉及两个远端写入步骤，不能宣称原子事务。

依据：[bug/control.php](https://github.com/easysoft/zentaopms/blob/zentaopms_12.4.2_20200915/module/bug/control.php)、[file/control.php](https://github.com/easysoft/zentaopms/blob/zentaopms_12.4.2_20200915/module/file/control.php)、[action/model.php](https://github.com/easysoft/zentaopms/blob/zentaopms_12.4.2_20200915/module/action/model.php)。这些是接口实现依据，仍需受控 HTTP 测试和获授权的实际调用核验部署差异。

## 3. 方案选择

| 方案 | 优点 | 代价与判断 |
|---|---|---|
| 每个新命令复制 resolve 流程 | 首个命令开发快 | 确认、失败恢复、附件和回读策略会多处漂移 |
| 通用资源 CRUD／HTTP 映射引擎 | 表面统一、命令易生成 | 禅道操作不是同构 CRUD；会泄露厂商字段，并削弱操作级验证 |
| 明确业务命令 + 共享写入协调 + 操作独立契约 | 用户接口清楚，共用基础行为，保留业务差异 | 首次需要明确计划和结果模型；采用此方案 |

不引入外部插件系统或动态路由配置。扩展点先是代码内注册的、有类型的操作；目录、分页、导出等读取能力沿用当前专用模块。

## 4. 能力版图与命令组织

命令按业务资源组织，动词直接表达动作。帮助、机器发现与错误使用同一份能力描述，未实现的动作不伪装为可用命令。

| 能力组 | 拟议接口 | 完成判据 |
|---|---|---|
| 发现与目录 | `capabilities list/show`；按需要增加 `users list`、模块目录及字段选项查询 | 返回稳定 ID、范围和限制，消除按显示名猜参数 |
| Bug 查询 | 现有 `bugs list/show/export` | 保持过滤、分页和证据导出契约 |
| 备注与证据 | `bugs comment ID`，`--body-file`、可重复 `--attachment` | 新备注原文、作者、action ID 和图片关联可回读 |
| 字段维护 | `bugs edit ID --patch-file`、`bugs assign ID --assignee` | 仅显式字段变化；省略不等于清空 |
| 生命周期 | 现有 `bugs resolve ID`，后续 `activate/close` | 对应前置状态、目标状态与本次操作历史匹配 |
| 创建 | 后续 `bugs create --input-file` | 新对象 ID、输入字段及关联正确；独立的防重复策略 |
| 文件 | 现有 `files download`；按真实需求增加对象级附件动作 | 上传与对象关联分别验证，不能仅凭上传成功判定完成 |
| 执行记录 | `operations show/verify/resume OPERATION_ID` | 查进度、只读核验或继续已证明未执行的步骤 |
| 后续业务资源 | task/story/build 的确切操作 | 先补领域契约、目录、后端支持和验收，再注册命令 |

`--attachment` 的支持类型由具体动作能力声明。第一阶段仅支持已核实的编辑器图片，不能把 PDF、日志或压缩包送入图片端点。普通附件以后通过已验证的业务附件流程实现。

## 5. 能力描述：支持、权限与状态分开

增加以 `bug.comment`、`bug.resolve`、`bug.assign`、`evidence.image.upload` 为键的描述：

- 实现支持：supported / unsupported，包含后端、限制和不支持原因。
- 验证依据：仅受控测试通过、已在某部署版本实际验证、或版本未知。
- 操作契约：输入 schema、允许改变的字段、允许附带的证据类型、恢复类别。
- 对象预检：基于目标返回 allowed / denied / unknown、前置条件和候选 ID。

服务端没提供权限信息时报告 unknown；不从“可读取 Bug”推断“可追加备注”。HTTP 403 或业务权限拒绝必须正常失败，不切换其他账号或接口来规避。

旧布尔能力字段保持原义，新增结构化目录承载精确能力，不把 `bug_workflow` 扩大解释为所有写入。无真实 REST v1 验证的新增能力明确 unavailable；不静默切换 Legacy。

## 6. 模块职责与扩展接口

```text
Click 命令 / 未来其他调用入口
           ↓
ZentaoApplication
  ├─ 现有查询、投影、导出模块
  └─ MutationCoordinator
       ├─ 操作契约：CommentOperation / ResolveOperation / ...
       ├─ EvidencePublisher：图片准备、上传、关联验证
       └─ OperationStore：计划、步骤进度、恢复事实
           ↓
能力明确的 Gateway / Ports
           ↓
Legacy / REST adapters（解释厂商字段与路由）
```

- presentation：参数解析、文件输入、调用、输出；不拼 HTML、不推导状态机、不处理 Session。
- domain：每种动作独立的 Intent，稳定 PlannedOperation、EvidenceManifest、Outcome；不存可执行 URL 或任意 payload。
- application：操作实现定义读取集合、前置条件、预期变更、保持条件、步骤和验证方式；协调模块统一执行次序、锁、记录和异常处理。
- adapters：实现指定动作的路由、参数白名单、UTF-8 编码、响应映射；没有由计划文件决定 URL 或 HTTP 方法的入口。
- composition：组装明确的操作注册表及依赖，新增实现仍从这里接入。

协调模块的外部接口收敛为 `inspect(intent)`、`plan(intent)`、`apply(plan_ref, confirmation)`、`verify(operation_id)`、`resume(operation_id, confirmation)`。它不决定所有业务规则；操作实现返回有类型的前置条件、步骤及验证结果。

用 comment 和 resolve 两个真实消费者提取共用行为；只属于一个操作的条件留在该操作内，不先设计可编程工作流 DSL。

## 7. 计划、执行与可审阅结果

所有新写入动作保留 inspect/plan/apply 的调用习惯。正常使用可以一条 apply 完成内部预检；已有授权无需再人工交互确认。需要先审阅时，使用可持久化计划：

```powershell
zentao-cli bugs comment ID --plan --body-file note.txt --attachment screenshot.png --output comment-plan.json
zentao-cli bugs comment ID --apply --plan-file comment-plan.json --confirm ID
```

计划包含 schema 版本、操作 ID、服务器/账号指纹、目标、规范化输入、预期变更、保持条件、前置条件、证据名称/字节数/SHA-256，以及执行步骤。只读 inspect/plan 不上传、不预约服务器对象。

apply 从计划的类型化业务输入生成后端请求，拒绝额外字段、错误目标、错误服务器/账号、文件变化和不满足的前置条件；不接受计划中注入的任意路由。计划哈希用于内容一致性，不代表授权证明或防篡改签名。用户授权由调用方的明确请求建立，CLI 的 confirm 用于减少目标误操作。

直接 apply 的输入也先冻结成同样的内部计划并写入操作记录；一旦发送写请求，该操作 ID 对应的意图不可替换。旧 resolve 参数暂时保留，由兼容入口构造类型化输入，逐步迁移内部实现。

状态核对按操作选取必要字段，避免把无关访问记录变化当作冲突。服务端无条件写入或版本令牌时，写前读取只能减少竞态，不能提供强并发控制；写后仍须识别冲突，不能承诺跨客户端 exactly-once。

## 8. 不同操作采用不同验证与防重复策略

| 操作 | 前置条件／保持条件 | 写后验证 | 重复调用判定 |
|---|---|---|---|
| comment | 对象可访问、备注权限；保持业务字段和状态 | 本次新增 Commented action、原文、当前作者、关联图片 | 同一操作记录绑定 action ID；不能以“历史中有相同文本”当作本次成功 |
| resolve / activate / close | 本操作允许的源状态和必要字段 | 目标状态、指定字段与本次历史 | 根据操作记录与目标事实确认；新操作遇到相同状态需区分无需变更与历史已执行 |
| assign / edit | 相关字段旧值及有效候选 | 指定变更与未授权字段保持 | 操作记录 + 目标字段；并发变化返回 conflict |
| create | 必填项、目录与项目约束 | 返回 ID 和字段 | 优先服务器请求标识；缺失时无法唯一定位就报告 unknown |

正文只做明确的换行规范化，并按安全纯文本渲染；保留中文内容，不用宽松模糊匹配掩盖乱码。富文本支持单独声明允许范围。上传图片引用由 adapter 生成，调用方不需要处理 HTML 或 file-read 路由。

## 9. 图片证据是多步操作

1. 本地准备：校验文件存在、大小、类型/内容，计算摘要；在第一笔远端写入前冻结可供本次使用的文件内容。
2. 创建本地操作记录与上传会话标识；远端图片上传顺序执行，保存返回的文件 ID 和安全关联信息。
3. 生成最终备注，在同一有效会话中通过仅备注端点提交正文、图片引用及关联标识。
4. 回读新增历史和附件关联，按附件 ID 下载核对。对于原样 PNG 校验摘要；若服务器转换图片，单独定义转换验证策略，不能沿用原文件摘要判成功。
5. 返回 action ID、file IDs、各步结果以及整体 verified。

图片会话标识若用于恢复，应按敏感恢复材料保存在凭据存储中；公开记录不保存 Cookie、Session 或包含认证查询参数的 URL。

第二张图片失败或最终备注失败可能留下已上传图片。结果必须明确为 partially_applied 或 unknown，列出已知远端文件 ID，不能称为“已回滚”。自动删除远端孤立图片不属于默认恢复流程。

Session 失效后不能假设 album 仍存在，不能仅凭旧图片 URL 重发备注。先核验关联能力；无法证明旧文件可以安全接续时保留记录并报告恢复限制。不得为追求恢复而直接改服务器数据库。

## 10. 操作记录、异常与恢复

操作记录使用本地用户数据目录，按服务器/账号指纹和操作 ID 隔离，原子写入，支持进程间锁；同一操作不能由两个 CLI 进程同时执行。正文和截图是业务数据，明确记录目录与保留策略，不自动上传完整执行日志。

状态为 planned、running、verified、rejected、partially_applied、unknown。每步记录 planned / sending / confirmed / unknown。发送前先落盘 sending；进程在网络写入后崩溃时，恢复必须把 sending 视为待核验，不能当作未执行。

- 明确拒绝且未写入：返回拒绝原因，可在修正输入后建立新计划。
- 传输超时、响应解码失败、服务端 5xx 或写后读取失败：先核验实际远端结果；无法确定时 unknown，不能自动重放。
- `operations verify` 只读取，不发送任何写请求。
- `operations resume` 仅继续已证明未执行的步骤，已完成步骤复用已验证结果；不把相同文字或近似时间作为充分证据。
- 跨机器重试、本地记录丢失或服务端缺少可关联请求标识时，不承诺可靠去重。对不确定的追加写入保留人工核验入口。

沿用现有 `CommandError` 协议并增加精确 code，例如 PLAN_STALE、INPUT_CHANGED、WRITE_PARTIALLY_APPLIED、WRITE_OUTCOME_UNKNOWN。`retryable` 仅表示同一请求能否安全重放，不代表“再运行也许能成功”。恢复动作通过结构化 recovery 字段表达。

response/v2 外层保持兼容。写入结果新增 operation_id、outcome、verified、effects、verification 和 recovery；只有完整后置条件成立时才返回 verified=true。部分完成和 unknown 使用 ok=false 及非零退出码，同时保留已发生副作用的信息。

## 11. 测试与兼容

测试从 application 的完整操作接口验证行为，adapter 使用受控 HTTP 验证真实路径和字段，CLI 测试覆盖参数与输出协议。

必要验收包含：零写 inspect/plan、非法字段和目标拒绝、中文/多行/特殊字符、图片类型与大小检查、计划后文件变化、保持状态与业务字段、新旧历史区分、重复执行同一操作、合法重复备注作为新操作、权限拒绝、REST 能力缺失、多图中途失败、上传后 Session 失效、POST 前后进程中断、传输超时但已生效、写后读取失败和两个进程竞争。

resolve 迁移须运行原测试，额外覆盖旧历史误匹配问题；现有输出字段和确认参数不悄悄改义。新增能力单独加入帮助与 schema，breaking change 才升级输出 schema 或主版本。

真实自动化回归仍只读。真实写入验收使用明确授权的具体目标；本次 Bug 63409 的用户请求授权备注和截图，不授权修改其状态、指派、解决方案或其他内容。

## 12. 实施顺序与完成标准

| 阶段 | 交付 | 完成标准 |
|---|---|---|
| A：契约与发现 | 操作级能力描述，comment/resolve 类型化输入及验证契约 | 两种操作可以准确描述差异；inspect/plan 零写 |
| B：首个完整操作 | comment + 图片证据 + 最小操作记录/恢复 | 受控失败测试通过；63409 备注、三图及状态保持回读成功 |
| C：第二个消费者 | resolve 迁入公共协调模块 | 原回归通过，共同规则只有一个实现，解决专用条件仍独立 |
| D：高频 Bug 操作 | 按实际需求补目录、assign/edit/activate/close | 每个动作有后端依据、保持条件、失败恢复与验收 |
| E：新资源与规模化 | 根据真实需求扩展 create/task/story/build | 复用机制且不侵入现有业务规则；批量写入另行设计授权与逐项恢复 |

每新增一个动作必须同时交付：业务契约、能力描述、类型化输入、adapter 映射、验证/恢复实现、接口级测试、帮助和技能文档。动作名不是功能完成标准。

## 13. 当前交付状态

2.2 已落地操作级能力发现、独立备注/PNG 发布、本人备注编辑、冻结备注计划、操作记录与锁、只读核验，以及 comment/resolve 共用写入协调。63409 已完成实际备注与三张当前截图的回读和摘要验证，action ID 743431，最终文件 ID 309359、309360、309361；业务字段及状态保持不变。

验证中已补齐两种上传响应、站点根目录图片引用以及内嵌图不进入普通附件列表的真实契约。备注编辑用于原位修复首次发布的图片引用，没有重复追加正文。第一次未知上传记录仍保留，未冒充回滚或自动删除远端孤立文件。

阶段 D/E 按实际需求继续。resolve 当前复用协调模块及记录，尚未扩展 plan-file；上传 album 丢失后的自动接续不支持。普通附件、其他资源写入及批量授权未实现。
