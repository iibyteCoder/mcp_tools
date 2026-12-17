# 禅道 CLI 本地产物

共同底线：`.zentao` 为 worktree 本地根；CLI 只拥有导出/下载/命令文件方法，不接管业务事实和批次状态。

- Bug 原始导出沿用 `.zentao/bugs/<id>/`。CLI 只保留六个根文件名：README.md、description.md、timeline.md、metadata.json、raw.json、manifest.json；附件只有旧 manifest 登记的具体路径可由成功下载刷新。其余资产由调用方拥有，overwrite 必须保留任意命名的计划（如 resolve-actual-fix-plan.json）、current-fact、嵌套 evidence、未知文件与空目录。保留文件名出现目录、附件与未登记资产撞名、旧清单损坏或存在链接时停止刷新，不绕过冲突。
- 非单 Bug 查询、raw 输出、日报和临时 CLI 输入使用 `.zentao/tasks/<task-id>/work/`、`runs/<run-id>/`，文件名表达查询或报告用途。附件保持 CLI 导出布局；独立 file download 使用任务运行目录并记录 file ID。
- 命令示例中的 task-id/run-id 必须替换为当前身份，先建立父目录再执行，不把尖括号占位符作为实际路径；本规则不假设 CLI 自动创建所有父目录。
- 一个 Bug 的冻结写计划继续留在该 Bug 目录；批次冻结计划与 manifest 放在批次任务目录（如 `.zentao/tasks/<task-id>/`），不再另建一份 CLI 计划。
- 新查询/日报使用新运行目录；Bug 导出刷新仅限 CLI 支持的 overwrite 行为。交还真实路径、profile/来源、导出版本与失败项，业务任务记录是否接受这些事实。
- attachments=none 不下载且保留现存附件；all 只替换本次下载成功且归属明确的附件，不删除失败或历史附件。manifest 的 retained=true 是历史本地资料标记，不代表本次回读；结果附件计数仅表示本次成功下载。
- CLI 沿用输出根目录下 `.<id>.<uuid>.part` 暂存、`.<id>.<uuid>.backup` 备份与失败/取消回滚；下载完成后合并现有资料。中断后存在备份时保留现场并停止后续导出，先核对恢复，不自动搬动或删除历史资产。暂存和备份有恢复依赖时不能当作缓存清理。
- 密码仍只存系统 Keyring、不落盘；Session 由 CLI 缓存在 `system profile path` 的 `config.toml` 同目录 `sessions/<指纹>.json`（POSIX 0600、Windows 依赖用户目录 ACL、写入前清理过期项、删除即强制重登），属 CLI 自有运行态缓存、不是可提交产物；仍不得自行导出浏览器登录状态或手写 Session 文件。下载与原始输出按现有净化协议，不假设附件内容已脱敏。
- 清理只针对本次拥有且已解除业务引用/恢复需求的文件；CLI 不因刷新成功就宣布 Bug 证据可删，不自动删除历史 raw、附件或冻结计划。
- `/.zentao/` 保持忽略；CLI 原始导出与业务证据均不提交。需要复用的工具代码提炼到正式工具目录。
