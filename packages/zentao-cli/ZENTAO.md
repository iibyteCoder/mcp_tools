# 禅道后端与架构说明

## 依赖方向

```text
presentation -> modules (services / models / ports)
                         ^
                    resource adapters

composition -> typed services + platform operations registry
```

`composition.py` 是唯一生产组装入口。业务命令层不解析厂商字段，也不包含分页、导出或 workflow 业务规则。系统诊断负责呈现后端连接和能力事实。

## 深模块与 seam

- `composition.py` 组装类型化服务容器，presentation 通过 `bugs`、`bug_ops`、`bug_creation`、`catalog`、`tasks`、`task_writes`、`efforts`、`effort_edits`、`daily`、`files`、`raw`、`ops` 等具名服务调用业务能力。Bug 与目录的用例和 adapter 分属 `modules/bugs`、`modules/catalog`，不再通过单一应用 Facade 路由所有资源。
- 共享 backend 接口仅包含身份、文件和 raw。业务模块定义自己的 `BugPort`、`CatalogPort`、`TaskPort`、`EffortPort`，新增资源不修改共享 backend 接口。
- `LegacySessionBackend` 和 `RestV1Backend` 管理身份及传输；业务 Legacy/REST 适配器归模块所有，通过窄传输接口调用。测试以受控 HTTP 或业务 port 替代外部禅道。
- `AuthenticationCoordinator` 是唯一认证策略入口；Session vault 只负责文件缓存持久化和 profile 指纹级跨进程锁，业务命令不感知缓存。
- 厂商业务 JSON 只在各模块 adapter 中解释；Bug 的 detail/content 位于 `modules/bugs/adapters/`。领域模型保存稳定投影和明确的 raw 源事实。
- response/error/stream、递归安全外送和原子文件提交各只有一个实现来源；不保留 v1 转换或兼容层。

## 包公共面（`__init__.py`）

- 公共面单位是架构包（与 `tests/test_architecture.py` 的 `_package_node` 一致）：`zentao_cli`（root）、`domain`、`application`、`adapters`、`platform`、`modules.bugs`、`modules.catalog`、`modules.efforts`、`modules.tasks`、`workflows.daily`、`rendering`、`bootstrap`、`presentation` 共 13 个门面。每个门面的 `__init__.py` 只做三件事：模块 docstring、从包内模块 `from .<mod> import ...` 重导出、`__all__`；不写函数、类或其它逻辑。
- `__all__` = 被其他架构包在 `src` 中实际 import 的名字（AST 门禁校验「每个导出名都有跨包消费者」）；root 额外保留 README 架构节公开的 3 个名字 `CommandError`、`CommandResult`、`__version__`。
- `src` 跨架构包 import 只走门面：`from zentao_cli.<arch> import <name>`（同一目标包合并）；包内模块之间可继续深导入/相对导入。顶层单文件模块 `files`、`security`、`version`、`composition` 没有 `__init__`，保持 `from zentao_cli.<module> import ...`。
- 子包是内部实现：`platform.operations`、`modules.bugs.adapters`、`modules.catalog.adapters` 与 `modules` 的 `__init__.py` 只留 docstring；它们的名字由父架构包门面导出（如 `from zentao_cli.platform import OperationRegistry`、`from zentao_cli.modules.bugs import BugGateway`）。
- 门面不得导出与直属子模块/子包同名的名字（遮蔽）：`presentation` 只导出 `main`（`cli` 命令组归 `zentao_cli.presentation.cli`）；`adapters.probe` 模块改名为 `probing.py`，门面导出函数 `probe`。
- `tests/` 是白盒豁免：可以直接 deep import 内部模块（如 `from zentao_cli.presentation.cli import cli`、`from zentao_cli.adapters.probing import probe`）；`from zentao_cli.presentation import cli` 不再是命令组。
- 规则由 `tests/test_architecture.py` 的 6 条 AST 门禁锁定：跨包 import 必须走门面、门面导出名必须被跨包消费、门面不遮蔽子模块、内部 init 仅 docstring、门面 init 只 re-export、跨包用名必须在目标门面 `__all__` 中。

