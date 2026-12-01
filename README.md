# Loan Desk · 共享设备借还台

[![test](https://github.com/wushiyi105-jpg/loan-desk/actions/workflows/test.yml/badge.svg)](https://github.com/wushiyi105-jpg/loan-desk/actions/workflows/test.yml)

同一台设备，同一时段不能借给两个人；归还时，配件要一件一件点清。

Loan Desk 把共享工具库的一天放在一张台单上：设备档案 → 预约空档 → 交接签收 → 归还配件核对 → 缺件复核 → 一页借还单。它不是通用表单，也不是「采购单对账」，而是社团、教研室、门店后勤每天真的会用到的一张借还台。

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

本机 v0.1.5 补件实跑：`38 passed`，行覆盖率 80.56%（本次证据 `assets/evidence/loan-desk-v0.1.5-coverage.xml`）；包级 `uv run mypy loan_desk` 20 个源文件 0 问题，ruff 通过。CI 在 Python 3.12 上执行 `uv sync --locked`、ruff、`Package mypy`、pytest、JUnit 计数与 Alembic 升级；同提交证据见 `assets/evidence/`。

v0.1.5 只补工程与设置页证据：`LOAN_DESK_SETTINGS` 隔离设置文件，设置页保存 303 到 `?saved=1`，刷新后提示消失但称呼/单位保留；设备借还业务、数据库迁移和导出格式未变。v0.1.3 的 19 张 1440/390 截图、A4 PDF、MP4/GIF 和 4 份真实导出继续有效。

技术栈：FastAPI + Jinja + SQLite + SQLAlchemy + Alembic + Pydantic + Typer，Python ≥3.10。分层为 `domain/`（纯规则）、`app/`（用例）、`ports/`（契约）、`adapters/`（SQLite / 模型 API）、`iface/`（Web / CLI / 配置）。Web、CLI、测试、导出共用 `domain/desk.py` 的计算。

## 真实产物与证据

- `examples/sample-receipt.csv`、`sample-receipt.md`、`sample-queue.csv`、`sample-assets.csv`：从实际运行台单导出。
- `assets/shots/v0.1.3/loan-desk-receipt-A4.pdf`：浏览器打印的 A4 一页借还单（pypdf 校验 1 页，含缺件行）。
- `assets/shots/v0.1.3/ui-evidence.json`：19 张 1440 / 390 截图、接口状态、0 控制台错误、0 横向溢出、0 破图。
- `assets/shots/v0.1.3/loan-desk-demo.mp4` / `.gif`：Playwright + Edge 真录屏，从落地页到样例台单、设备冲突、缺件归还单。
- `assets/evidence/v0.1.3/`：测试输出、覆盖率摘要、PDF 校验、证据清单与 sha256。

![借还台桌面](assets/shots/v0.1.3/loan-desk-desk-1440.png)

![借出详情桌面](assets/shots/v0.1.3/loan-desk-loan-pending-1440.png)

![借还台手机](assets/shots/v0.1.3/loan-desk-desk-390.png)

## 已知边界（不写成已完成）

- **AI 助手未用真实 Key 连真实模型。** 目前只有模拟响应的离线测试；截图展示的是未配置 / 模拟草稿路径，不宣称模型已连通。
- **扫码定位是编号输入 / 扫码枪字符串，不是摄像头扫码；实体扫码枪未实测。**
- 设备图是本地 SVG 示意图，不是客户设备照片；样例是本地种子数据，不是真实社团 / 门店的借还记录。
- 未做真实用户试用、弱网、手机键盘展开、打印店实体打印机、并发多进程压力测试。
- 本地单机版，无登录与多人权限；数据存本机 SQLite，模型 Key 仅本机加密保存。
- v0.1.1 的 CSV 记录导入仍保留兼容入口，但旧记录页是按旧 `result.sections` 渲染，不等同于新台单详情。

## 作者

小米 · GitHub [@wushiyi105-jpg](https://github.com/wushiyi105-jpg) · 17612850106

v0.1.5 补包级 mypy CI 与设置页保存/刷新证据；v0.1.4 修正署名、联系方式和版本元数据，业务逻辑与 v0.1.3 相同，原有截图继续作为界面证据。

MIT License.
