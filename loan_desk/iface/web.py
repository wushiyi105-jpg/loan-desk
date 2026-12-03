"""FastAPI + Jinja 页面装配：今日借还台、设备目录、交接和归还核对。"""
from __future__ import annotations

import csv
import io
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote
from uuid import uuid4

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from loan_desk.adapters.db import RevisionConflict, init_db, store
from loan_desk.adapters.model_api import OpenAICompatibleClient
from loan_desk.app import review_task
from loan_desk.app.assistant import generate_draft
from loan_desk.app.review import ReviewError, review_markdown
from loan_desk.app.service import apply_action, create_desk, result_for, state_for
from loan_desk.domain.desk import (
    BUSINESS_TZ,
    DomainError,
    asset_by_code,
    build_report,
    check_availability,
    export_assets_csv,
    export_loans_csv,
    export_markdown,
    export_queue_csv,
    seed_state,
)
from loan_desk.iface.config import PRODUCT
from loan_desk.iface.settings_store import SettingsError, SettingsStore
from loan_desk.ports.model_client import ModelClient, ModelError

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = Path(os.getenv("LOAN_DESK_SETTINGS", str(ROOT / "data" / "settings.json")))
SLUG = PRODUCT.get("slug") or "loan-desk"
settings_store = SettingsStore(SETTINGS_PATH)
TEMPLATES = Jinja2Templates(directory=str(ROOT / "templates"))
TEMPLATES.env.globals["config_fingerprint"] = (
    lambda: review_task.config_fingerprint(settings_store.ai_config() or {})
)
TEMPLATES.env.globals["current_destination"] = lambda: review_task.destination_label(settings_store.ai_config() or {})
TEMPLATES.env.globals["current_model"] = lambda: (settings_store.ai_config() or {}).get("model", "")
TEMPLATES.env.globals["p"] = PRODUCT
try:
    _dist_version = __import__("importlib.metadata", fromlist=["version"]).version
    PRODUCT["version"] = _dist_version(PRODUCT.get("slug") or PRODUCT["name"].lower())
except Exception:
    pass


def _local_dt(value: Any) -> str:
    try:
        parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=BUSINESS_TZ)
        return parsed.astimezone(BUSINESS_TZ).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return str(value or "")


TEMPLATES.env.filters["localdt"] = _local_dt

app = FastAPI(title=PRODUCT["name"])
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")
init_db()


def load_settings() -> dict[str, Any]:
    return settings_store.read()


def save_settings(display_name: str, unit: str) -> None:
    settings_store.save_profile(display_name, unit)


def build_model_client(config: dict[str, str]) -> ModelClient:
    return OpenAICompatibleClient(
        config["base_url"],
        config["model"],
        config["api_key"],
        ROOT / "prompts" / f"{SLUG}_extract.md",
    )


def _save_draft(text: str) -> dict[str, Any]:
    config = settings_store.ai_config()
    if config is None:
        raise SettingsError("尚未保存完整的 Base URL、模型名和 Key")
    draft = generate_draft(text, build_model_client(config), PRODUCT["fields"], config["model"])
    draft_id = uuid4().hex[:12]
    store.save("assistant-draft", "draft", draft["fields"], draft, draft_id)
    draft["draft_id"] = draft_id
    return draft


def _load_desk(record_id: str) -> dict[str, Any] | None:
    record = store.get(record_id)
    if record is None or record["kind"] != "loan-desk-session":
        return None
    return record


def _desk_context(record: dict[str, Any], *, error: str = "", notice: str = "", values: dict[str, Any] | None = None) -> dict[str, Any]:
    state = state_for(record)
    report = result_for(state)
    settings = load_settings()
    return {
        "rec": record,
        "state": state,
        "report": report,
        "revision": int((record.get("fields") or {}).get("revision", 1)),
        "settings": settings,
        "error": error,
        "notice": notice,
        "values": values or {},
        "latest_records": store.list("loan-desk-session", 5),
    }


