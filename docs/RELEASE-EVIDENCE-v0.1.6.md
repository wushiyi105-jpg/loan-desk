# Loan Desk v0.1.6 发布证据

发布日期：2026-12-02（Asia/Shanghai）
范围：AI 借还复核四项能力、发送范围确认、409 恢复、Markdown 导出。

## 代码与发布

- 代码 / 证据提交：`7e18fcd7344cbcb92a0ff7e2e530c2e4c2e4006b`（`v0.1.6: add AI loan review with read-only tools and handover memo`）。
- 附注 tag：`v0.1.6`，tag object `d8f7ea478d0efa26fb81f541c144625140860fd6`，target 为上面的代码提交。
- Release：<https://github.com/wushiyi105-jpg/loan-desk/releases/tag/v0.1.6>，release id `465737678`，已发布、非草稿、非 prerelease，published_at `2026-12-02T02:36:40Z`。

## CI

| 触发 | run | job | 结果 |
| --- | --- | --- | --- |
| master `7e18fcd` | `46796085229` | `143170414048` | success |
| tag `v0.1.6` | `46796222510` | `143170857490` | success |
| post-release docs `cad063f` | `46796552429` | — | success |

CI 在 Python 3.12 执行 `uv sync --locked`、ruff、`Package mypy`、pytest、JUnit 计数和 Alembic 升级。

## 本机验证

- `43 passed`，0 failures / 0 errors / 0 skipped，JUnit 11.272s。
- 行覆盖率 78.27%，1,527 / 1,951（`assets/evidence/loan-desk-v0.1.6-coverage.xml`）。
- `uv run ruff check .`：All checks passed。
- `uv run mypy loan_desk`：21 个源文件，0 问题。
- `uv lock --check`、`uv sync --locked`、`uv run alembic upgrade head` 通过。

## 工具分支

`assets/evidence/loan-desk-v0.1.6-plan-branches.json`，2,491 bytes，SHA-256 `6efb9ad8926bfe115c3a8367ccbd808f7b64bfae5ada8f136b19a5baed0ff7a3`。

- 有逾期 / 缺件 / 预约冲突：`desk_context → attention_loans → loan_context → handover_basis → finish`，5 步，`finished`，`high`；备忘录含「待处理」。
- 空白台单：`desk_context → finish`，2 步，`finished`，`none`；备忘录不含「待处理」。

## UI

7 张 1280 / 390 Edge 截图，全部 `scrollWidth <= clientWidth`；UI JSON 22 项布尔检查全为 true。详见 `docs/UI-EVIDENCE.md` 与 `assets/evidence/loan-desk-v0.1.6-review-ui.json`。

导出 `assets/evidence/loan-desk-v0.1.6-review.md`，2,903 bytes，SHA-256 `68468b94fd16ae24e62339bdac2b1efc1dc6ce977a37bb6d5bd91bc8f116dd60`，包含 409 恢复后的编辑文本和 `loan:LN-002.missing_items` 引用。

## Release 资产

- `loan-desk-v0.1.6-evidence.zip`，asset id `820286850`，1,287,878 bytes，25 条目，SHA-256 `08d45d713f32dbc7e6add48c3ea6fb8a0da761aa142e3b253c1c523e62c1430c`。
- 下载地址：<https://github.com/wushiyi105-jpg/loan-desk/releases/download/v0.1.6/loan-desk-v0.1.6-evidence.zip>
- `loan-desk-v0.1.6-evidence.zip.sha256`，asset id `820287357`，97 bytes，SHA-256 `a20b0c4d6f37c7a0897b426763bee354ccb8bb21581ac63406dccc2a0172a7b6`。
- 已重新下载发布资产复算：1,287,878 bytes，25 条目，SHA-256 与上传值一致。

## 边界

- 未使用真实模型 Key；本机截图与测试使用 `scripts/local_openai_stub.py` 的 OpenAI 兼容测试桩，不是语言模型。
- AI 复核只读，不自动借出、归还、取消预约或关闭缺件；不验证设备实际位置、配件真实数量、扫码结果、现场照片和借用人身份。
- 未做真实用户试用、弱网、实体打印机、多门店权限和并发压力测试。
