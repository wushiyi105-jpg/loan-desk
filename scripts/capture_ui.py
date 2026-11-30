"""真实浏览器证据：桌面/手机截图、打印 PDF、接口导出与 UI 体检。

前置：本地已启动 `python -m loan_desk web --port 8013`，且 data 库为空或可重复建单。
运行：python scripts/capture_ui.py
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "shots" / "v0.1.3"
EXAMPLES = ROOT / "examples"
BASE = os.getenv("LOAN_DESK_BASE_URL", "http://127.0.0.1:8013").rstrip("/")
VIEWPORT_DESKTOP = {"width": 1440, "height": 980}
VIEWPORT_MOBILE = {"width": 390, "height": 844}

checks: list[dict] = []
shots: list[dict] = []


def snapshot(page, name: str, *, full: bool = True) -> None:
    path = OUT / f"{name}.png"
    page.screenshot(path=str(path), full_page=full)
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    broken = page.evaluate(
        "Array.from(document.images).filter(img => !img.complete || img.naturalWidth === 0).map(img => img.src)"
    )
    cards = page.evaluate("document.querySelectorAll('.asset-card, .loan-card, .queue-row').length")
    record = {
        "name": name,
        "path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "url": page.url,
        "viewport": page.viewport_size,
        "title": page.title(),
        "body_width": page.evaluate("document.body.getBoundingClientRect().width"),
        "horizontal_overflow_px": overflow,
        "broken_images": broken,
        "work_items": cards,
        "h1": page.locator("h1").first.text_content() if page.locator("h1").count() else "",
    }
    shots.append(record)
    checks.append({
        "name": name,
        "horizontal_overflow": overflow <= 1,
        "images_loaded": not broken,
        "has_h1": bool(record["h1"].strip()),
    })


def save_response(page, url: str, target: Path) -> dict:
    response = page.request.get(url)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(response.body())
    return {"url": url, "status": response.status, "bytes": len(response.body()), "path": str(target.relative_to(ROOT)).replace("\\", "/")}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    EXAMPLES.mkdir(parents=True, exist_ok=True)
    video_dir = OUT / "video"
    video_dir.mkdir(exist_ok=True)
    for old_video in video_dir.glob("*.webm"):
        old_video.unlink(missing_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(
            viewport=VIEWPORT_DESKTOP,
            locale="zh-CN",
            record_video_dir=str(video_dir),
            record_video_size=VIEWPORT_DESKTOP,
            device_scale_factor=1,
        )
        page = context.new_page()
        page.goto(f"{BASE}/", wait_until="networkidle")
        page.evaluate("document.fonts.ready")
        snapshot(page, "loan-desk-landing-1440")
        assert "今日借还台" in page.locator("body").inner_text()

        page.click("a[href='/app']")
        page.wait_for_load_state("networkidle")
        snapshot(page, "loan-desk-workbench-1440")

        page.goto(f"{BASE}/app/assistant", wait_until="networkidle")
        snapshot(page, "loan-desk-assistant-1440")

        page.goto(f"{BASE}/app", wait_until="networkidle")
        page.click("button:has-text('打开样例')")
        page.wait_for_url("**/app/desks/*")
        page.wait_for_load_state("networkidle")
        record_id = urlparse(page.url).path.split("/")[3]
        snapshot(page, "loan-desk-desk-1440")

        page.click("a.tab:has-text('设备目录')")
        page.wait_for_load_state("networkidle")
        snapshot(page, "loan-desk-assets-1440")

        page.goto(f"{BASE}/app/desks/{record_id}/assets?slot_start=2026-11-30T12:30&slot_end=2026-11-30T13:30", wait_until="networkidle")
        snapshot(page, "loan-desk-availability-1440")

        page.goto(f"{BASE}/app/desks/{record_id}/assets/A-101", wait_until="networkidle")
        snapshot(page, "loan-desk-asset-conflict-1440")
        assert "预约冲突" in page.locator("body").inner_text()

        page.goto(f"{BASE}/app/desks/{record_id}/loans/LN-002", wait_until="networkidle")
        snapshot(page, "loan-desk-loan-pending-1440")
        assert "USB 线" in page.locator("body").inner_text()

        page.goto(f"{BASE}/app/desks/{record_id}/receipt", wait_until="networkidle")
        snapshot(page, "loan-desk-receipt-1440")
        page.pdf(path=str(OUT / "loan-desk-receipt-A4.pdf"), format="A4", print_background=True, margin={"top": "10mm", "bottom": "10mm", "left": "10mm", "right": "10mm"})

        page.goto(f"{BASE}/app/desks/{record_id}/my?who=摄影社", wait_until="networkidle")
        snapshot(page, "loan-desk-my-1440")

        exports = [
            save_response(page, f"{BASE}/app/desks/{record_id}/receipt.csv", EXAMPLES / "sample-receipt.csv"),
            save_response(page, f"{BASE}/app/desks/{record_id}/receipt.md", EXAMPLES / "sample-receipt.md"),
            save_response(page, f"{BASE}/app/desks/{record_id}/queue.csv", EXAMPLES / "sample-queue.csv"),
            save_response(page, f"{BASE}/app/desks/{record_id}/assets.csv", EXAMPLES / "sample-assets.csv"),
        ]

        page.set_viewport_size(VIEWPORT_MOBILE)
        page.goto(f"{BASE}/", wait_until="networkidle")
        snapshot(page, "loan-desk-landing-390")
        page.goto(f"{BASE}/app/desks/{record_id}", wait_until="networkidle")
        snapshot(page, "loan-desk-desk-390")
        page.goto(f"{BASE}/app/desks/{record_id}/assets", wait_until="networkidle")
        snapshot(page, "loan-desk-assets-390")
        page.goto(f"{BASE}/app/desks/{record_id}/assets/A-101", wait_until="networkidle")
        snapshot(page, "loan-desk-asset-390")
        page.goto(f"{BASE}/app/desks/{record_id}/loans/LN-002", wait_until="networkidle")
        snapshot(page, "loan-desk-loan-390")
        page.goto(f"{BASE}/app/desks/{record_id}/receipt", wait_until="networkidle")
        snapshot(page, "loan-desk-receipt-390")
        page.goto(f"{BASE}/app/settings/ai", wait_until="networkidle")
        snapshot(page, "loan-desk-settings-390")
        page.goto(f"{BASE}/app/assistant", wait_until="networkidle")
        snapshot(page, "loan-desk-assistant-390")
        page.goto(f"{BASE}/app/desks/not-a-real-desk", wait_until="networkidle")
        snapshot(page, "loan-desk-404-390")

        console_errors: list[str] = []
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.goto(f"{BASE}/app/desks/{record_id}", wait_until="networkidle")
        api = {
            "root": page.request.get(f"{BASE}/").status,
            "desk": page.request.get(f"{BASE}/app/desks/{record_id}").status,
            "asset": page.request.get(f"{BASE}/app/desks/{record_id}/assets/A-101").status,
            "loan": page.request.get(f"{BASE}/app/desks/{record_id}/loans/LN-002").status,
            "receipt": page.request.get(f"{BASE}/app/desks/{record_id}/receipt").status,
            "404": page.request.get(f"{BASE}/app/desks/not-a-real-desk").status,
        }
        context.close()
        browser.close()

    video_files = sorted(video_dir.glob("*.webm"))
    video_path = video_files[-1] if video_files else None
    evidence = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_url": BASE,
        "browser": "Microsoft Edge via Playwright (headless)",
        "record_id": record_id,
        "shots": shots,
        "checks": checks,
        "api": api,
        "exports": exports,
        "pdf": str((OUT / "loan-desk-receipt-A4.pdf").relative_to(ROOT)).replace("\\", "/"),
        "video_raw": str(video_path.relative_to(ROOT)).replace("\\", "/") if video_path else "",
        "console_errors": console_errors,
        "limits": [
            "设备图为本地 SVG 示意图，不是客户设备照片。",
            "扫码定位为编号输入/扫码枪字符串，不是摄像头扫码；实体扫码枪未实测。",
            "AI 助手未用真实 Key 调真实模型；截图不宣称模型已连通。",
            "样例为本地种子数据，未接入真实社团/门店用户。",
        ],
    }
    (OUT / "ui-evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), "utf-8")
    (OUT / "ui-checks.json").write_text(json.dumps(checks, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps({"shots": len(shots), "record_id": record_id, "video": evidence["video_raw"], "exports": len(exports)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
