# Loan Desk · 共享设备借还台

[![test](https://github.com/wushiyi105-jpg/loan-desk/actions/workflows/test.yml/badge.svg)](https://github.com/wushiyi105-jpg/loan-desk/actions/workflows/test.yml)

同一台设备，同一时段不能借给两个人；归还时，配件要一件一件点清。

Loan Desk 把共享工具库的一天放在一张台单上：设备档案 → 预约空档 → 交接签收 → 归还配件核对 → 缺件复核 → 一页借还单。它不是通用表单，也不是「采购单对账」，而是社团、教研室、门店后勤每天真的会用到的一张借还台。

## v0.1.6 能完成的一条真流程

在 v0.1.5 的借还台之上，v0.1.6 增加四项 AI 借还复核能力：

1. **规划**：从 `desk_context` 开始，按逾期、缺件、预约冲突和待交接的反馈选择 `attention_loans`、`loan_context`、`handover_basis`，最多 5 步，结束必须有 `finish`。
2. **判断**：输出风险等级、问题类型、理由、可核对引用和待核实。有逾期、缺件待核对或预约冲突时，领域层强制至少 `high`，不能把未清台说成已清台。
3. **解释**：先列出设备数、待交接、逾期、待核对、冲突的领域层事实，再说明受影响的借出和设备；模型不能改数字。
4. **生成**：生成可编辑的「交接班备忘录」，保存时带 `expected_revision`；旧页面保存 409，保留本次输入并回填当前 revision；支持 Markdown 导出，记录 `kind=loan-desk-review`。

复核页在今日台单右上角「AI 复核今日借还」，先展示发送范围确认。不会发送借用人姓名、联系方式、用途、备注原文、照片、模型 Key 或设置文件；也不会自动借出、归还或关闭缺件。

## v0.1.5 能完成的一条真流程

样例台单直接内置 6 台设备、每台 3 件配件、8 条预约、4 笔借出记录，打开即可跑：

1. **待交接队列**：09:00–14:00 的新媒体社 / 学生会两组预约在 A-101 投影仪上重叠；A-102 相机 10:00–16:00 等交接。
2. **异常可见**：A-103 三脚架 13:40 已逾期；A-104 录音笔归还时缺 USB 线，保留「待核对」；A-105 平板 17:00 应还。
3. **交接签收**：先取消重叠的 RSV-001，再按 RSV-002 交接 A-101；借出时会冻结配件清单，并生成带时间的交接检查记录。
4. **归还核对**：按配件逐项填实际归还数量；少于应还数量进入「待核对」，不把缺件直接写成完成。
5. **缺件复核**：选「已找回」或「确认遗失」，关闭记录并保留原缺件与复核记录。
6. **一页借还单**：`/receipt` 可直接打印 / 存 PDF；同状态可导出 CSV、Markdown、队列 CSV、设备 CSV，内容与页面共用同一份计算结果。

样例计算时间固定为 `2026-11-30 13:40 +08:00`，初始指标为：待交接 2、借用中 2、逾期 1、待核对 1、预约冲突 1，13:40 可用 1 台。实际数字由 `build_report()` 计算，页面和导出不各写一套。

## 跑起来

```powershell
uv sync --locked
uv run python -m loan_desk demo
uv run python -m loan_desk web --port 8000
```

打开 `http://127.0.0.1:8000`。数据库默认 `data/loan-desk.db`，可用环境变量 `LOAN_DESK_DB` 覆盖；设置默认 `data/settings.json`，可用 `LOAN_DESK_SETTINGS` 指向隔离文件；模型 Key 只在设置文件的 Fernet 密文字段中保存。

## 页面

| 页面 | 路径 | 用途 |
| --- | --- | --- |
| 公开落地页 | `/` | 产品说明、真实样例指标、开始入口 |
| 借还台工作台 | `/app` | 建样例 / 空白台单、最近台单、当日概览 |
| 今日台单 | `/app/desks/{id}` | 待交接与待归还队列、设备卡、冲突与缺件侧栏 |
| 我的借还 | `/app/desks/{id}/my` | 按姓名筛选自己的借出、应还和缺件 |
| 设备目录 | `/app/desks/{id}/assets` | 搜索、状态筛选、时段空档查询、设备与预约登记 |
| 设备详情 | `/app/desks/{id}/assets/{asset_id}` | 配件清单、当前 / 下一预约、预约与交接动作 |
| 借出详情 | `/app/desks/{id}/loans/{loan_id}` | 配件点清结果、归还、缺件复核、检查记录 |
| 一页借还单 | `/app/desks/{id}/receipt` | 打印 / 存 PDF；CSV / Markdown 同页导出 |
| 借用历史 | `/app/desks/{id}/history` | 已归还记录 |
| AI 复核确认 | `/app/desks/{id}/review` | 展示会发送 / 不会发送范围，确认后开始只读复核 |
| AI 复核结果 | `/app/reviews/{id}` | 风险判断、解释、工具轨迹、可编辑交接班备忘录 |
| 复核 Markdown | `/app/reviews/{id}.md` | 导出已编辑的交接班备忘录 |
| 台单与旧记录 | `/app/records` | 台单列表；v0.1.1 CSV 记录兼容入口 |
| AI 助手 | `/app/assistant` | 从原文提预约字段候选，标「待确认」，回填预约表单 |
| 模型设置 | `/app/settings/ai` | OpenAI 兼容 Base URL / 模型 / Key，保存与测试分离 |
| 本机设置 | `/app/settings` | 显示名、默认单位 |
| 帮助 | `/help` | 数据位置、异常恢复、已知边界 |

## 领域规则（真有测试的）

- 预约结束必须晚于开始；新预约与同设备已确认预约重叠时拒绝。
- 同一设备已有 `out/pending` 借出时不能再次借出；并发请求在 SQLite `BEGIN IMMEDIATE` 锁内由领域规则拒绝，而不是只靠 revision。
- 带预约交接时，预约必须属于同一设备、状态为 `confirmed`、当前时间不晚于预约结束，且借出时段不越过预约结束；有其他重叠预约时拒绝。
- 无预约交接会检查借出–应还时段是否撞上已确认预约。
- 归还数量 0..应还数量；数量不足置 `pending` 并生成 `missing`；全部齐套置 `returned`。
- `pending` 只能通过 `found` / `lost` 复核关闭；`lost` 仍保留缺件记录。
- 预约冲突必须通过取消其中一条解决；冲突设备显示「预约冲突」，不给出直接交接按钮。
- 旧 v0.1.1 数据库没有 `alembic_version` 时，`0001_init` 用 `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS` 兼容；`init_db()` 统一走 Alembic `upgrade head`。

## 测试与工程

```powershell
uv run ruff check .
uv run pytest --cov=loan_desk --cov-report=term-missing
uv run alembic upgrade head
```

本机 v0.1.6 实跑：`43 passed`，0 failures / 0 errors / 0 skipped，JUnit 20.255s；行覆盖率 78.27%（1,527 / 1,951，证据 `assets/evidence/loan-desk-v0.1.6-coverage.xml`）；包级 `uv run mypy loan_desk` 21 个源文件 0 问题，ruff 通过。CI 在 Python 3.12 上执行 `uv sync --locked`、ruff、`Package mypy`、pytest、JUnit 计数与 Alembic 升级；同提交证据见 `assets/evidence/`。

v0.1.6 增加 AI 借还复核：发送范围确认、五步以内只读工具轨迹、风险判断下限、领域层事实解释、可编辑交接班备忘录与 409 冲突恢复。v0.1.5 的设置页保存/刷新证据、v0.1.3 的 19 张 1440/390 截图、A4 PDF、MP4/GIF 和 4 份真实导出继续有效。

技术栈：FastAPI + Jinja + SQLite + SQLAlchemy + Alembic + Pydantic + Typer，Python ≥3.10。分层为 `domain/`（纯规则）、`app/`（用例）、`ports/`（契约）、`adapters/`（SQLite / 模型 API）、`iface/`（Web / CLI / 配置）。Web、CLI、测试、导出共用 `domain/desk.py` 的计算。

## 真实产物与证据

- `assets/shots/loan-desk-v0.1.6-review-1280.png`、`loan-desk-v0.1.6-review-390.png`：AI 借还复核桌面与手机。
- `assets/evidence/loan-desk-v0.1.6-review-ui.json`：7 张 1280 / 390 截图、22 项布尔检查、0 横向溢出。
- `assets/evidence/loan-desk-v0.1.6-review.md`：从复核页导出的真实 Markdown，含编辑后的交接班备忘录。
- `assets/evidence/loan-desk-v0.1.6-plan-branches.json`：有问题 5 步、空白台单 2 步的确定性工具分支。
- `examples/sample-receipt.csv`、`sample-receipt.md`、`sample-queue.csv`、`sample-assets.csv`：从实际运行台单导出。
- `assets/shots/v0.1.3/loan-desk-receipt-A4.pdf`：浏览器打印的 A4 一页借还单（pypdf 校验 1 页，含缺件行）。
- `assets/shots/v0.1.3/ui-evidence.json`：19 张 1440 / 390 截图、接口状态、0 控制台错误、0 横向溢出、0 破图。
- `assets/shots/v0.1.3/loan-desk-demo.mp4` / `.gif`：Playwright + Edge 真录屏，从落地页到样例台单、设备冲突、缺件归还单。
- `assets/evidence/v0.1.3/`：测试输出、覆盖率摘要、PDF 校验、证据清单与 sha256。

![AI 借还复核](assets/shots/loan-desk-v0.1.6-review-1280.png)

![借还台桌面](assets/shots/v0.1.3/loan-desk-desk-1440.png)

![借出详情桌面](assets/shots/v0.1.3/loan-desk-loan-pending-1440.png)

![借还台手机](assets/shots/v0.1.3/loan-desk-desk-390.png)

## 已知边界（不写成已完成）

- **AI 字段草稿和借还复核均未用真实 Key 连真实模型。** 本机与截图使用本地 OpenAI 兼容测试桩，测试只证明请求格式、工具反馈、判断下限、保存与 409 路径；不宣称真实模型已连通或输出质量稳定。
- **AI 复核是只读建议，不是自动处置。** 不自动借出、归还、取消预约或关闭缺件；风险判断和备忘录仍需值班人员核对现场。
- **扫码定位是编号输入 / 扫码枪字符串，不是摄像头扫码；实体扫码枪未实测。**
- 设备图是本地 SVG 示意图，不是客户设备照片；样例是本地种子数据，不是真实社团 / 门店的借还记录。
- 未做真实用户试用、弱网、手机键盘展开、打印店实体打印机、并发多进程压力测试。
- 本地单机版，无登录与多人权限；数据存本机 SQLite，模型 Key 仅本机加密保存。
- v0.1.1 的 CSV 记录导入仍保留兼容入口，但旧记录页是按旧 `result.sections` 渲染，不等同于新台单详情。

## 作者

小米 · GitHub [@wushiyi105-jpg](https://github.com/wushiyi105-jpg) · 17612850106

v0.1.6 增加四项 AI 借还复核能力；v0.1.5 补包级 mypy CI 与设置页保存/刷新证据；v0.1.4 修正署名、联系方式和版本元数据，业务逻辑与 v0.1.3 相同，原有截图继续作为界面证据。

MIT License.
