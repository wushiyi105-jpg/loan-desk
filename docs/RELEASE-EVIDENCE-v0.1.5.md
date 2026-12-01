# Loan Desk v0.1.5 发布证据

## 同提交对象

- 代码提交：`103a7a6ee8b2914a0c3720c5605f5e65ca88bbdd`（`v0.1.5: package mypy, settings save refresh evidence and Xiaomi signature`）
- 附注 tag：`v0.1.5`，tag object `bcddcf8d20a90e3a23c391711e222b78e8fd3a6b`，target 为上面的代码提交。
- Release：<https://github.com/wushiyi105-jpg/loan-desk/releases/tag/v0.1.5>，release id `464908456`，已发布、非草稿。

## CI

| 范围 | run | job | 结果 |
| --- | ---: | ---: | --- |
| master 分支 | `46665960707` | `142707839514` | success |
| `v0.1.5` tag | `46666112509` | `142708382709` | success |

master 和 tag 运行的 checkout SHA 均为 `103a7a6ee8b2914a0c3720c5605f5e65ca88bbdd`；步骤 `Package mypy` 在 ruff 后执行 `uv run mypy loan_desk`，随后 pytest、JUnit 计数、Alembic 升级全部 success。

- 分支 CI：<https://github.com/wushiyi105-jpg/loan-desk/actions/runs/46665960707>
- Tag CI：<https://github.com/wushiyi105-jpg/loan-desk/actions/runs/46666112509>

## 本地检查

- `uv run pytest -q --cov=loan_desk`：38 passed，0 failures，0 errors，coverage 80.56%。
- `uv run mypy loan_desk`：20 个源文件，0 问题。
- `uv run ruff check .`：All checks passed。
- `uv sync --locked` 和 `uv run alembic upgrade head` 均通过。
- `pyproject.toml`、`uv.lock`、页脚和 CHANGELOG 均为 `0.1.5`。
- 测试日志保留 SQLite `ResourceWarning: unclosed database` 和 FastAPI/Starlette `httpx` 弃用警告；这些警告不影响本次 38 个测试通过，本轮没有把它们写成已修复。

## UI 证据

4 张 Playwright + Edge 真实视口截图，使用 `LOAN_DESK_SETTINGS=data/settings-v015-evidence.json` 隔离设置文件、`LOAN_DESK_DB` 独立证据库，不把测试称呼写成产品默认：

| 文件 | 视口 | scrollWidth/clientWidth | SHA-256 |
| --- | ---: | --- | --- |
| `assets/shots/loan-desk-v0.1.5-settings-1280.png` | 1280×900 | 1280/1280 | `b18780650bedba3587cb6a64a80491186b3734d7d67aff8edcaed362abf05c55` |
| `assets/shots/loan-desk-v0.1.5-settings-saved-1280.png` | 1280×900 | 1280/1280 | `c41346ad2b709d056cbe46f269c56ae7417598aa8b3da58110589101dd479187` |
| `assets/shots/loan-desk-v0.1.5-settings-refreshed-1280.png` | 1280×900 | 1280/1280 | `df7e59e5fcdddd5ec4f6c72a1960dea2cbfb6df53fee4032cae5f77c73801276` |
| `assets/shots/loan-desk-v0.1.5-settings-saved-390.png` | 390×991 | 390/390 | `9bcf81d21ce6f8d2ad8b2ce66ab64d4f6c5da086705d106656bfb0d58252be1a` |

`assets/evidence/loan-desk-v0.1.5-settings.json` 的 15 项检查全为 true：初始默认值、初始无提示、POST 303 到 `?saved=1`、保存提示可见、保存值正确、刷新无查询串、刷新无提示、刷新值保留、手机保存跳转/提示/称呼/单位；4 张截图均 `scrollWidth <= clientWidth`。

设置页实际文案为「设置已保存；刷新后仍会保留当前称呼和单位。」；初始值为「林师傅 / 件」，保存值为「罗师傅 / 间」，刷新后提示消失但值保留。

## Release 资产

- `loan-desk-v0.1.5-evidence.zip`，asset id `817807413`，201,002 bytes，SHA-256 `aa1733562cc35ec71be608ac6955eff460640aeaabca98773b4c16ad092cede5`。
- 下载地址：<https://github.com/wushiyi105-jpg/loan-desk/releases/download/v0.1.5/loan-desk-v0.1.5-evidence.zip>
- 上传后重新下载复算 SHA-256 与本地一致；包内 16 个条目，包括 4 张截图、UI JSON、`docs/UI-EVIDENCE.md`、`docs/PAGES.md`、pytest XML/日志、覆盖率 XML、ruff/mypy 日志、README、CHANGELOG、pyproject 和 `release-metadata.json`。

## 边界

设置页证据使用隔离设置文件和独立证据库实跑，不是效果图。产品仍是本地单机工具；真实模型 Key 未接真实模型，真实用户/社团数据为种子，扫码是字符串输入而非摄像头，实体扫码枪/打印机/弱网/手机键盘未实测。本版补的是包级 mypy 与设置页保存/刷新证据，不包含多门店账号、门锁、OTA 或支付。
