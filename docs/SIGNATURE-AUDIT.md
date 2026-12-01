# 署名路径与摘要 · Loan Desk v0.1.4

映射来源：`D:\agent-portfolio\signature-map.md`。
本仓署名：小米 / Xiaomi，手机号 `17612850106`，GitHub `@wushiyi105-jpg`。

| 路径 | 处理 | SHA-256 |
|---|---|---|
| `README.md` | 作者块改为小米 / 17612850106；补丁说明 | `0620c176bdfb5631fe61904acd3fa47c27b00f05a9c3aa640812142c719c464a` |
| `templates/help.html` | 作者与联系区改为小米 / 17612850106 | `f67fc1ac1644f4f30ee1f05ebbca6e3433664d2b20d93b9ccb76925925e115f5` |
| `templates/base.html` | 页脚作者和小版本号改为 v0.1.4 | `ec8fd97ebd264330c885b8663a1e663c91ee57fcf61d11866e1cd55a830275ba` |
| `pyproject.toml` | 版本 0.1.4；authors 改为小米，email 不塞手机号 | `30f634a05e0e4f46671e19791d413af6935745731028039d9d22a44e31f8103d` |
| `uv.lock` | editable 包版本同步 0.1.4，保持原镜像源 | `162183e7a7c128e00de1482fa217c080b77cf762d8c45edda88d181e52d0e007` |
| `tests/test_web.py` | 页面断言改为「作者 小米」 | `8af14dd5b11e60d849f6d9c1269ab5571e033e658330037ad374ac238df84902` |

## 渲染响应证据

- 用 FastAPI `TestClient` 对当前应用发真实 ASGI 请求：`/help` 返回 HTTP 200，2,986 bytes。
- 响应作者区为 `小米 · GitHub @wushiyi105-jpg · 17612850106`；旧号 `18384198104` 未出现。
- 原始响应：`docs/SIGNATURE-HELP-0.1.4.html`，SHA-256 `001c93b1f68fe9c2e52a9cec8eef59b6fd96700519558cf08846e0217a9b4df2`。
- `/health` 在本仓未定义，返回 404；不把健康检查写成已通过。

## 复核命令

```powershell
Select-String -Path README.md,templates\help.html,templates\base.html -Pattern '18384198104|17612850106|小米|shiyi'
Select-String -Path pyproject.toml -Pattern '^version|^authors' -Context 0,1
git diff --check
```

## 说明

- 本次是署名与版本元数据补丁，不改业务逻辑、数据库迁移、页面布局和导出格式。
- v0.1.3 tag 与 Release 保持不动；v0.1.4 从新提交重新打包。
- v0.1.3 的 19 张截图、PDF、CSV 和录屏继续作为业务界面证据，因为业务界面与数据未变。