## Legacy 12.4.2 路由

- 冷认证：`api-getsessionid.json` + `user-login.json` + 只读 `my-profile.json` 验证
- Session 复用：从用户目录文件缓存恢复后只读请求 `my-profile.json` 验证；失败时清除缓存并最多冷认证一次
- 身份：`my-profile.json`
- 项目/产品：`project-all.json` / `product-all.json`
- 项目/产品版本：`project-build-{id}.json` / `build-browse-{id}-all-all.json`
- 指派 Bug：`my-bug-assignedTo-*.json`
- 项目/产品 Bug：`project-bug-*.json` / `bug-browse-*.json`
- 详情：`bug-view-{id}.json`
- 文件：`file-read-{id}.{ext}`
- 指派 Bug：`POST bug-assignTo-{id}.json`（仅 `assignedTo`）
- 解决：`POST bug-resolve-{id}.json`
- 创建表单选项：`bug-ajaxGetBugFieldOptions-{product_id}-{project_id}.json`
- 可指派账号：`bug-ajaxLoadAssignedTo-{project_id}.json`（有项目）或 `bug-ajaxLoadProjectTeamMembers-{product_id}.json`（无项目），返回 HTML `<select>`
- 创建页与提交：`bug-create-{product_id}-{branch}-{module_id}-{project_id}.html`；GET 读取表单，POST 回同一页面

解决 POST 只允许：`resolution`、`resolvedBuild`、`duplicateBug`、`assignedTo`、`comment`。没有通用写 Raw、通用 POST、批量解决或绕过授权的入口。

2.2 增加三个精确映射：仅备注 `bug-edit-{id}-true.json`（comment/uid）、编辑本人备注 `action-editComment-{actionId}.json`（lastComment/uid）、编辑器图片 `file-ajaxUpload-{uid}.json`（imgFile）。HTML 和站点根路径只由 Legacy adapter 生成。不能直接提交 `{id.png}` 占位符，HTML 净化会将它转义；需使用站点根目录下的 file-read 路径，由服务端处理。

上传端点同时接受编辑器 `error:0/url` 和 API `status:success/data` 两种官方响应。文件 ID 经解析后返回，厂商 URL、Session 和 album 标识不外送。备注回读验证实际 img src，alt 文本中的文件引用不能代替可用图片。`getByObject` 排除 extra=editor，因此内嵌证据以目标 action 内图片引用及下载摘要核验。

## 写入能力扩展（3.1）

`platform/operations/` 提供记录存储、显式操作注册、发送前记录和核验调度。Bug 的 `comments.py`、`resolution.py`、`operations.py`、任务的 `write_engine.py` 与工时的 `service.py` 提供业务特有的验证。`OperationStore` 保存带摘要的计划和步骤状态，以进程锁防止同一操作竞争。计划模型归业务模块，`application/capabilities.py` 组合模块离线能力声明，服务器支持与对象权限保持 unknown 直到取得证据。

新模块通过 `OperationRegistry.register(operation, handler)` 接入 `ops apply/verify/resume`，无需修改中央操作分支。处理器实现 apply、verify、resume；尚未提交的计划不能核验为成功，已尝试但结果未知的写入只能回读。旧版操作记录仍可用 `ops show` 查看，但不再核验：缺少当前 `schema_version` 的解决/创建记录，以及旧 `zentao-cli.task-plan/v1` 任务计划，在 verify/resume 时返回 `UNSUPPORTED_RECORD`，需用当前版本重新生成计划。

新增操作应提供类型化意图、前置条件、精确 adapter 方法、后置验证、能力说明和恢复限制；复用协调模块，不能复制认证/回读流程或增加通用可执行 payload。

已实现备注冻结计划、图片摘要、本人的备注编辑及状态保持检查。resolve 接入相同协调模块和记录，要求实际写入后的新 Resolved 历史；已完成目标仍按业务规则判定幂等。v3 使用显式操作注册表分派 apply、verify 与 resume；旧操作记录只读可见但不再核验，未知结果不能盲目重放。通用批量操作和其他生命周期动作不在已实现范围内。