def _asset_context(record: dict[str, Any], asset_id: str, *, error: str = "", notice: str = "", values: dict[str, Any] | None = None) -> dict[str, Any]:
    report = result_for(state_for(record))
    asset = next((item for item in report["assets"] if item["id"] == asset_id), None)
    if asset is None:
        raise KeyError(asset_id)
    reservations = [item for item in report["reservations"] if item["asset_id"] == asset_id]
    loans = [item for item in report["loans"] if item["asset_id"] == asset_id]
    now = datetime.fromisoformat(report["as_of"])
    defaults = {
        "at": now.strftime("%Y-%m-%dT%H:%M"),
        "due_at": (now + timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M"),
        "start": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
        "end": (now + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"),
    }
    return {
        "rec": record, "report": report, "asset": asset, "reservations": reservations, "loans": loans,
        "revision": int((record.get("fields") or {}).get("revision", 1)),
        "error": error, "notice": notice, "values": values or {}, "settings": load_settings(),
        "defaults": defaults,
    }


def _loan_context(record: dict[str, Any], loan_id: str, *, error: str = "", notice: str = "", values: dict[str, Any] | None = None) -> dict[str, Any]:
    report = result_for(state_for(record))
    loan = next((item for item in report["loans"] if item["id"] == loan_id), None)
    if loan is None:
        raise KeyError(loan_id)
    asset = next((item for item in report["assets"] if item["id"] == loan["asset_id"]), None)
    return {
        "rec": record, "report": report, "loan": loan, "asset": asset,
        "revision": int((record.get("fields") or {}).get("revision", 1)),
        "error": error, "notice": notice, "values": values or {}, "settings": load_settings(),
    }


def _not_found(request: Request, message: str = "页面或记录不存在"):
    return TEMPLATES.TemplateResponse(request, "not_found.html", {"message": message}, status_code=404)


def _load_review(review_id: str) -> dict[str, Any] | None:
    record = store.get(review_id)
    if record is None or record["kind"] != "loan-desk-review":
        return None
    return record


def _review_context(
    record: dict[str, Any], *, fields: dict[str, Any] | None = None, error: str = "",
    notice: str = "", saved: bool = False, conflict: bool = False,
) -> dict[str, Any]:
    values = dict(fields or record.get("fields") or {})
    return {
        "rec": record,
        "review": values,
        "revision": int(values.get("revision", 1)),
        "error": error,
        "notice": notice,
        "saved": saved,
        "conflict": conflict,
    }


def _render_templates(request: Request, name: str, context: dict[str, Any], status_code: int = 200):
    return TEMPLATES.TemplateResponse(request, name, context, status_code=status_code)


def _mutation_error(request: Request, record_id: str, render: Callable[[dict[str, Any], str, int, dict[str, Any]], Any],
                    exc: Exception, values: dict[str, Any]) -> Any:
    fresh = _load_desk(record_id)
    if fresh is None:
        return _not_found(request)
    message = str(exc) if isinstance(exc, ValueError) else "保存失败，请刷新后重试。"
    return render(fresh, message, 400, values)


def _mutate(request: Request, record_id: str, action: str, values: dict[str, Any],
            render: Callable[[dict[str, Any], str, int, dict[str, Any]], Any]) -> Any:
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    expected_raw = values.get("base_revision", "")
    try:
        expected = int(expected_raw) if str(expected_raw).strip() else None
    except ValueError:
        message = "页面版本号不是整数，请刷新后重试。"
        return render(record, message, 400, values)
    actor = str(values.pop("actor", "") or "").strip() or load_settings().get("display_name", "本机管理员")

    def transform(state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], str]:
        new_state = apply_action(state, action, values, actor)
        result = build_report(new_state)
        return new_state, result, result["status"]

    try:
        store.mutate(record_id, transform, expected_revision=expected)
    except RevisionConflict as exc:
        fresh = _load_desk(record_id)
        if fresh is None:
            return _not_found(request)
        message = f"页面已更新（{exc.current}），请刷新后再提交。"
        return render(fresh, message, 409, values)
    except Exception as exc:
        return _mutation_error(request, record_id, render, exc, values)
    return None


@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    sample = build_report(seed_state("2026-11-30"))
    return _render_templates(request, "landing.html", {"sample": sample})


@app.get("/app", response_class=HTMLResponse)
def workbench(request: Request):
    records = store.list("loan-desk-session", 6)
    sample = build_report(seed_state("2026-11-30"))
    return _render_templates(request, "workbench.html", {
        "records": records, "sample": sample, "today": date.today().isoformat(),
        "error": "", "notice": request.query_params.get("notice", ""),
    })


@app.post("/app/desks/sample")
async def create_sample(request: Request, desk_date: str = Form("")):
    try:
        data = create_desk("sample", desk_date)
    except DomainError as exc:
        sample = build_report(seed_state("2026-11-30"))
        return _render_templates(request, "workbench.html", {
            "records": store.list("loan-desk-session", 6), "sample": sample,
            "today": date.today().isoformat(), "error": str(exc), "notice": "",
        }, status_code=400)
    store.save("loan-desk-session", data["status"], data["fields"], data["result"], data["id"])
    return RedirectResponse(f"/app/desks/{data['id']}", status_code=303)


@app.post("/app/desks/blank")
async def create_blank(request: Request, desk_date: str = Form("")):
    try:
        data = create_desk("blank", desk_date)
    except DomainError as exc:
        sample = build_report(seed_state("2026-11-30"))
        return _render_templates(request, "workbench.html", {
            "records": store.list("loan-desk-session", 6), "sample": sample,
            "today": date.today().isoformat(), "error": str(exc), "notice": "",
        }, status_code=400)
    store.save("loan-desk-session", data["status"], data["fields"], data["result"], data["id"])
    return RedirectResponse(f"/app/desks/{data['id']}", status_code=303)


@app.get("/app/desks/{record_id}", response_class=HTMLResponse)
def desk_detail(request: Request, record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    return _render_templates(request, "desk.html", _desk_context(record, notice=request.query_params.get("notice", "")))


@app.get("/app/desks/{record_id}/my", response_class=HTMLResponse)
def my_loans(request: Request, record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    report = result_for(state_for(record))
    who = request.query_params.get("who", "").strip() or load_settings().get("display_name", "")
    loans = [loan for loan in report["loans"] if loan["who"] == who]
    return _render_templates(request, "my.html", {
        "rec": record, "report": report, "who": who, "loans": loans,
        "revision": int((record.get("fields") or {}).get("revision", 1)),
        "settings": load_settings(), "notice": request.query_params.get("notice", ""), "error": "",
    })


@app.get("/app/desks/{record_id}/assets", response_class=HTMLResponse)
def asset_directory(request: Request, record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    state = state_for(record)
    report = result_for(state)
    q = request.query_params.get("q", "").strip()
    status = request.query_params.get("status", "").strip()
    slot_start = request.query_params.get("slot_start", "").strip()
    slot_end = request.query_params.get("slot_end", "").strip()
    assets = report["assets"]
    if q:
        needle = q.casefold()
        assets = [asset for asset in assets if needle in " ".join([
            asset["code"], asset["name"], asset["serial"], asset["category"], asset["location"]
        ]).casefold()]
    if status:
        assets = [asset for asset in assets if asset["status"] == status]
    availability = []
    slot_error = ""
    if slot_start or slot_end:
        try:
            availability = check_availability(state, slot_start, slot_end)
        except DomainError as exc:
            slot_error = str(exc)
    values = {key: request.query_params.get(key, "") for key in ("q", "status", "slot_start", "slot_end")}
    draft = None
    draft_id = request.query_params.get("draft")
    if draft_id:
        rec = store.get(draft_id)
        if rec and rec["kind"] == "assistant-draft":
            draft = rec
            values.update(rec["fields"])
    now = datetime.fromisoformat(report["as_of"])
    defaults = {
        "start": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
        "end": (now + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"),
    }
    return _render_templates(request, "assets.html", {
        "rec": record, "report": report, "assets": assets, "values": values, "draft": draft,
        "availability": availability, "slot_error": slot_error,
        "slot_start": slot_start, "slot_end": slot_end, "defaults": defaults,
        "revision": int((record.get("fields") or {}).get("revision", 1)),
        "error": request.query_params.get("error", ""), "notice": request.query_params.get("notice", ""),
    })


@app.post("/app/desks/{record_id}/assets")
async def add_asset_route(request: Request, record_id: str):
    form = await request.form()
    values = {key: str(value) for key, value in form.items()}

    def render(record: dict[str, Any], error: str, status_code: int, submitted: dict[str, Any]):
        report = result_for(state_for(record))
        now = datetime.fromisoformat(report["as_of"])
        return _render_templates(request, "assets.html", {
            "rec": record, "report": report, "assets": report["assets"], "values": submitted, "draft": None,
            "availability": [], "slot_error": "", "slot_start": "", "slot_end": "",
            "defaults": {"start": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
                         "end": (now + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")},
            "revision": int((record.get("fields") or {}).get("revision", 1)), "error": error, "notice": "",
        }, status_code=status_code)

    result = _mutate(request, record_id, "asset", values, render)
    if result is not None:
        return result
    return RedirectResponse(f"/app/desks/{record_id}/assets?notice={quote('设备档案已加入')}", status_code=303)


@app.post("/app/desks/{record_id}/reservations")
async def create_reservation_route(request: Request, record_id: str):
    form = await request.form()
    values = {key: str(value) for key, value in form.items()}

    def render(record: dict[str, Any], error: str, status_code: int, submitted: dict[str, Any]):
        report = result_for(state_for(record))
        now = datetime.fromisoformat(report["as_of"])
        return _render_templates(request, "assets.html", {
            "rec": record, "report": report, "assets": report["assets"], "values": submitted, "draft": None,
            "availability": [], "slot_error": "", "slot_start": "", "slot_end": "",
            "defaults": {"start": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
                         "end": (now + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")},
            "revision": int((record.get("fields") or {}).get("revision", 1)), "error": error, "notice": "",
        }, status_code=status_code)

    result = _mutate(request, record_id, "reserve", values, render)
    if result is not None:
        return result
    return RedirectResponse(f"/app/desks/{record_id}/assets?notice={quote('预约已登记')}", status_code=303)


@app.get("/app/desks/{record_id}/assets/{asset_id}", response_class=HTMLResponse)
def asset_detail(request: Request, record_id: str, asset_id: str):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    try:
        context = _asset_context(record, asset_id, notice=request.query_params.get("notice", ""))
    except KeyError:
        return _not_found(request, "设备不存在")
    return _render_templates(request, "asset.html", context)


@app.post("/app/desks/{record_id}/assets/{asset_id}/reserve")
async def reserve_asset(request: Request, record_id: str, asset_id: str):
    form = await request.form()
    values = {key: str(value) for key, value in form.items()}
    values.setdefault("asset_code", asset_id)

    def render(record: dict[str, Any], error: str, status_code: int, submitted: dict[str, Any]):
        try:
            context = _asset_context(record, asset_id, error=error, values=submitted)
        except KeyError:
            return _not_found(request)
        return _render_templates(request, "asset.html", context, status_code=status_code)

    result = _mutate(request, record_id, "reserve", values, render)
    if result is not None:
        return result
    return RedirectResponse(f"/app/desks/{record_id}/assets/{asset_id}?notice={quote('预约已登记')}", status_code=303)


@app.post("/app/desks/{record_id}/reservations/{reservation_id}/cancel")
async def cancel_reservation_route(request: Request, record_id: str, reservation_id: str):
    form = await request.form()
    values = {key: str(value) for key, value in form.items()}
    values["reservation_id"] = reservation_id

    def render(record: dict[str, Any], error: str, status_code: int, submitted: dict[str, Any]):
        return _render_templates(request, "desk.html", _desk_context(record, error=error, values=submitted), status_code=status_code)

    result = _mutate(request, record_id, "cancel", values, render)
    if result is not None:
        return result
    return RedirectResponse(f"/app/desks/{record_id}?notice={quote('预约已取消')}", status_code=303)


@app.post("/app/desks/{record_id}/assets/{asset_id}/checkout")
async def checkout_asset(request: Request, record_id: str, asset_id: str):
    form = await request.form()
    values = {key: str(value) for key, value in form.items()}
    values.setdefault("asset_code", asset_id)

    def render(record: dict[str, Any], error: str, status_code: int, submitted: dict[str, Any]):
        try:
            context = _asset_context(record, asset_id, error=error, values=submitted)
        except KeyError:
            return _not_found(request)
        return _render_templates(request, "asset.html", context, status_code=status_code)

    result = _mutate(request, record_id, "checkout", values, render)
    if result is not None:
        return result
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    report = result_for(state_for(record))
    active = next((loan for loan in report["loans"] if loan["asset_id"] == asset_id and loan["status"] in {"out", "pending"}), None)
    if active:
        return RedirectResponse(f"/app/desks/{record_id}/loans/{active['id']}?notice={quote('交接已签收')}", status_code=303)
    return RedirectResponse(f"/app/desks/{record_id}/assets/{asset_id}", status_code=303)


@app.get("/app/desks/{record_id}/loans/{loan_id}", response_class=HTMLResponse)
def loan_detail(request: Request, record_id: str, loan_id: str):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    try:
        context = _loan_context(record, loan_id, notice=request.query_params.get("notice", ""))
    except KeyError:
        return _not_found(request, "借出记录不存在")
    return _render_templates(request, "loan.html", context)


@app.post("/app/desks/{record_id}/loans/{loan_id}/return")
async def return_route(request: Request, record_id: str, loan_id: str):
    form = await request.form()
    values = {key: str(value) for key, value in form.items()}
    values["loan_id"] = loan_id

    def render(record: dict[str, Any], error: str, status_code: int, submitted: dict[str, Any]):
        try:
            context = _loan_context(record, loan_id, error=error, values=submitted)
        except KeyError:
            return _not_found(request)
        return _render_templates(request, "loan.html", context, status_code=status_code)

    result = _mutate(request, record_id, "return", values, render)
    if result is not None:
        return result
    notice = "归还已登记，缺件待核对" if _loan_status(record_id, loan_id) == "pending" else "归还完成，配件齐套"
    return RedirectResponse(f"/app/desks/{record_id}/loans/{loan_id}?notice={quote(notice)}", status_code=303)


@app.post("/app/desks/{record_id}/loans/{loan_id}/resolve")
async def resolve_route(request: Request, record_id: str, loan_id: str):
    form = await request.form()
    values = {key: str(value) for key, value in form.items()}
    values["loan_id"] = loan_id

    def render(record: dict[str, Any], error: str, status_code: int, submitted: dict[str, Any]):
        try:
            context = _loan_context(record, loan_id, error=error, values=submitted)
        except KeyError:
            return _not_found(request)
        return _render_templates(request, "loan.html", context, status_code=status_code)

    result = _mutate(request, record_id, "resolve", values, render)
    if result is not None:
        return result
    return RedirectResponse(f"/app/desks/{record_id}/loans/{loan_id}?notice={quote('缺件核对已记录')}", status_code=303)


def _loan_status(record_id: str, loan_id: str) -> str:
    record = _load_desk(record_id)
    if record is None:
        return ""
    loan = next((item for item in result_for(state_for(record))["loans"] if item["id"] == loan_id), None)
    return loan["status"] if loan else ""


@app.get("/app/desks/{record_id}/receipt", response_class=HTMLResponse)
def receipt(request: Request, record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    context = _desk_context(record)
    context["print_mode"] = True
    return _render_templates(request, "receipt.html", context)


@app.get("/app/desks/{record_id}/history", response_class=HTMLResponse)
def history(request: Request, record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    context = _desk_context(record)
    context["history"] = context["report"]["history"]
    return _render_templates(request, "history.html", context)


def _desk_token(record: dict[str, Any]) -> str:
    return str(int((record.get("fields") or {}).get("revision", 1)))


def _drive_task(state: dict[str, Any], record: dict[str, Any], config: dict[str, str]) -> dict[str, Any]:
    def save(st: dict[str, Any], expected: int) -> None:
        review_task.save_task(st, expected)

    state = review_task.drive(state, record, build_model_client(config), config, save)
    if state["status"] == "done" and not state.get("review_id"):
        _save_completed_review(state)
        return state
    expected = int(state["version"])
    state["version"] = expected + 1
    review_task.save_task(state, expected)
    return state


def _save_completed_review(state: dict[str, Any]) -> str:
    if state.get("review_id"):
        return str(state["review_id"])
    review = dict(state.get("result") or {})
    review["revision"] = 1
    review_id = f"review-{state['task_id']}"
    store.save(
        "loan-desk-review", "reviewed", review,
        {
            "status": "reviewed", "summary": review["summary"],
            "severity_label": review["severity_label"], "desk_date": review["source"]["desk_date"],
            "source_record_id": review["source_record_id"],
        },
        review_id,
    )
    expected = int(state["version"])
    state["version"] = expected + 1
    state["review_id"] = review_id
    review_task.save_task(state, expected)
    return review_id


@app.get("/app/desks/{record_id}/review", response_class=HTMLResponse)
def review_consent(request: Request, record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    revision = int((record.get("fields") or {}).get("revision", 1))
    return _render_templates(request, "review_consent.html", {
        "rec": record, "revision": revision, "ai": settings_store.ai_view(), "error": request.query_params.get("error", ""),
    })


@app.post("/app/desks/{record_id}/review")
async def review_start(request: Request, record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    form = await request.form()
    revision = int((record.get("fields") or {}).get("revision", 1))
    if str(form.get("confirm_send") or "") not in {"yes", "on", "1"}:
        return _render_templates(request, "review_consent.html", {
            "rec": record, "revision": revision, "ai": settings_store.ai_view(),
            "error": "请先勾选发送范围确认，再开始 AI 复核。",
        }, status_code=400)
    try:
        expected = int(str(form.get("base_revision") or "0") or 0)
    except ValueError:
        return _render_templates(request, "review_consent.html", {
            "rec": record, "revision": revision, "ai": settings_store.ai_view(), "error": "页面 revision 无效，请刷新后重试。",
        }, status_code=400)
    if expected != revision:
        return _render_templates(request, "desk.html", _desk_context(
            record, error=f"页面已更新（{revision}），请刷新后再发起复核。",
        ), status_code=409)
    try:
        config = settings_store.ai_config()
        if config is None or str(form.get("config_fingerprint") or "") != review_task.config_fingerprint(config):
            return PlainTextResponse("确认页已过期；请重新打开确认页后再发送。", status_code=409)
    except SettingsError as exc:
        return _render_templates(request, "review_consent.html", {
            "rec": record, "revision": revision, "ai": settings_store.ai_view(), "error": str(exc),
        }, status_code=400)
    if config is None:
        return _render_templates(request, "review_consent.html", {
            "rec": record, "revision": revision, "ai": settings_store.ai_view(),
            "error": "尚未保存完整的 Base URL、模型名和 Key；先到模型设置完成配置。",
        }, status_code=400)
    try:
        token = _desk_token(record)
        state = review_task.new_task(record, config, f"review:{record_id}:{token}", token)
        state, _created = review_task.create_task(state)
        if state["status"] == "done":
            return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
        state = await run_in_threadpool(_drive_task, state, record, config)
        if state["status"] != "done":
            return RedirectResponse(f"/app/review-tasks/{state['task_id']}", status_code=303)
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
    except (ModelError, ReviewError, SettingsError) as exc:
        message = exc.message if isinstance(exc, ModelError) else str(exc)
        return _render_templates(request, "review_consent.html", {
            "rec": record, "revision": revision, "ai": settings_store.ai_view(), "error": message,
        }, status_code=400)


@app.get("/app/review-tasks/{task_id}", response_class=HTMLResponse)
def review_task_page(request: Request, task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return _not_found(request)
    return _render_templates(request, "review_task.html", {"task": state})


@app.post("/app/review-tasks/{task_id}/advance")
def review_task_advance(task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app/desks", status_code=303)
    record = _load_desk(str(state["run_id"]))
    config = settings_store.ai_config()
    if record is None or config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] == "done":
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
    if state["status"] in ("paused", "failed"):
        try:
            review_task.resume_task(state)
        except review_task.TaskConflict:
            pass
        state = review_task.get_task(task_id) or state

    try:
        state = _drive_task(state, record, config)
    except review_task.TaskConflict:
        state = review_task.get_task(task_id) or state
    if state["status"] == "done":
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/cancel")
def review_task_cancel(task_id: str):
    state = review_task.get_task(task_id)
    if state is not None and state["status"] in ("running", "paused", "failed"):
        try:
            review_task.cancel_task(state, int(state["version"]))
        except review_task.TaskConflict:
            pass
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/reconfirm")
def review_task_reconfirm(task_id: str, config_fingerprint: str = Form("")):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app/desks", status_code=303)
    config = settings_store.ai_config()
    if config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] != "config_changed":
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if config_fingerprint != review_task.config_fingerprint(config):
        return PlainTextResponse("确认页已过期；请重新打开任务页后再确认。", status_code=409)
    expected = int(state["version"])
    state["version"] = expected + 1
    state["status"] = "running"
    state["config_fingerprint"] = review_task.config_fingerprint(config)
    state["destination"] = review_task.destination_label(config)
    state["model_label"] = config["model"]
    state["deadline_at"] = (datetime.now(timezone.utc) + review_task.TASK_TTL).isoformat()
    state["last_error"] = ""
    review_task.save_task(state, expected)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/resume")
def review_task_resume(task_id: str):
    state = review_task.get_task(task_id)
    if state is not None:
        try:
            review_task.resume_task(state)
        except review_task.TaskConflict:
            pass
    return review_task_advance(task_id)


@app.get("/app/reviews/{review_id}.md", response_class=PlainTextResponse)
def review_md(review_id: str):
    record = _load_review(review_id)
    if record is None:
        return PlainTextResponse("复核记录不存在", status_code=404)
    return PlainTextResponse(
        review_markdown(record["fields"]), media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="loan-desk-review-{review_id}.md"'},
    )


@app.get("/app/reviews/{review_id}", response_class=HTMLResponse)
def review_page(request: Request, review_id: str):
    record = _load_review(review_id)
    if record is None:
        return _not_found(request, "复核记录不存在")
    return _render_templates(request, "review.html", _review_context(
        record,
        notice="交接班备忘录已保存" if request.query_params.get("saved") == "1" else "",
        saved=request.query_params.get("saved") == "1",
    ))


@app.post("/app/reviews/{review_id}/memo")
async def review_save_memo(request: Request, review_id: str):
    record = _load_review(review_id)
    if record is None:
        return _not_found(request, "复核记录不存在")
    form = await request.form()
    title = str(form.get("memo_title") or "").strip()[:160]
    body = str(form.get("memo_body") or "").strip()
    try:
        expected = int(str(form.get("expected_revision") or "0") or 0)
    except ValueError:
        return _render_templates(request, "review.html", _review_context(
            record, error="页面 revision 无效，请刷新后重试。",
        ), status_code=400)
    if not title or not body:
        return _render_templates(request, "review.html", _review_context(
            record, error="备忘录标题和正文都不能为空。",
        ), status_code=400)
    fields = dict(record.get("fields") or {})
    memo = dict(fields.get("memo") or {})
    memo["title"] = title
    memo["body"] = body[:6000]
    memo["edited_at"] = datetime.now().astimezone().isoformat()
    fields["memo"] = memo
    result = dict(record.get("result") or {})
    result["memo_title"] = title
    try:
        store.update_fields(review_id, fields, result, "reviewed", expected_revision=expected)
    except RevisionConflict as exc:
        fresh = _load_review(review_id)
        if fresh is None:
            return _not_found(request, "复核记录不存在")
        fresh_fields = dict(fresh.get("fields") or {})
        fresh_memo = dict(fresh_fields.get("memo") or {})
        fresh_memo["title"] = title
        fresh_memo["body"] = body[:6000]
        fresh_fields["memo"] = fresh_memo
        return _render_templates(request, "review.html", _review_context(
            fresh, fields=fresh_fields,
            error=f"页面已更新（{exc.current}），本次编辑已保留；可直接再次保存。",
            conflict=True,
        ), status_code=409)
    return RedirectResponse(f"/app/reviews/{review_id}?saved=1", status_code=303)


@app.get("/app/desks/{record_id}/receipt.csv", response_class=PlainTextResponse)
def receipt_csv(record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return PlainTextResponse("记录不存在", status_code=404)
    state = state_for(record)
    return PlainTextResponse(export_loans_csv(state), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="loan-desk-{record_id}.csv"'})


@app.get("/app/desks/{record_id}/receipt.md", response_class=PlainTextResponse)
def receipt_md(record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return PlainTextResponse("记录不存在", status_code=404)
    return PlainTextResponse(export_markdown(state_for(record)), media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="loan-desk-{record_id}.md"'})


@app.get("/app/desks/{record_id}/queue.csv", response_class=PlainTextResponse)
def queue_csv(record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return PlainTextResponse("记录不存在", status_code=404)
    return PlainTextResponse(export_queue_csv(state_for(record)), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="loan-desk-{record_id}-queue.csv"'})


@app.get("/app/desks/{record_id}/assets.csv", response_class=PlainTextResponse)
def assets_csv(record_id: str):
    record = _load_desk(record_id)
    if record is None:
        return PlainTextResponse("记录不存在", status_code=404)
    return PlainTextResponse(export_assets_csv(state_for(record)), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="loan-desk-{record_id}-assets.csv"'})


@app.get("/app/desks/{record_id}/scan")
def scan_asset(request: Request, record_id: str, code: str = ""):
    record = _load_desk(record_id)
    if record is None:
        return _not_found(request)
    if not code.strip():
        return RedirectResponse(f"/app/desks/{record_id}/assets?error={quote('请输入设备编号或扫码内容')}", status_code=303)
    asset = asset_by_code(state_for(record), code)
    if asset is None:
        return RedirectResponse(f"/app/desks/{record_id}/assets?error={quote('没有找到这台设备')}&q={quote(code)}", status_code=303)
    return RedirectResponse(f"/app/desks/{record_id}/assets/{asset['id']}?notice={quote('已定位设备')}", status_code=303)


@app.get("/app/records", response_class=HTMLResponse)
def record_list(request: Request):
    sessions = store.list("loan-desk-session", 40)
    legacy = store.list("loan-desk", 12)
    return _render_templates(request, "records.html", {"sessions": sessions, "legacy": legacy})


@app.get("/app/records/{record_id}.csv", response_class=PlainTextResponse)
def export_csv(record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    content = rec["result"].get("artifact", {}).get("content", "")
    if not content:
        rows = [{"label": m["label"], "value": m["value"]} for m in rec["result"].get("metrics", [])]
        out = io.StringIO()
        w = csv.DictWriter(out, fieldnames=["label", "value"])
        w.writeheader()
        w.writerows(rows)
        content = out.getvalue()
    return PlainTextResponse(content, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{record_id}.csv"'})


@app.get("/app/records/{record_id}.md", response_class=PlainTextResponse)
def export_md(record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    lines = [f"# {rec['result']['title']}", "", rec["result"].get("summary", ""), ""]
    for section in rec["result"].get("sections", []):
        lines += [f"## {section['heading']}", ""]
        if section.get("type") == "table":
            lines.append("| " + " | ".join(section["columns"]) + " |")
            lines.append("| " + " | ".join("---" for _ in section["columns"]) + " |")
            for row in section["rows"]:
                lines.append("| " + " | ".join(str(value) for value in row) + " |")
        elif section.get("type") == "list":
            for item in section.get("items", []):
                lines.append(f"- {item}")
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{record_id}.md"'})


@app.get("/app/records/{record_id}", response_class=HTMLResponse)
def record_detail(request: Request, record_id: str):
    record = store.get(record_id)
    if record is None:
        return _not_found(request)
    if record["kind"] == "loan-desk-session":
        return RedirectResponse(f"/app/desks/{record_id}", status_code=303)
    return _render_templates(request, "record.html", {"rec": record})


@app.get("/app/assistant")
def assistant_page(request: Request):
    latest = store.list("loan-desk-session", 1)
    return _render_templates(request, "assistant.html", {
        "p": PRODUCT, "ai": settings_store.ai_view(), "text": "", "proposal": None, "draft_id": "",
        "error": "", "latest": latest[0] if latest else None,
    })


@app.post("/app/assistant")
def assistant_run(request: Request, text: str = Form("")):
    ai = settings_store.ai_view()
    latest = store.list("loan-desk-session", 1)
    try:
        draft = _save_draft(text)
    except SettingsError as exc:
        return _render_templates(request, "assistant.html", {
            "p": PRODUCT, "ai": ai, "text": text, "proposal": None, "draft_id": "", "error": str(exc),
            "latest": latest[0] if latest else None,
        })
    except ModelError as exc:
        return _render_templates(request, "assistant.html", {
            "p": PRODUCT, "ai": ai, "text": text, "proposal": None, "draft_id": "", "error": exc.message,
            "latest": latest[0] if latest else None,
        })
    return _render_templates(request, "assistant.html", {
        "p": PRODUCT, "ai": ai, "text": text, "proposal": draft, "draft_id": draft["draft_id"], "error": "",
        "latest": latest[0] if latest else None,
    })


@app.get("/app/me", response_class=HTMLResponse)
def me(request: Request):
    return _render_templates(request, "me.html", {"settings": load_settings()})


@app.get("/app/settings")
def settings_page(request: Request, saved: int = 0):
    return _render_templates(request, "settings.html", {
        "p": PRODUCT, "settings": load_settings(), "ai": settings_store.ai_view(), "saved": bool(saved),
    })


@app.post("/app/settings")
def save_profile(display_name: str = Form("林师傅"), unit: str = Form("件")):
    save_settings(display_name, unit)
    return RedirectResponse("/app/settings?saved=1", status_code=303)


@app.get("/app/settings/ai")
def ai_settings_page(request: Request, saved: int = 0):
    return _render_templates(request, "settings_ai.html", {"p": PRODUCT, "ai": settings_store.ai_view(), "error": "", "saved": bool(saved)})


@app.post("/app/settings/ai")
def save_ai(base_url: str = Form(""), model: str = Form(""), api_key: str = Form("")):
    settings_store.save_ai(base_url, model, api_key)
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.post("/app/settings/ai/test")
def test_ai(request: Request):
    config = settings_store.ai_config()
    if config is None:
        return _render_templates(request, "settings_ai.html", {"p": PRODUCT, "ai": settings_store.ai_view(), "error": "先保存 Base URL、模型名和 Key，再测试", "saved": False})
    try:
        build_model_client(config).test_connection()
    except (ModelError, SettingsError) as exc:
        message = exc.message if isinstance(exc, ModelError) else str(exc)
        settings_store.mark_test(False, message)
        return _render_templates(request, "settings_ai.html", {"p": PRODUCT, "ai": settings_store.ai_view(), "error": message, "saved": False})
    settings_store.mark_test(True)
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.post("/app/settings/ai/delete-key")
def delete_ai_key():
    settings_store.delete_key()
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request):
    return _render_templates(request, "help.html", {"p": PRODUCT, "settings": load_settings()})


