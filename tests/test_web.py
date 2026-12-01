"""HTTP 工作台：建单、目录、预约、交接、归还、导出和错误页。"""
from __future__ import annotations

from urllib.parse import unquote, urlparse


def open_sample(client):
    response = client.post("/app/desks/sample", data={"desk_date": "2026-11-30"}, follow_redirects=False)
    assert response.status_code == 303
    return urlparse(response.headers["location"]).path.rsplit("/", 1)[-1]


def revision(client, record_id: str) -> int:
    import loan_desk.iface.web as web

    return int(web.store.get(record_id)["fields"]["revision"])


def test_landing_and_workbench_pages_render(client):
    landing = client.get("/")
    assert landing.status_code == 200
    for text in ["今日借还台", "6 台设备", "预约冲突", "一页借还单", "作者 小米"]:
        assert text in landing.text
    workbench = client.get("/app")
    assert workbench.status_code == 200
    assert "打开样例" in workbench.text and "新建空白" in workbench.text
    assert client.get("/help").status_code == 200
    assert client.get("/app/assistant").status_code == 200
    assert client.get("/app/settings").status_code == 200
    assert client.get("/app/records").status_code == 200
    assert client.get("/app/me").status_code == 200
    for path in ["/app/settings", "/app/settings/ai", "/app/assistant"]:
        page = client.get(path)
        assert page.status_code == 200
        assert '<main class="shell">' in page.text


def test_static_device_plates_are_served(client):
    for name in ["projector", "camera", "tripod", "recorder", "tablet", "light", "generic"]:
        response = client.get(f"/static/devices/{name}.svg")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("image/svg")


def test_create_sample_and_open_desk_pages(client):
    record_id = open_sample(client)
    desk = client.get(f"/app/desks/{record_id}")
    assert desk.status_code == 200
    for text in ["今日借还台", "待交接", "借用中", "逾期", "待核对", "预约冲突"]:
        assert text in desk.text
    assert "USB 线" in desk.text and "built-in method" not in desk.text
    assert f"/app/desks/{record_id}/receipt" in desk.text
    assets_page = client.get(f"/app/desks/{record_id}/assets")
    assert assets_page.status_code == 200
    assert "当前 / 下一预约" in assets_page.text
    assert "校刊编辑部" in assets_page.text
    assert client.get(f"/app/desks/{record_id}/my").status_code == 200
    assert client.get(f"/app/desks/{record_id}/assets/A-101").status_code == 200
    assert client.get(f"/app/desks/{record_id}/loans/LN-001").status_code == 200
    assert client.get(f"/app/desks/{record_id}/history").status_code == 200
    assert client.get(f"/app/desks/{record_id}/receipt").status_code == 200


def test_blank_desk_requires_asset_before_operations(client):
    response = client.post("/app/desks/blank", data={"desk_date": "2026-11-30"}, follow_redirects=False)
    record_id = urlparse(response.headers["location"]).path.rsplit("/", 1)[-1]
    desk = client.get(f"/app/desks/{record_id}")
    assert "今天没有待交接设备" in desk.text
    assets = client.get(f"/app/desks/{record_id}/assets")
    assert assets.status_code == 200 and "加入设备" in assets.text


def test_add_asset_then_stale_revision_returns_409(client):
    record_id = open_sample(client)
    rev = revision(client, record_id)
    response = client.post(f"/app/desks/{record_id}/assets", data={
        "base_revision": str(rev), "code": "MIC-7701", "name": "桌面麦克风",
        "category": "音频", "serial": "MC-7701", "location": "B 柜 2 层",
        "kit": "防风罩:1;支架:1", "photo": "generic", "note": "新增测试",
    }, follow_redirects=False)
    assert response.status_code == 303
    assert "设备档案已加入" in unquote(response.headers["location"])
    assert revision(client, record_id) == rev + 1
    stale = client.post(f"/app/desks/{record_id}/assets", data={
        "base_revision": str(rev), "code": "MIC-7702", "name": "备用麦克风",
        "category": "音频", "kit": "线材:1",
    })
    assert stale.status_code == 409
    assert "页面已更新" in stale.text


def test_reservation_conflict_is_visible_and_actionable(client):
    record_id = open_sample(client)
    rev = revision(client, record_id)
    response = client.post(f"/app/desks/{record_id}/reservations", data={
        "base_revision": str(rev), "asset_code": "LGT-3308", "who": "摄影社",
        "start": "2026-11-30T17:00", "end": "2026-11-30T18:30", "purpose": "补拍",
    })
    assert response.status_code == 400
    assert "预约重叠" in response.text
    assert "17:00" in response.text
    assert revision(client, record_id) == rev


def test_cancel_conflict_then_checkout_reserved_asset(client):
    record_id = open_sample(client)
    rev = revision(client, record_id)
    cancelled = client.post(f"/app/desks/{record_id}/reservations/RSV-001/cancel", data={
        "base_revision": str(rev),
    }, follow_redirects=False)
    assert cancelled.status_code == 303
    rev = revision(client, record_id)
    checked = client.post(f"/app/desks/{record_id}/assets/A-101/checkout", data={
        "base_revision": str(rev), "reservation_id": "RSV-002", "at": "2026-11-30T11:45",
        "due_at": "2026-11-30T13:30", "note": "交接确认遥控器",
    }, follow_redirects=False)
    assert checked.status_code == 303
    loan_url = checked.headers["location"]
    assert "/loans/LN-005" in loan_url
    loan_page = client.get(loan_url)
    assert loan_page.status_code == 200
    assert "学生会" in loan_page.text
    assert "交接确认遥控器" in loan_page.text