Bug assign 复用通用冻结变更工作流：计划固定服务器范围、当前操作账号、Bug 前置字段和稳定负责人账号；执行只提交 `assignedTo`，回读同时验证目标账号和非目标业务字段保持不变。Legacy 使用 `assignTo` 专用路由，REST v1 明确不可用。

写入结果与失败语义：回读完整匹配才返回 `verified: true`；HTTP 200 外层 `status=success` 但 `data` 内层 `result=fail` 属厂商明确拒绝（例如 12.5.3 `finish` 的 `"本次消耗"不能为0`，零工时因此改以 `currentConsumed=0.0` 提交），抛出 `VendorRejectedError`，journal 状态与提交步骤记为 `rejected`；该次 apply 返回 `API_ERROR`（退出码 4，`details.recovery=plan`、`retry_safe=false`），之后对同一记录的 `ops apply`/`ops verify` 返回 `PRECONDITION_FAILED` 并提示重新生成计划——不调用回读、不自动重发。真超时后按回读认领，回读不匹配记 `WRITE_VERIFICATION_FAILED`，结果未知记 `WRITE_OUTCOME_UNKNOWN`，均不自动重发。

## 创建能力（3.2）

`qa bug options` 只读，`qa bug create` 的计划与执行复用同一 `OperationPipeline`：`BugCreateService` 只声明业务意图、前置条件、单次发送与回读，写一次、记录状态和错误映射由管线统一负责；有图片时 `prepare` 走备注同款 `UploadStepRunner`，不存在第二套上传状态机。

创建表单是唯一权威来源：字段选项端点提供模块、类型、严重度、优先级与版本；可指派账号来自人员 `select`（HTML）；`openedBuild` 只认创建页表单。类型集合保持开放，服务端返回的 `suggest` 等值不会被本地枚举拒绝；人员端点失败降级为 `assignee_evidence=unavailable`，创建页不可读时依次降级为 `field-options` 或 `unvalidated`，都不阻断创建。

计划 schema 为 `zentao-cli.bug-create-plan/v1`，冻结白名单载荷（`status=active`，有图片时补 `uid` 与 `files[]`，不发送 `os/browser/story/task`）、`before_max_bug_id`、`existing_bugs` 同标题候选、指派证据和图片 SHA-256。执行前是客户端前置幂等闸门：按产品最近 Bug 列表（有界扫描最近 50 条）做标题归一化精确匹配（含已关闭/已解决），命中同名时**不上传附件、不发 POST**，返回 `outcome=duplicate_existing`、既有 `bug_id`、`matched=["title"]`、`existing=true`；计划后才出现的同标题 Bug 同样在执行时被拦。无法确认列表（读取失败且重试一次仍失败）时返回 `PRECONDITION_FAILED` 且不创建，认证失败仍按认证错误上报。回读结论为 `created`、`duplicate_existing`、`unknown`（命令以稳定错误失败）；POST 超时后仅在「标题相同 + 打开者是计划账号 + ID 大于冻结边界」恰好 1 条时认领，否则返回 `WRITE_OUTCOME_UNKNOWN` 且绝不重发。

图片仅 PNG、单张 ≤ 10 MiB、最多 10 张；先逐张上传再提交同一表单，上传失败返回 `OPERATION_NOT_SUBMITTED` 且不创建；回读同时校验附件 ID 与步骤内 `file-read-{id}.png` 引用。

旧版操作记录不再核验：`ops verify`/`ops resume` 对缺少当前 `schema_version` 的解决记录返回 `UNSUPPORTED_RECORD`，创建计划只由 `zentao-cli.bug-create-plan/v1` 生成并核验；未知结果一律先只读核验，不重放。

能力目录新增 `bug.options` 与 `bug.create`：仅 Legacy，`verification` 为 `controlled-tests`，`server_support` 与 `permission` 保持 unknown，直到取得证据。未实现：批量创建、`edit/close/activate` 等生命周期写入、REST 写、非 PNG 附件与通用 POST。

## 读取与并发

