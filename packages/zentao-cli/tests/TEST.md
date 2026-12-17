# 测试与门禁

现行契约以代码与 [README.md](../README.md) 为准。历史版本（≤3.2）的测试计划与验收原文已移除；需要追溯时可用 `git show f16be55:packages/zentao-cli/tests/TEST.md` 查看清理前的版本。

## 当前门禁（2026-12-17，3.3.1）

```powershell
# 仓库根（uv sync 只在仓库根执行；dev 依赖组只在根 pyproject.toml）
uv lock --check
uv run ruff check packages/zentao-cli/src packages/zentao-cli/tests
uv run python -m mypy --config-file packages/zentao-cli/pyproject.toml packages/zentao-cli/src
uv run python -m pytest tests -q

# 在 packages/zentao-cli 内执行
uv run python -m pytest -q -m "not live"
uv run python -m pytest -q tests/test_architecture.py
```

最近一次全量实测（2026-12-17，3.3.1，HEAD `f16be55`；随后仅文档清理，源码与测试逻辑未变）：

| 门 | 结果 |
| --- | --- |
| `uv lock --check` | exit 0；`uv.lock` 无 diff |
| ruff | `All checks passed!` |
| mypy（包级配置，`python_version=3.11`） | `Success: no issues found in 145 source files` |
| 仓库根 `pytest tests -q` | `6 passed` |
| 包内 `pytest -q -m "not live"` | `525 passed, 7 deselected` |
| 包内 `pytest -q tests/test_architecture.py` | `26 passed`（含 6 条统一导出 AST 门禁） |

- 裸 `uv run python -m pytest -q` 在仓库根会跨包收集撞同名测试；根测试必须用 `pytest tests -q`。
- `ruff format --check` 与 `uv build` 不在门禁内。
- 真实写回归只走 `--profile local`（127.0.0.1:8090，禅道 12.5.3）：`task edit`、`work effort add`、`task finish` 各一次 plan→apply→回读 PASS；`task finish` 默认 0 工时与 `--consumed-hours 1` 两条回读 verified；`company` 未发起写请求。
- 真实只读 E2E 从 `ZENTAO_E2E_BASE_URL`、`ZENTAO_E2E_ACCOUNT`、`ZENTAO_E2E_PASSWORD` 取得临时凭据；套件不调用 `ops apply`、`ops resume` 或 `--execute`。

## 近期验收摘要（历史全文见 git 历史）

- 3.2 Bug 创建能力（2026-12-15，3.2.0 时点）：新增 60 项覆盖（表单选项、零写计划、幂等闸门、三态回读、图片校验）；company 实测创建 Bug 74501，客户端前置幂等闸门上线后同标题再次提交返回 `duplicate_existing`（`bug_id=74502`）且零上传零 POST；两条测试 Bug 已按 `bydesign` 解决清理。
- 3.1 模块化 CLI（2026-09-22，3.1.0 时点）：228 passed / 7 deselected；strict mypy 119 个源文件。
- 2.2 写入扩展（2026-09-04，2.2.0 时点）：134 passed / 7 deselected；备注、图片与本人备注编辑真实交付（Bug 63409，action 743431，图片 309359/309360/309361，下载 SHA-256 与本地截图一致）。