def test_active_loan_blocks_checkout_with_business_message(client):
    record_id = open_sample(client)
    rev = revision(client, record_id)
    response = client.post(f"/app/desks/{record_id}/assets/A-105/checkout", data={
        "base_revision": str(rev), "who": "学生会", "at": "2026-11-30T13:50",
        "due_at": "2026-11-30T16:00",
    })
    assert response.status_code == 400
    assert "仍在借出" in response.text
    assert revision(client, record_id) == rev


def test_return_partial_then_resolve_clears_pending(client):
    record_id = open_sample(client)
    rev = revision(client, record_id)
    response = client.post(f"/app/desks/{record_id}/loans/LN-001/return", data={
        "base_revision": str(rev), "item_0": "1", "item_1": "1", "item_2": "0",
        "at": "2026-11-30T13:55", "note": "收纳袋未回",
    }, follow_redirects=False)
    assert response.status_code == 303
    page = client.get(response.headers["location"])
    assert "待核对" in page.text and "收纳袋" in page.text
    rev = revision(client, record_id)
    resolved = client.post(f"/app/desks/{record_id}/loans/LN-001/resolve", data={
        "base_revision": str(rev), "decision": "found", "at": "2026-11-30T15:00",
        "note": "收纳袋在柜底找到",
    }, follow_redirects=False)
    assert resolved.status_code == 303
    page = client.get(resolved.headers["location"])
    assert "已归还" in page.text and "收纳袋在柜底找到" in page.text


def test_receipt_and_exports_are_real_files(client):
    record_id = open_sample(client)
    receipt = client.get(f"/app/desks/{record_id}/receipt")
    assert "设备借还交接单" in receipt.text and "签字" in receipt.text
    assert "USB 线" in receipt.text and "built-in method" not in receipt.text
    for suffix in ["csv", "md"]:
        response = client.get(f"/app/desks/{record_id}/receipt.{suffix}")
        assert response.status_code == 200
        assert "attachment" in response.headers["content-disposition"]
    queue = client.get(f"/app/desks/{record_id}/queue.csv")
    assert queue.status_code == 200 and "TRI-1180" in queue.text
    assets = client.get(f"/app/desks/{record_id}/assets.csv")
    assert assets.status_code == 200 and "CAM-2207" in assets.text


def test_legacy_record_exports_not_shadowed_by_detail_route(client):
    import loan_desk.iface.web as web
    from loan_desk.app.service import execute

    legacy_fields = {
        "assets": "asset,name,kit\nEQ-1,投影仪,电源:1\nEQ-2,相机,电池:1",
        "reservations": "asset,start,end,who\nEQ-1,2026-11-30 09:00,2026-11-30 12:00,新媒体社\n"
                        "EQ-1,2026-11-30 11:00,2026-11-30 13:00,学生会",
        "want_start": "2026-11-30 10:00",
        "want_end": "2026-11-30 11:00",
    }
    data = execute(legacy_fields)
    web.store.save("loan-desk", data["status"], data["fields"], data["result"], "legacy001")
    assert client.get("/app/records/legacy001").status_code == 200
    csv_response = client.get("/app/records/legacy001.csv")
    assert csv_response.status_code == 200 and "attachment" in csv_response.headers["content-disposition"]
    md_response = client.get("/app/records/legacy001.md")
    assert md_response.status_code == 200 and md_response.text.startswith("#")


def test_session_record_detail_redirects_to_desk(client):
    record_id = open_sample(client)
    response = client.get(f"/app/records/{record_id}", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].endswith(f"/app/desks/{record_id}")


def test_scan_lookup_and_missing_pages(client):
    record_id = open_sample(client)
    scan = client.get(f"/app/desks/{record_id}/scan?code=EQ-8841", follow_redirects=False)
    assert scan.status_code == 303
    assert "/assets/A-101" in scan.headers["location"]
    assert client.get("/app/desks/none").status_code == 404
    assert client.get(f"/app/desks/{record_id}/assets/A-999").status_code == 404
    assert client.get(f"/app/desks/{record_id}/loans/LN-999").status_code == 404


def test_help_and_settings_do_not_leak_secret(client, isolated_settings):
    isolated_settings.save_ai("https://api.example.com/v1", "model-x", "sk-secret-1234")
    page = client.get("/app/settings")
    assert page.status_code == 200
    assert "sk-secret-1234" not in page.text
    ai_page = client.get("/app/settings/ai")
    assert "sk-secret-1234" not in ai_page.text
    assert "1234" in ai_page.text


def test_settings_save_redirect_and_refresh_keep_values(client):
    initial = client.get("/app/settings")
    assert initial.status_code == 200
    assert "设置已保存" not in initial.text

    saved = client.post("/app/settings", data={"display_name": "罗师傅", "unit": "间"}, follow_redirects=False)
    assert saved.status_code == 303
    assert saved.headers["location"] == "/app/settings?saved=1"

    page = client.get(saved.headers["location"])
    assert page.status_code == 200
    assert "设置已保存；刷新后仍会保留当前称呼和单位。" in page.text
    assert 'value="罗师傅"' in page.text
    assert 'value="间"' in page.text

    refreshed = client.get("/app/settings")
    assert refreshed.status_code == 200
    assert "设置已保存" not in refreshed.text
    assert 'value="罗师傅"' in refreshed.text
    assert 'value="间"' in refreshed.text
