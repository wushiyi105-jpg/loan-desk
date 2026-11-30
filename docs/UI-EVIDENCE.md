# UI 证据 · v0.1.3

2026-11-30。由 `scripts/capture_ui.py` 驱动 Playwright + Microsoft Edge（headless），对本机 `127.0.0.1:8013` 的真实服务截取；不是效果图，也不是旧版基线。

## 截图

| 文件 | 视口 | 页面 / 状态 |
| --- | --- | --- |
| `assets/shots/v0.1.3/loan-desk-landing-1440.png` | 1440×980 | 落地页，真实样例指标 |
| `assets/shots/v0.1.3/loan-desk-workbench-1440.png` | 1440×980 | 工作台首用空态 |
| `assets/shots/v0.1.3/loan-desk-assistant-1440.png` | 1440×980 | AI 助手未配置态 |
| `assets/shots/v0.1.3/loan-desk-desk-1440.png` | 1440×980 | 样例台单：队列、设备卡、冲突 / 缺件侧栏 |
| `assets/shots/v0.1.3/loan-desk-assets-1440.png` | 1440×980 | 设备目录；A-102 当前预约显示 |
| `assets/shots/v0.1.3/loan-desk-availability-1440.png` | 1440×980 | 12:30–13:30 空档查询，6 台逐台原因 |
| `assets/shots/v0.1.3/loan-desk-asset-conflict-1440.png` | 1440×980 | A-101 预约冲突：禁止交接、两条预约可取消 |
| `assets/shots/v0.1.3/loan-desk-loan-pending-1440.png` | 1440×980 | LN-002 缺 USB 线：配件表 + 缺件复核 |
| `assets/shots/v0.1.3/loan-desk-receipt-1440.png` | 1440×980 | 一页借还单桌面预览 |
| `assets/shots/v0.1.3/loan-desk-my-1440.png` | 1440×980 | 我的借还，按“摄影社”筛选 |
| `assets/shots/v0.1.3/loan-desk-landing-390.png` | 390×844 | 落地页手机 |
| `assets/shots/v0.1.3/loan-desk-desk-390.png` | 390×844 | 今日台单手机：指标 2 列、队列、设备卡 |
| `assets/shots/v0.1.3/loan-desk-assets-390.png` | 390×844 | 设备目录手机：设备 / 状态两列 |
| `assets/shots/v0.1.3/loan-desk-asset-390.png` | 390×844 | A-101 冲突设备详情手机 |
| `assets/shots/v0.1.3/loan-desk-loan-390.png` | 390×844 | 缺件借出详情手机 |
| `assets/shots/v0.1.3/loan-desk-receipt-390.png` | 390×844 | 一页借还单手机摘要 |
| `assets/shots/v0.1.3/loan-desk-settings-390.png` | 390×844 | 模型设置手机 |
| `assets/shots/v0.1.3/loan-desk-assistant-390.png` | 390×844 | AI 助手手机 |
| `assets/shots/v0.1.3/loan-desk-404-390.png` | 390×844 | 404 异常页 |

打印产物：`assets/shots/v0.1.3/loan-desk-receipt-A4.pdf`（浏览器 `page.pdf()`，A4，1 页，表头含编号 / 设备 / 状态 / 借用人 / 借出 / 应还 / 配件核对七列，含缺件 USB 行；pypdf 校验通过）。

录屏：`loan-desk-demo.mp4` / `loan-desk-demo.gif`，从落地页点击进入工作台、建样例台单、打开设备目录、看冲突详情、看缺件借出详情与一页借还单。

## 自动检查结果

来自 `assets/shots/v0.1.3/ui-evidence.json`：

- 19 张截图；`horizontal_overflow_px <= 1`，0 张横向溢出。
- 0 个破图（页面内所有 `/static/devices/*.svg` 均加载）。
- 0 个控制台错误。
- 页面接口：`/` 200、`/app/desks/{id}` 200、设备详情 200、借出详情 200、借还单 200、不存在的台单 404。
- 首轮截图还抓到 3 个真实 UI 缺陷并修复：冲突设备状态误显示为“已预约”；缺件 `items` 被 Jinja 解析成字典方法；设置 / 助手页缺 `shell` 导致手机横向溢出。修复后重截。

## 未覆盖

- 真实用户、真实社团 / 门店数据、弱网、手机键盘展开、摄像头扫码、实体扫码枪、实体打印机未实测。
- 设备图是本地 SVG 示意图，不是客户照片。
- AI 助手截图是未配置态；草稿回填由离线测试覆盖。没有真实模型 Key 时，不宣称模型已连通。
