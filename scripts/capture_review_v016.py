"""Capture Loan Desk v0.1.6 AI review UI evidence with local stub + Edge.

Start the app and scripts/local_openai_stub.py first, then run:
    uv run --with playwright python scripts/capture_review_v016.py --base-url http://127.0.0.1:8787
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "assets" / "shots"
EVIDENCE = ROOT / "assets" / "evidence"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shot(page, name: str) -> dict:
    path = SHOTS / f"loan-desk-v0.1.6-{name}.png"
    page.add_style_tag(content=".top{position:static!important}")
    page.screenshot(path=str(path), full_page=True)
    box = page.evaluate(
        "() => ({w: window.innerWidth, h: document.documentElement.scrollHeight, "
        "dw: document.documentElement.scrollWidth, bw: document.body.scrollWidth, "
        "cw: document.documentElement.clientWidth})"
    )
    return {
        "name": name,
        "file": str(path.relative_to(ROOT)).replace("\\", "/"),
        "width": box["w"],
        "height": box["h"],
        "doc_scroll_width": box["dw"],
        "body_scroll_width": box["bw"],
        "client_width": box["cw"],
        "no_horizontal_overflow": box["dw"] <= box["cw"] and box["bw"] <= box["cw"],
        "bytes": path.stat().st_size,
        "sha256": sha(path),
    }


def goto(page, url: str, status: int = 200):
    response = page.goto(url, wait_until="networkidle")
    assert response is not None and response.status == status, (url, response.status if response else None)
    return response


def main() -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8787")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    SHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    checks: dict = {}
    shots: list[dict] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True)
        desktop = browser.new_context(viewport={"width": 1280, "height": 900})
        page = desktop.new_page()

        goto(page, f"{base}/app/settings/ai")
        page.locator("input[name=base_url]").fill("http://127.0.0.1:8812/v1")
        page.locator("input[name=model]").fill("stub-model")
        page.locator("input[name=api_key]").fill("sk-test-ui")
        with page.expect_navigation():
            page.locator("button:has-text('保存配置')").click()
        page.wait_for_load_state("networkidle")
        checks["model_configured"] = "已配置" in page.locator("body").inner_text()

        goto(page, f"{base}/app")
        with page.expect_navigation():
            page.locator("form[action='/app/desks/sample'] button").click()
        page.wait_for_url(re.compile(r"/app/desks/[0-9a-f]+$"), timeout=15000)
        page.wait_for_load_state("networkidle")
        desk_url = page.url
        desk_id = desk_url.rsplit("/", 1)[-1]
        checks["desk_id"] = desk_id
        checks["desk_has_ai_cta"] = "AI 复核今日借还" in page.locator("body").inner_text()
        shots.append(shot(page, "desk-1280"))

        page.locator("a:has-text('AI 复核今日借还')").click()
        page.wait_for_load_state("networkidle")
        checks["consent_visible"] = "复核前确认" in page.locator("body").inner_text()
        checks["consent_has_scope"] = "不会发送" in page.locator("body").inner_text()
        shots.append(shot(page, "review-consent-1280"))

        page.locator("input[name=confirm_send]").check()
        with page.expect_navigation():
            page.locator("button:has-text('开始 AI 复核')").click()
        page.wait_for_load_state("networkidle")
        review_url = page.url
        review_id = review_url.split("/app/reviews/")[1].split("?")[0]
        body = page.locator("body").inner_text()
        checks["review_url"] = review_url
        checks["risk_high"] = "高风险" in body
        checks["has_judgment"] = "今天下班前要先处理什么" in body
        checks["has_explanation"] = "哪些设备被什么卡住" in body
        checks["has_tool_trace"] = "工具轨迹" in body
        checks["has_attention_loans"] = "attention_loans" in body
        checks["has_loan_context"] = "loan_context" in body
        checks["has_handover_basis"] = "handover_basis" in body
        checks["has_memo"] = "交接班备忘录" in body
        checks["pending_notice"] = "待处理" in body or "待核实" in body
        checks["tool_step_count"] = page.locator(".review-table.trace tbody tr").count()
        shots.append(shot(page, "review-1280"))

        stale = desktop.new_page()
        goto(stale, review_url)
        checks["stale_initial_revision"] = stale.locator("input[name=expected_revision]").get_attribute("value")

        memo = page.locator("textarea[name=memo_body]")
        original = memo.input_value()
        memo.fill(original + "\n\n人工复核：LN-002 的 USB 线先现场点数，再决定关闭或遗失。")
        with page.expect_navigation():
            page.locator("button:has-text('保存备忘录')").click()
        page.wait_for_load_state("networkidle")
        checks["saved_banner"] = "交接班备忘录已保存" in page.locator("body").inner_text()
        checks["saved_body"] = "人工复核" in page.locator("textarea[name=memo_body]").input_value()
        shots.append(shot(page, "review-saved-1280"))

        stale_memo = stale.locator("textarea[name=memo_body]")
        stale_original = stale_memo.input_value()
        stale_memo.fill(stale_original + "\n\n旧页面这次编辑不能丢。")
        with stale.expect_navigation() as nav:
            stale.locator("button:has-text('保存备忘录')").click()
        response = nav.value
        stale.wait_for_load_state("networkidle")
        checks["conflict_http_status"] = response.status if response else None
        checks["conflict_preserved_input"] = "旧页面这次编辑不能丢" in stale.locator("textarea[name=memo_body]").input_value()
        checks["conflict_message"] = "可直接再次保存" in stale.locator("body").inner_text()
        checks["conflict_current_revision"] = stale.locator("input[name=expected_revision]").get_attribute("value")
        shots.append(shot(stale, "review-conflict-409-1280"))

        with stale.expect_navigation():
            stale.locator("button:has-text('保存备忘录')").click()
        stale.wait_for_load_state("networkidle")
        checks["recovered_saved_banner"] = "交接班备忘录已保存" in stale.locator("body").inner_text()
        checks["recovered_body"] = "旧页面这次编辑不能丢" in stale.locator("textarea[name=memo_body]").input_value()
        shots.append(shot(stale, "review-recovered-1280"))

        mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        mp = mobile.new_page()
        goto(mp, review_url)
        checks["mobile_pending_notice"] = "待处理" in mp.locator("body").inner_text() or "待核实" in mp.locator("body").inner_text()
        checks["mobile_tool_cards"] = mp.locator(".review-table.trace tbody tr").count()
        shots.append(shot(mp, "review-390"))

        request = desktop.request
        exported = request.get(f"{base}/app/reviews/{review_id}.md")
        assert exported.status == 200, exported.status
        (EVIDENCE / "loan-desk-v0.1.6-review.md").write_bytes(exported.body())
        checks["review_md_status"] = exported.status
        checks["review_md_bytes"] = len(exported.body())
        checks["review_md_sha256"] = hashlib.sha256(exported.body()).hexdigest()
        checks["review_md_has_body"] = "旧页面这次编辑不能丢" in exported.text()
        checks["review_md_has_source"] = "loan:LN-002.missing_items" in exported.text() or "metric:逾期" in exported.text()

        browser.close()

    out = {
        "version": "v0.1.6",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base,
        "desk_id": desk_id,
        "review_id": review_id,
        "checks": checks,
        "shots": shots,
        "shot_count": len(shots),
    }
    (EVIDENCE / "loan-desk-v0.1.6-review-ui.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out


if __name__ == "__main__":
    result = main()
    print(json.dumps({k: v for k, v in result.items() if k not in {"shots", "checks"}}, ensure_ascii=False, indent=2))
    print(json.dumps(result["checks"], ensure_ascii=False, indent=2))