- 网络统一使用 `httpx.AsyncClient`。
- 单范围按页异步迭代；多范围使用生产者、有限队列和背压。
- 批量详情和附件使用 `TaskGroup` 与 `Semaphore`。
- 普通本地文件继续同步流式写入，不用线程池伪装异步。
- 所有本地提交经 `zentao_cli/files.py` 的短退避原子替换（含流式写入的 `.part` 提交）；导出事务保留交接前已有的 Windows 占用重试语义。

## 机器输出

- 普通结果：`zentao-cli.response/v2`
- 流式结果：`zentao-cli.stream/v2`，记录类型为 `item|summary|error`
- 预期错误：稳定 `code/message/retryable/details`
- 厂商原始事实：只允许嵌套在 `data.vendor`，含义是“未领域建模但已安全净化”
- JSON、JSONL、人类输出、错误和 v7 证据包统一递归清理密码/Hash、Session、Token、Cookie、Authorization、Secret 和 URL 查询秘密
- `ok:false` 必须由 console entrypoint 传播为非零退出码

人类输出按目录、Bug 清单、Bug 视图、导出和解决分别渲染，不使用递归通用字典表格。

## Bug 解决状态机

`inspect` 只返回当前事实、结构化 Build 候选和 backend capability。`plan` 把 Build ID 或唯一完整显示名规范化为最终 ID，再校验 resolution、duplicate、状态和权限，产生确定性计划但不写入。`ops apply --plan-file` 核对冻结计划的服务器、账号、目标和前置条件后执行；`--execute` 是生成同一计划并立即执行的便捷入口。

写入路径：

```text
GET before
  -> validate and deterministic plan
  -> frozen scope and precondition validation
  -> one whitelisted POST
  -> GET after
  -> verify status/resolution/build/assignee/Resolved history
```

若 POST 超时，先 GET 判断是否已生效；不得自动重发。相同目标已解决返回幂等结果，closed 或不同解决事实返回冲突。只有完整回读匹配才返回 `verified: true`。

## 能力矩阵

| Capability | Legacy 12.4.2 | REST v1 |
|---|---:|---:|
| identity | yes | yes |
| catalog | yes | yes |
| build_catalog | yes | yes |
| bug_read | yes | yes（mine 范围受限） |
| file_read | yes | yes |
| bug_workflow | yes | no |
| raw_read | yes | yes |

`system server probe` 和 `system doctor` 显式返回该矩阵。REST v1 未实现的 workflow 以 `CAPABILITY_UNAVAILABLE` 失败，不能静默降级。`system capability list|show` 另行给出操作级能力：`bug.list`/`bug.show`/`bug.export` 在 Legacy 与 REST v1 都声明可用；`bug.options`、`bug.create`、`bug.assign`、`bug.resolve`、`bug.comment`、`bug.comment.edit` 仅 Legacy。

## 安全边界

- 密码只从 Keyring 或 `ZENTAO_PASSWORD` 取得。
- Legacy Session 只存入用户目录下的 `sessions/*.json` 文件缓存（不写 Keyring），最长 8 小时，按规范化服务器、账号和后端的不可逆指纹隔离；锁文件名只含指纹。旧 keyring 会话条目不再读取或删除，需重新登录一次。
- 每个进程复用 Session 前必须只读验证身份；Legacy 只读请求明确遇到 Session 失效可刷新并重试一次。写请求绝不自动重放，发送后异常先核验。
- `system auth store` 使旧 Session 失效；`system auth clear` 删除本地密码和 Session，不请求服务端 logout。
- 凭据来源只返回 `environment|keyring|missing|unavailable`；doctor 复用单次认证并报告分阶段耗时。
- 认证状态只返回 `password-login|cached-session`、是否复用和 Session age，不得返回 Session 名、ID 或 Cookie。
- doctor 与 `org user me` 身份只返回 `id/account/display_name`。
- `debug raw get` 拒绝绝对 URL 且只能 GET；默认摘要，JSON Pointer 投影，完整 stdout 有大小限制，文件 UTF-8 原子落盘。
- 未经用户明确批准具体 Bug ID，真实环境不得执行 apply。
- 真实 E2E 只运行 inspect、plan 和只读验证。
- REST v1 尚无真实新版服务验收，必须持续作为已知限制记录。
