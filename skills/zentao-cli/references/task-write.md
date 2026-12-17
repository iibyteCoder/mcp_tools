# 任务写入：字段、动作与回读

`project task edit` 与 `project task finish` 共用同一套冻结计划、单次 POST 与回读核验。命令只是预设；允许字段、载荷与路由由实现里的 `FIELD_SPECS` / `ACTION_SPECS` 声明表决定，未列入的字段不会进入请求。

## 字段表

字段补丁只影响给出的字段，其余保持服务端当前值。`--description-file` 从 UTF-8 文件读取正文；日期使用 `YYYY-MM-DD`；工时是 Decimal 且不得为负。

| CLI 参数 | 厂商表单键 | 类型 | 回读比较 |
|---|---|---|---|
| `--name` | `name` | 文本 | 空白归一后相等 |
| `--description-file` | `desc` | 文本文件 | 空白归一后相等 |
| `--assigned-to` | `assignedTo` | 文本 | 空白归一后相等 |
| `--pri` | `pri` | 整数 1–4 | 精确相等 |
| `--estimate` | `estimate` | Decimal 小时 | Decimal 相等 |
| `--remaining` | `left` | Decimal 小时 | Decimal 相等 |
| `--real-started` | `realStarted` | 日期 | 日期前缀相等 |
| `--deadline` | `deadline` | 日期 | 日期前缀相等 |

## 动作表

| 命令 | operation id | 路由 | 允许字段 | 备注 | 回读期望 |
|---|---|---|---|---|---|
| `project task edit <id>` | `task.edit` | `task-edit-<id>.json` | 上表全部 | 可选，可单独写 | 补丁字段命中；有备注时新增同账号 `edited` 历史且原文一致 |
| `project task finish <id>` | `task.finish` | `task-finish-<id>.json` | 仅 `--assigned-to` | 必填 | `status=done`、`finishedDate` 命中、`consumed`=写前值+`--consumed-hours`、`left=0`、新增 `finished` 历史且原文一致 |

- `edit` 的载荷是发送前重读的整张任务表单叠加补丁与备注；`wait` 任务在已消耗工时>0 且剩余>0 时服务端联转为 `doing`，回读按派生状态校验。
- `finish` 的载荷只含 `assignedTo`、`consumed`、`status=done`、`finishedDate`、`currentConsumed` 与 `comment`；完成日期默认当天。
- `consumed` 是**求和后的总值**：服务端只认它。禅道完成页的 `currentConsumed` 只是 UI 输入，页面 JS 会在提交前把 `consumed` 改写为 `base + currentConsumed`。3.3.1 起 CLI 直接提交 `consumed=base+N`（N=`--consumed-hours`，默认 0）；`currentConsumed` 在 N>0 时为 `N`，N=0 时为 `"0.0"`（12.5.3 拒绝 `"0"` 与省略），完成后 `left=0`。
- `finish` 不生成工时（effort）记录，只改任务的 `consumed`/`left`/`status`；需要 effort 行时用 `work effort add`。用法 A（只 finish）：`--consumed-hours N` → `consumed=base+N`，无 effort 行；用法 B（要 effort）：先 `work effort add --hours N --remaining 0`，再 `finish --consumed-hours 0`，避免重复计数。真机观测：任务 `done` 后补 effort 会刷新 `finishedDate`，所以 effort 先行、finish 收尾；若 effort add 已使任务进入 `done`，finish 按幂等返回 `already_satisfied`（零 POST），属预期结果。
- `finish` 是终态写入：任务变 `done` 后只能在禅道侧重新激活，CLI 不提供回滚。状态不由字段补丁修改，命令不提供 `--status`。

## 错误码与结果

| 错误码 | 触发条件 |
|---|---|
| `TASK_WRITE_UNSUPPORTED` | 目标不是单人根任务，或状态不在 `wait/doing/pause` |
| `FIELD_NOT_ALLOWED` | 动作不接受该补丁字段（命令面已按动作裁剪选项，正常调用不会触发） |
| `COMMENT_REQUIRED` | finish 缺少完成备注 |
| `EMPTY_EDIT` | edit 既没有字段也没有备注 |
| `PRECONDITION_FAILED` | 计划后目标快照发生变化 |
| `WRITE_VERIFICATION_FAILED` | POST 已发出，但回读未证明全部期望生效（字段/状态/历史备注不符） |
| `WRITE_OUTCOME_UNKNOWN` | 写入已尝试但回读失败，含超时/5xx 后仍无法证明目标态 |
| `API_ERROR` | 厂商在 HTTP 200 内层明确拒绝写入（`result=fail`，如 12.5.3 的 `"本次消耗"不能为0`）；journal 记 `rejected`，不重发；之后对同一记录 `ops apply`/`ops verify` 返回 `PRECONDITION_FAILED` |

结果 `outcome` 只有 `finished`、`edited`、`already_satisfied`。计划阶段目标态已满足（已 `done`，或字段已等于目标且无新备注）即 `already_satisfied` 且零 POST；同一计划重复 apply 只做回读核验，不再发送写请求。计划 schema 为 `zentao-cli.task-write/v1`；旧 `zentao-cli.task-plan/v1` 记录不再核验：`ops verify`/`ops resume` 返回 `UNSUPPORTED_RECORD`，需重新生成计划。POST 超时或 5xx 时先回读：证明生效则返回结果并带 `recovered_after_transport_error=true`，否则 `WRITE_OUTCOME_UNKNOWN`，均不重发。

- `WRITE_VERIFICATION_FAILED` 表示**部分生效**：写入请求已经发出，只是回读未能证明全部目标态，不是“没写”。禁止重发同一计划；先用 `project task show` 或 `ops show` 只读确认实际生效范围，再用新的、独立授权的动作补齐差异（例如补工时用 `work effort add`），并在报告中写明已发生与未证明的部分。

## 示例

```powershell
# 用法 A：只 finish（consumed=base+N，不生成 effort 行）；备注必填
zentao-cli --profile company --json project task finish 54084 `
  --comment-file done.md --finished-date 2026-12-16 --consumed-hours 2 `
  --plan-out finish-plan.json
zentao-cli --profile company --json ops apply --plan-file finish-plan.json

# 用法 B：需要 effort 行时先补工时，再以 0 新增消耗完成，避免重复计数
zentao-cli --profile company --json work effort add --task-id 54084 `
  --date 2026-12-16 --hours 2 --remaining 0 --content "完成实现与自测" `
  --plan-out effort-plan.json
zentao-cli --profile company --json ops apply --plan-file effort-plan.json
zentao-cli --profile company --json project task finish 54084 `
  --comment-file done.md --finished-date 2026-12-16 --consumed-hours 0 `
  --plan-out finish-plan.json
zentao-cli --profile company --json ops apply --plan-file finish-plan.json

# 只写独立备注
zentao-cli --profile company --json project task edit 54084 --comment "已核对任务范围" `
  --plan-out edit-plan.json

# 字段补丁
zentao-cli --profile company --json project task edit 54084 `
  --assigned-to account --pri 2 --estimate 12 --remaining 8 --plan-out patch-plan.json
```

apply 前核对计划里的目标、备注原文与载荷；`--execute` 等价于生成同一计划后立即 apply。
