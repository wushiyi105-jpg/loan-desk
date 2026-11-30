# Loan Desk v0.1.3 交付证据

本目录是 `loan-desk` v0.1.3 的本地交付证据索引。对应发布标签为 `v0.1.3`；同提交 CI 结果以 GitHub Actions 该提交的运行记录为准，发布前要求通过。

## 目录

| 文件 | 内容 |
| --- | --- |
| `test-summary.txt` | 本机 ruff / pytest / 覆盖率摘要 |
| `pytest.xml` | 37 个用例的 JUnit 结果 |
| `coverage.xml` | 行覆盖率 1135 / 1418 = 80.04% |
| `pdf-check.txt` | A4 PDF 页数、七列、缺件 USB 行、无 Jinja 方法泄漏 |
| `ui-checks.json` | 19 张截图的横向溢出 / 图片加载 / H1 检查 |
| `ui-evidence.json` | 截图、接口状态、控制台错误、导出记录与边界 |
| `demo-files.txt` | 原始 WebM、MP4、GIF 的时长 / 尺寸 / 编码 |
| `exports/` | 从真实 HTTP 响应保存的 CSV / Markdown 样例 |
| `checksums.sha256` | 本目录与截图 / PDF / 视频的 sha256 |

截图与打印件在 `assets/shots/v0.1.3/`，视图为 1440×980 与 390×844；PDF 为 A4 一页；录屏为 `loan-desk-demo.mp4`（1280×872，19.2s）与 `loan-desk-demo.gif`（720×490，6fps）。

## 本地结果

- `ruff check .`：All checks passed。
- `pytest`：37 collected / 37 passed / 0 failed / 0 errors。
- coverage：80.04%（1135 / 1418 statements；CI 阈值 75%）。
- UI：19 张截图，0 横向溢出、0 破图、0 控制台错误；`/`、台单、设备、借出、借还单均 200，未知台单 404。
- PDF：1 页；表头七列（编号 / 设备 / 状态 / 借用人 / 借出 / 应还 / 配件核对）；含 `USB 线` 缺件行；无 `built-in method` 泄漏。
- 导出：`sample-receipt.csv` 486 B、`sample-receipt.md` 1665 B、`sample-queue.csv` 508 B、`sample-assets.csv` 509 B，均来自实际 HTTP 响应；`LN-001` 导出状态为「已逾期」。

## 复现

```powershell
uv sync --locked
uv run ruff check .
uv run pytest --cov=loan_desk --cov-report=term-missing
uv run python -m loan_desk demo
uv run python -m loan_desk web --port 8000
```

截图重录需本机 Edge + Playwright，并先启动 `python -m loan_desk web --port 8013`，再运行 `python scripts/capture_ui.py`。CI 不依赖浏览器截图。

## 边界（不作为已完成项）

- AI 助手只用 Fake / 模拟响应测试；未用真实 Key 连接真实模型。
- 扫码定位是编号输入 / 扫码枪字符串，不是摄像头扫码；实体扫码枪未实测。
- 未做真实社团 / 门店用户试用、弱网、手机键盘展开、实体打印机、多进程压力测试。
- 设备图为本地 SVG 示意图，不是客户设备照片；样例为本地种子数据。
- 本机 pytest 有 Starlette/httpx 弃用警告和 sqlite ResourceWarning；不影响结果，未在 v0.1.3 清理。
