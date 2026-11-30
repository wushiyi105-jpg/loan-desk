"""应用用例：每日借还台、预约、借出、归还核对和缺件复核。"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from loan_desk.domain.desk import (
    DomainError,
    add_asset,
    add_reservation,
    build_report,
    cancel_reservation,
    checkout,
    empty_state,
    resolve_loan,
    return_loan,
    seed_state,
    validate_state,
)
from loan_desk.domain.reconcile import run as legacy_run


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="minutes")


def _state_from_record(record: dict[str, Any]) -> dict[str, Any]:
    fields = record.get("fields") or {}
    return validate_state(fields.get("state") or empty_state())


def make_desk(state: dict[str, Any], record_id: str = "") -> dict[str, Any]:
    state = validate_state(state)
    result = build_report(state)
    return {
        "id": record_id or uuid4().hex[:12],
        "kind": "loan-desk-session",
        "status": result["status"],
        "created_at": _now(),
        "fields": {"state": state, "revision": 1},
        "result": result,
        "summary": result["summary"],
    }


def create_desk(mode: str, desk_date: str = "", record_id: str = "") -> dict[str, Any]:
    if mode == "sample":
        return make_desk(seed_state(desk_date or "2026-11-30"), record_id)
    if mode == "blank":
        return make_desk(empty_state(desk_date), record_id)
    raise DomainError(f"未知建单方式：{mode}")


def state_for(record: dict[str, Any]) -> dict[str, Any]:
    return _state_from_record(record)


def result_for(state: dict[str, Any]) -> dict[str, Any]:
    return build_report(validate_state(state))


def apply_action(state: dict[str, Any], action: str, fields: dict[str, Any], actor: str = "") -> dict[str, Any]:
    actor = actor.strip() or "本机管理员"
    if action == "asset":
        return add_asset(state, fields)
    if action == "reserve":
        return add_reservation(state, fields)
    if action == "cancel":
        return cancel_reservation(state, str(fields.get("reservation_id") or ""))
    if action == "checkout":
        at = str(fields.get("at") or "").strip() or _now()
        fields = {**fields, "at": at, "by": actor}
        return checkout(state, fields)
    if action == "return":
        loan = next((item for item in state.get("loans", []) if item["id"] == fields.get("loan_id")), None)
        if loan is None:
            raise DomainError("借出记录不存在")
        actuals = []
        for index, item in enumerate(loan["kit"]):
            actuals.append(int(str(fields.get(f"item_{index}", item["qty"])) or item["qty"]))
        return return_loan(
            state, str(fields.get("loan_id") or ""), actuals,
            str(fields.get("at") or "").strip() or _now(), actor, str(fields.get("note") or ""),
        )
    if action == "resolve":
        return resolve_loan(
            state, str(fields.get("loan_id") or ""), str(fields.get("decision") or ""),
            actor, str(fields.get("at") or "").strip() or _now(), str(fields.get("note") or ""),
        )
    raise DomainError(f"未知写入动作：{action}")


def execute(fields: dict[str, Any]) -> dict[str, Any]:
    """v0.1.1 的 CSV 对账入口；保留兼容旧记录与 CLI 调用。"""
    result = legacy_run(fields)
    return {
        "id": uuid4().hex[:12],
        "kind": "loan-desk",
        "status": result.get("status", "ok"),
        "created_at": _now(),
        "fields": fields,
        "result": result,
        "summary": result.get("summary", ""),
    }


__all__ = [
    "execute", "create_desk", "state_for", "result_for", "apply_action", "make_desk", "DomainError",
]
