r"""Capture Loan Desk v0.1.5 settings save/refresh evidence with Edge + Playwright.

Start an isolated server first, for example:
    $env:LOAN_DESK_SETTINGS="$PWD\data\settings-v015-evidence.json"
    $env:LOAN_DESK_DB="$PWD\data\loan-desk-v015-evidence.db"
    uv run python -m loan_desk web --port 8796
    uv run python scripts/capture_settings_v015.py --base-url http://127.0.0.1:8796
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "assets" / "shots"
EVIDENCE = ROOT / "assets" / "evidence"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shot(page, name: str) -> dict:
    path = SHOTS / f"loan-desk-v0.1.5-{name}.png"
    page.add_style_tag(content=".top{position:static!important}")
    page.screenshot(path=str(path), full_page=True)
    box = page.evaluate(
        "() => ({w: window.innerWidth, h: document.documentElement.scrollHeight, "
        "sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})"
    )
    return {
        "name": name,
        "file": str(path.relative_to(ROOT)).replace("\\", "/"),
        "width": box["w"],
        "height": box["h"],
        "scroll_width": box["sw"],
        "client_width": box["cw"],
        "no_horizontal_overflow": box["sw"] <= box["cw"],
        "bytes": path.stat().st_size,
        "sha256": sha(path),
    }


def save(page, display_name: str, unit: str) -> None:
    page.locator("input[name=display_name]").fill(display_name)
    page.locator("input[name=unit]").fill(unit)
    with page.expect_navigation():
        page.locator("button:has-text('保存')").click()
    page.wait_for_load_state("networkidle")


def main() -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8796")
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

        page.goto(f"{base}/app/settings")
        page.wait_for_load_state("networkidle")
        checks["initial_default_name"] = page.locator("input[name=display_name]").input_value() == "林师傅"
        checks["initial_default_unit"] = page.locator("input[name=unit]").input_value() == "件"
        checks["initial_no_notice"] = page.locator(".notice").count() == 0
        shots.append(shot(page, "settings-1280"))

        save(page, "罗师傅", "间")
        checks["saved_redirect"] = "saved=1" in page.url
        checks["saved_notice_visible"] = page.locator(".notice").is_visible()
        checks["saved_name"] = page.locator("input[name=display_name]").input_value() == "罗师傅"
        checks["saved_unit"] = page.locator("input[name=unit]").input_value() == "间"
        shots.append(shot(page, "settings-saved-1280"))

        page.goto(f"{base}/app/settings")
        page.wait_for_load_state("networkidle")
        checks["refreshed_url_has_no_query"] = "saved=1" not in page.url
        checks["refreshed_no_notice"] = page.locator(".notice").count() == 0
        checks["refreshed_name_retained"] = page.locator("input[name=display_name]").input_value() == "罗师傅"
        checks["refreshed_unit_retained"] = page.locator("input[name=unit]").input_value() == "间"
        shots.append(shot(page, "settings-refreshed-1280"))

        mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        mp = mobile.new_page()
        mp.goto(f"{base}/app/settings")
        mp.wait_for_load_state("networkidle")
        save(mp, "罗师傅", "间")
        checks["mobile_saved_redirect"] = "saved=1" in mp.url
        checks["mobile_notice_visible"] = mp.locator(".notice").is_visible()
        checks["mobile_name"] = mp.locator("input[name=display_name]").input_value() == "罗师傅"
        checks["mobile_unit"] = mp.locator("input[name=unit]").input_value() == "间"
        shots.append(shot(mp, "settings-saved-390"))

        result = {
            "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
            "base_url": base,
            "product_version": "0.1.5",
            "checks": checks,
            "shots": shots,
        }
        (EVIDENCE / "loan-desk-v0.1.5-settings.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf-8"
        )
        browser.close()
    return result


if __name__ == "__main__":
    result = main()
    print(json.dumps({"checks": result["checks"], "shots": [s["name"] for s in result["shots"]]}, ensure_ascii=False))
