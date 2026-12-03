"""AI 借还复核：判断、解释、交接班备忘录，以及读取工具结果的有限规划。

模型只读应用层整理过的设备状态、借出单、缺件和预约冲突。设备状态、
可借空档、归还缺件和 revision 由领域层计算；工具不接受任意路径、SQL
或未登记的设备/借出单。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from loan_desk.domain.desk import build_report, validate_state
from loan_desk.ports.model_client import ModelClient, ModelError

MAX_STEPS = 5
MAX_TEXT = 6000
LIMITS = "只依据本机今日借还台账和领域层校验结果，不验证设备实际位置、配件真实数量、扫码结果、现场照片或借用人身份。"
ALLOWED_TOOLS = {
    "desk_context": "读取今日设备数、待交接/借用中/逾期/待核对/冲突数量和摘要；无参数。",
    "attention_loans": "读取需要跟进的逾期、缺件待核对、临近应还借出单和预约冲突；无参数。",
    "asset_context": "读取一台设备的配件、状态、当前借出和预约；参数只能是台账里的 asset_id。",
    "loan_context": "读取一笔借出单的配件点清、缺件和检查记录；参数只能是台账里的 loan_id。",
    "handover_basis": "读取交接规则、优先顺序和处置依据；无参数。",
    "finish": "资料足够时结束规划；无参数。",
}
LOAN_FIELDS = {
    "status",
    "status_label",
    "overdue",
    "due_label",
    "checked_out_label",
    "returned_label",
    "missing_count",
    "missing_items",
    "kit_total",
    "kit_returned",
    "can_return",
    "can_resolve",
    "attention_reason",
}
ASSET_FIELDS = {
    "status",
    "status_label",
    "kit_count",
    "active_loan_id",
    "missing_count",
    "reservation_count",
    "conflict",
    "location",
}


class ReviewError(ValueError):
    """用户可读的复核失败；页面保留原台单并给重试入口。"""


class Citation(BaseModel):
    source: str = Field(default="", max_length=120)
    label: str = Field(default="", max_length=160)
    value: str = Field(default="", max_length=240)


class Judgment(BaseModel):
    severity: Literal["none", "low", "medium", "high"]
    categories: list[str] = Field(default_factory=list, max_length=8)
    rationale: str = Field(min_length=1, max_length=2000)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainties: list[str] = Field(default_factory=list, max_length=8)


class Explanation(BaseModel):
    summary: str = Field(min_length=1, max_length=2000)
    points: list[str] = Field(default_factory=list, max_length=8)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainty: str = Field(default="", max_length=600)


class Memo(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=MAX_TEXT)
    citations: list[Citation] = Field(default_factory=list, max_length=12)


class PlanDecision(BaseModel):
    action: str = Field(min_length=1, max_length=40)
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=600)


def _text(value: Any, limit: int = 240) -> str:
    return str(value if value is not None else "")[:limit]


def _label_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item)[:160] for item in value]


def _missing_items(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    rows: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            rows.append(str(item)[:160])
            continue
        name = _text(item.get("name"), 80)
        qty = int(item.get("qty") or 0)
        actual = int(item.get("actual") or 0)
        expected = int(item.get("expected") or qty + actual)
        rows.append(f"{name} 应还 {expected} 实还 {actual} 缺 {qty}")
    return rows


def _loan_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    now = datetime.fromisoformat(report["as_of"])
    rows: list[dict[str, Any]] = []
    for loan in report["loans"]:
        due = datetime.fromisoformat(loan["due_at"])
        minutes = int((due - now).total_seconds() // 60)
        due_soon = loan["status"] == "out" and not loan["overdue"] and 0 <= minutes <= 120
        if loan["status"] == "pending":
            reason = "缺件待核对"
        elif loan["overdue"]:
            reason = "已逾期"
        elif due_soon:
            reason = "两小时内应还"
        else:
            reason = ""
        rows.append(
            {
                "loan_id": _text(loan.get("id"), 40),
                "asset_id": _text(loan.get("asset_id"), 40),
                "asset_code": _text(loan.get("asset_code"), 40),
                "asset_name": _text(loan.get("asset_name"), 80),
                "status": _text(loan.get("status"), 20),
                "status_label": _text(loan.get("status_label"), 40),
                "overdue": bool(loan.get("overdue")),
                "due_label": _text(loan.get("due_label"), 40),
                "checked_out_label": _text(loan.get("checked_out_label"), 40),
                "returned_label": _text(loan.get("returned_label"), 40),
                "missing_count": int(loan.get("missing_count") or 0),
                "missing_items": _missing_items(loan.get("missing")),
                "kit_total": int(loan.get("kit_total") or 0),
                "kit_returned": int(loan.get("kit_returned") or 0),
                "can_return": bool(loan.get("can_return")),
                "can_resolve": bool(loan.get("can_resolve")),
                "attention_reason": reason,
                "attention": bool(reason),
                "kit": [
                    {
                        "name": _text(item.get("name"), 80),
                        "qty": int(item.get("qty") or 0),
                        "returned_qty": int(item.get("returned_qty") or 0),
                    }
                    for item in loan.get("kit", [])
                    if isinstance(item, dict)
                ],
                "checks": [
                    {
                        "phase": _text(check.get("phase"), 20),
                        "at": _text(check.get("at"), 40),
                        "result": _text(check.get("result"), 20),
                    }
                    for check in loan.get("checks", [])
                    if isinstance(check, dict)
                ],
            }
        )
    return rows


def _reservation_summary(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    return {
        "id": _text(raw.get("id"), 40),
        "status": _text(raw.get("status"), 20),
        "status_label": _text(raw.get("status_label"), 40),
        "start_label": _text(raw.get("start_label"), 40),
        "end_label": _text(raw.get("end_label"), 40),
        "conflict": bool(raw.get("conflict")),
    }


def _asset_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for asset in report["assets"]:
        rows.append(
            {
                "asset_id": _text(asset.get("id"), 40),
                "code": _text(asset.get("code"), 40),
                "name": _text(asset.get("name"), 80),
                "category": _text(asset.get("category"), 40),
                "location": _text(asset.get("location"), 80),
                "status": _text(asset.get("status"), 20),
                "status_label": _text(asset.get("status_label"), 40),
                "kit": [
                    {"name": _text(item.get("name"), 80), "qty": int(item.get("qty") or 0)}
                    for item in asset.get("kit", [])
                    if isinstance(item, dict)
                ],
                "kit_count": int(asset.get("kit_count") or 0),
                "active_loan_id": _text(asset.get("active_loan_id"), 40),
                "missing_count": int(asset.get("missing_count") or 0),
                "reservation_count": int(asset.get("reservation_count") or 0),
                "current_reservation": _reservation_summary(asset.get("current_reservation")),
                "next_reservation": _reservation_summary(asset.get("next_reservation")),
                "conflict": asset.get("status") == "conflict",
            }
        )
    return rows


def _conflict_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pair in report.get("conflicts", []):
        left = pair.get("left") or {}
        right = pair.get("right") or {}
        rows.append(
            {
                "asset_id": _text(pair.get("asset_id"), 40),
                "asset_code": _text(pair.get("asset_code"), 40),
                "asset_name": _text(pair.get("asset_name"), 80),
                "left_reservation_id": _text(left.get("id"), 40),
                "right_reservation_id": _text(right.get("id"), 40),
                "left_range": _text(pair.get("left_range"), 40),
                "right_range": _text(pair.get("right_range"), 40),
                "summary": (
                    f"{_text(pair.get('asset_code'), 40)} 有两条预约重叠："
                    f"{_text(pair.get('left_range'), 40)} / {_text(pair.get('right_range'), 40)}"
                ),
            }
        )
    return rows


def _handover_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in report.get("handover", []):
        rows.append(
            {
                "asset_id": _text(row.get("asset_id"), 40),
                "asset_code": _text(row.get("asset_code"), 40),
                "asset_name": _text(row.get("asset_name"), 80),
                "reservation_id": _text(row.get("reservation_id"), 40),
                "start_label": _text(row.get("start_label"), 40),
                "end_label": _text(row.get("end_label"), 40),
                "waiting": _text(row.get("waiting"), 40),
                "blocked": bool(row.get("blocked")),
            }
        )
    return rows


def build_context(record: dict[str, Any]) -> dict[str, Any]:
    """只发送复核所需的设备与借出字段；联系方式、借用人、用途和备注原文不进模型。"""
    fields = record.get("fields") or {}
    try:
        state = validate_state(fields.get("state") or {})
    except ValueError as exc:
        raise ReviewError(f"今日借还数据不完整，先回台单修复：{exc}") from exc
    report = build_report(state)
    loans = _loan_rows(report)
    assets = _asset_rows(report)
    conflicts = _conflict_rows(report)
    handovers = _handover_rows(report)
    active = [loan for loan in loans if loan["status"] in {"out", "pending"}]
    pending = [loan for loan in loans if loan["status"] == "pending"]
    overdue = [loan for loan in loans if loan["overdue"]]
    due_soon = [loan for loan in loans if loan["attention_reason"] == "两小时内应还"]
    counts = {
        "assets": int(report.get("asset_count") or 0),
        "available": int(report.get("available_count") or 0),
        "handover": len(handovers),
        "active": len(active),
        "out": len([loan for loan in loans if loan["status"] == "out"]),
        "overdue": len(overdue),
        "pending": len(pending),
        "due_soon": len(due_soon),
        "conflicts": len(conflicts),
        "attention_loans": len([loan for loan in loans if loan["attention"]]),
    }
    metrics = [
        {
            "label": _text(item.get("label"), 40),
            "value": _text(item.get("value"), 80),
            "tone": _text(item.get("tone"), 20),
        }
        for item in report.get("metrics", [])
    ]
    return {
        "record_id": _text(record.get("id"), 40),
        "title": _text(report.get("title", "今日借还台"), 160),
        "desk_date": _text(report.get("desk_date"), 40),
        "site": _text(report.get("site"), 80),
        "status": _text(report.get("status"), 20),
        "status_label": _text(report.get("status_label"), 40),
        "summary": _text(report.get("summary"), 2000),
        "as_of": _text(report.get("as_of"), 80),
        "as_of_label": _text(report.get("as_of_label"), 40),
        "source": {
            "desk_date": _text(report.get("desk_date"), 40),
            "record_id": _text(record.get("id"), 40),
            "revision": int(fields.get("revision", 1) or 1),
        },
        "loans": loans,
        "assets": assets,
        "conflicts": conflicts,
        "handovers": handovers,
        "metrics": metrics,
        "counts": counts,
        "allowed_tools": ALLOWED_TOOLS,
        "limits": LIMITS,
    }


def _tool_desk_context(context: dict[str, Any]) -> dict[str, Any]:
    counts = context["counts"]
    attention_ids = [loan["loan_id"] for loan in context["loans"] if loan["attention"]]
    return {
        "title": context["title"],
        "desk_date": context["desk_date"],
        "site": context["site"],
        "status": context["status"],
        "status_label": context["status_label"],
        "summary": context["summary"],
        "as_of_label": context["as_of_label"],
        "metrics": context["metrics"],
        "counts": counts,
        "attention_loan_ids": attention_ids,
        "handover_reservation_ids": [row["reservation_id"] for row in context["handovers"]],
        "conflict_asset_ids": [row["asset_id"] for row in context["conflicts"]],
        "quick_summary": (
            f"{counts['assets']} 台设备，{counts['handover']} 台待交接，"
            f"{counts['out']} 台借用中，{counts['overdue']} 台逾期，"
            f"{counts['pending']} 台待核对，{counts['conflicts']} 组预约冲突。"
        ),
    }


def _tool_attention_loans(context: dict[str, Any]) -> dict[str, Any]:
    rows = [loan for loan in context["loans"] if loan["attention"]]
    rank = {"pending": 0, "overdue": 1, "due_soon": 2}
    rows.sort(key=lambda item: (rank.get(item["attention_reason"], 3), item["due_label"], item["loan_id"]))
    return {
        "loans": rows,
        "conflicts": context["conflicts"],
        "count": len(rows),
        "conflict_count": len(context["conflicts"]),
        "primary_loan_id": rows[0]["loan_id"] if rows else "",
        "primary_conflict_asset_id": context["conflicts"][0]["asset_id"] if context["conflicts"] else "",
        "summary": (
            f"{len(rows)} 笔借出需要跟进，{len(context['conflicts'])} 组预约冲突；"
            + ("先看 " + "、".join(item["loan_id"] for item in rows[:3]) if rows else "没有逾期或待核对借出。")
        ),
        "limits": LIMITS,
    }


def _tool_asset_context(context: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    if set(args) - {"asset_id"}:
        raise ReviewError("asset_context 只接受 asset_id 参数")
    asset_id = _text(args.get("asset_id"), 40).strip()
    if not asset_id:
        raise ReviewError("asset_context 需要台账里的 asset_id")
    asset = next((item for item in context["assets"] if item["asset_id"] == asset_id), None)
    if asset is None:
        raise ReviewError("设备不在今日台账中，不能读取任意记录")
    active = next((loan for loan in context["loans"] if loan["loan_id"] == asset["active_loan_id"]), None)
    summary = f"{asset['code']} {asset['name']}：{asset['status_label']}"
    if active and active["attention_reason"]:
        summary += f"；{active['loan_id']} {active['attention_reason']}"
    if asset["conflict"]:
        summary += "；有预约重叠，先取消一条"
    return {
        **asset,
        "active_loan": active,
        "summary": summary,
        "meaning": "设备状态、当前借出和预约来自领域层，不是模型判断。",
    }


def _tool_loan_context(context: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    if set(args) - {"loan_id"}:
        raise ReviewError("loan_context 只接受 loan_id 参数")
    loan_id = _text(args.get("loan_id"), 40).strip()
    if not loan_id:
        raise ReviewError("loan_context 需要台账里的 loan_id")
    loan = next((item for item in context["loans"] if item["loan_id"] == loan_id), None)
    if loan is None:
        raise ReviewError("借出单不在今日台账中，不能读取任意记录")
    summary = f"{loan['loan_id']} {loan['asset_code']} {loan['asset_name']}：{loan['status_label']}"
    if loan["missing_items"]:
        summary += "；缺件 " + "；".join(loan["missing_items"])
    if loan["attention_reason"]:
        summary += f"；{loan['attention_reason']}"
    return {
        **loan,
        "summary": summary,
        "meaning": "配件应还/实还和缺件来自领域层；核对应以现场点数为准。",
    }


def _tool_handover_basis(context: dict[str, Any]) -> dict[str, Any]:
    counts = context["counts"]
    attention = [loan for loan in context["loans"] if loan["attention"]]
    actions: list[str] = []
    if context["conflicts"]:
        actions.append("先处理预约冲突：同一设备的重叠预约必须取消一条，才可交接。")
    if counts["pending"]:
        actions.append("缺件待核对逐笔选择已找回或确认遗失，不能直接把缺件写成完成。")
    if counts["overdue"]:
        actions.append("逾期借出先联系借用人或登记归还，保留应还时间和逾期状态。")
    if counts["handover"]:
        actions.append("待交接按预约开始时间排序，核对配件后再生成交接签收。")
    if counts["due_soon"]:
        actions.append("两小时内应还的借出提前提醒，避免下一预约没有设备。")
    if not actions and counts["out"]:
        actions.append("借用中设备按应还时间跟进；当前没有逾期、缺件或冲突。")
    if not actions:
        actions.append("今天没有待处理设备；保留台单并等待下一次借还。")
    safe = (
        not context["conflicts"]
        and not counts["pending"]
        and not counts["overdue"]
        and not counts["handover"]
        and not counts["out"]
    )
    return {
        "counts": counts,
        "attention_loans": attention,
        "conflicts": context["conflicts"],
        "handovers": context["handovers"],
        "rules": (
            "同一设备不能同时有两笔未归还借出；交接必须走已确认预约且不越过预约结束；"
            "归还按配件逐项点数，少于应还进入待核对，只有 found/lost 复核才关闭；"
            "预约冲突必须先取消一条。"
        ),
        "safe_to_close_all": safe,
        "actions": actions,
        "limits": LIMITS,
        "summary": (
            f"{len(attention)} 笔借出需要跟进，{counts['conflicts']} 组冲突，"
            f"{counts['handover']} 台待交接；先处理逾期和缺件。"
            if attention or counts["conflicts"] or counts["handover"]
            else "没有逾期、缺件、冲突或待交接；保留台单并继续跟进借用中设备。"
        ),
    }


def execute_tool(name: str, args: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    if name not in ALLOWED_TOOLS:
        raise ReviewError(f"未登记的工具：{name}")
    if not isinstance(args, dict):
        raise ReviewError("工具参数必须是对象")
    if name == "finish":
        return {"summary": "规划结束", "finished": True}
    if name not in {"asset_context", "loan_context"} and args:
        raise ReviewError(f"{name} 不接受参数")
    if name == "desk_context":
        return _tool_desk_context(context)
    if name == "attention_loans":
        return _tool_attention_loans(context)
    if name == "asset_context":
        return _tool_asset_context(context, args)
    if name == "loan_context":
        return _tool_loan_context(context, args)
    if name == "handover_basis":
        return _tool_handover_basis(context)
    raise ReviewError(f"未登记的工具：{name}")


def _as_text(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        if not value:
            return "无"
        return "；".join(str(item) for item in value)
    return str(value)


def _resolve_source(
    context: dict[str, Any],
    history: list[dict[str, Any]],
    source: str,
) -> tuple[str, str] | None:
    source = source.strip()
    if source == "summary":
        return "今日摘要", context["summary"]
    if source.startswith("metric:"):
        label = source.split(":", 1)[1]
        metric = next((item for item in context["metrics"] if item["label"] == label), None)
        if metric is None:
            return None
        return f"指标 · {label}", metric["value"]
    if source.startswith("loan:"):
        rest = source.split(":", 1)[1]
        if "." not in rest:
            return None
        loan_id, field = rest.rsplit(".", 1)
        loan = next((item for item in context["loans"] if item["loan_id"] == loan_id), None)
        if loan is None or field not in LOAN_FIELDS:
            return None
        return f"借出 · {loan_id} · {field}", _as_text(loan[field])
    if source.startswith("asset:"):
        rest = source.split(":", 1)[1]
        if "." not in rest:
            return None
        asset_id, field = rest.rsplit(".", 1)
        asset = next((item for item in context["assets"] if item["asset_id"] == asset_id), None)
        if asset is None or field not in ASSET_FIELDS:
            return None
        return f"设备 · {asset_id} · {field}", _as_text(asset[field])
    if source.startswith("tool:"):
        try:
            step_no = int(source.split(":", 1)[1])
        except ValueError:
            return None
        step = next((item for item in history if int(item.get("step", 0)) == step_no), None)
        if step is None or step.get("error"):
            return None
        return f"工具 {step['tool']} 第 {step_no} 步", str(step.get("summary") or "")[:200]
    return None


def _normalize_citations(
    context: dict[str, Any],
    history: list[dict[str, Any]],
    raw: list[Citation],
) -> tuple[list[dict[str, str]], list[str]]:
    citations: list[dict[str, str]] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for citation in raw:
        source = citation.source.strip()
        if not source or source in seen:
            continue
        resolved = _resolve_source(context, history, source)
        if resolved is None:
            dropped.append(source)
            continue
        label, value = resolved
        citations.append({"source": source, "label": label, "value": value})
        seen.add(source)
    return citations, dropped


SEVERITY_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}


def _floor(context: dict[str, Any]) -> str:
    counts = context["counts"]
    if counts["overdue"] or counts["pending"] or counts["conflicts"]:
        return "high"
    if counts["handover"] or counts["due_soon"]:
        return "medium"
    if counts["out"]:
        return "low"
    return "none"


def _parse_judgment(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        judgment = Judgment.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型判断字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, judgment.citations)
    counts = context["counts"]
    floor = _floor(context)
    severity: str = judgment.severity
    if SEVERITY_RANK[severity] < SEVERITY_RANK[floor]:
        severity = floor
    uncertainties = [str(item)[:400] for item in judgment.uncertainties] + [f"来源未定位：{item}" for item in dropped]
    if counts["pending"] or counts["overdue"] or counts["conflicts"]:
        note = (
            f"当前仍有 {counts['pending']} 笔缺件待核对、{counts['overdue']} 笔逾期、"
            f"{counts['conflicts']} 组预约冲突，不能当作已清台"
        )
        if not any("待核对" in item or "逾期" in item or "冲突" in item for item in uncertainties):
            uncertainties.append(note)
    if not any("实际位置" in item or "现场" in item for item in uncertainties):
        uncertainties.append(LIMITS)
    return {
        "severity": severity,
        "categories": [str(item)[:60] for item in judgment.categories],
        "rationale": judgment.rationale,
        "citations": citations,
        "uncertainties": uncertainties,
    }


def _parse_explanation(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        explanation = Explanation.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型解释字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, explanation.citations)
    counts = context["counts"]
    fact = (
        f"领域层结果：{counts['assets']} 台设备，{counts['handover']} 台待交接，"
        f"{counts['out']} 台借用中，{counts['overdue']} 台逾期，"
        f"{counts['pending']} 台待核对，{counts['conflicts']} 组预约冲突；"
        f"当前可用 {counts['available']} 台。"
    )
    points = [fact] + [str(item)[:500] for item in explanation.points]
    uncertainty = explanation.uncertainty
    if dropped:
        uncertainty = (uncertainty + "；" if uncertainty else "") + f"来源未定位：{', '.join(dropped)}"
    if not uncertainty:
        uncertainty = LIMITS
    return {
        "summary": explanation.summary,
        "points": points,
        "citations": citations,
        "uncertainty": uncertainty,
    }


def _append_block(body: str, text: str) -> str:
    if not text or text in body:
        return body
    room = MAX_TEXT - len(text) - 2
    if room <= 0:
        return text[:MAX_TEXT]
    return (body[:room].rstrip() + "\n\n" + text).strip()


def _parse_memo(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        memo = Memo.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型生成字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, memo.citations)
    body = memo.body.strip()
    if not body:
        raise ReviewError("模型没有生成可保存的交接班备忘录")
    counts = context["counts"]
    attention = [loan for loan in context["loans"] if loan["attention"]]
    pending_notice = ""
    if counts["pending"] or counts["overdue"] or counts["conflicts"] or counts["handover"]:
        parts: list[str] = []
        for loan in attention[:4]:
            detail = loan["attention_reason"]
            if loan["missing_items"]:
                detail += "（" + "；".join(loan["missing_items"]) + "）"
            parts.append(f"{loan['loan_id']} {loan['asset_code']} {detail}")
        if counts["conflicts"]:
            parts.append(f"{counts['conflicts']} 组预约冲突待取消一条")
        pending_notice = f"待处理：{'；'.join(parts)}。处理前不要把台单当作已清台。"
    elif counts["due_soon"]:
        pending_notice = f"待核实：{counts['due_soon']} 笔借出两小时内应还，交班前确认归还安排。"
    if pending_notice:
        body = _append_block(body, pending_notice)
    body = _append_block(body, f"复核边界：{LIMITS}")
    return {
        "title": memo.title,
        "body": body,
        "citations": citations,
        "dropped_sources": dropped,
        "pending_notice": pending_notice,
        "saved_at": "",
        "edited_at": "",
    }


def run_review(
    record: dict[str, Any], client: ModelClient, model_label: str = "", tool_executor: Callable[..., Any] | None = None
) -> dict[str, Any]:
    tool_call = tool_executor or execute_tool

    context = build_context(record)
    first = tool_call("desk_context", {}, context)
    history: list[dict[str, Any]] = [
        {
            "step": 1,
            "tool": "desk_context",
            "args": {},
            "summary": first["quick_summary"],
            "result": first,
        }
    ]
    stop_reason = "max_steps"
    for step_no in range(2, MAX_STEPS + 1):
        try:
            raw = client.plan_trace(context, history)
            decision = PlanDecision.model_validate(raw)
        except ModelError:
            raise
        except ValidationError:
            stop_reason = "invalid_action"
            break
        if decision.action == "finish":
            stop_reason = "finished"
            history.append(
                {
                    "step": step_no,
                    "tool": "finish",
                    "args": {},
                    "summary": decision.reason or "模型判断资料已足够，结束规划",
                    "result": {},
                }
            )
            break
        key_args = json.dumps(decision.args, ensure_ascii=False, sort_keys=True)
        if any(
            item["tool"] == decision.action
            and json.dumps(item.get("args", {}), ensure_ascii=False, sort_keys=True) == key_args
            for item in history
        ):
            stop_reason = "duplicate_action"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": "重复调用同一工具和参数，已停止",
                    "summary": "重复动作，已停止",
                }
            )
            break
        try:
            tool_result = tool_call(decision.action, decision.args, context)
        except ReviewError as exc:
            stop_reason = "tool_error"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": str(exc),
                    "summary": f"工具失败：{exc}",
                }
            )
            continue
        history.append(
            {
                "step": step_no,
                "tool": decision.action,
                "args": decision.args,
                "summary": str(tool_result.get("summary") or "工具返回结果"),
                "result": tool_result,
            }
        )
    judgment = _parse_judgment(client.judge_trace(context, history), context, history)
    explanation = _parse_explanation(client.explain_trace(context, history, judgment), context, history)
    memo = _parse_memo(client.generate_memo(context, history, judgment, explanation), context, history)
    severity_label = {
        "none": "无风险",
        "low": "低风险",
        "medium": "中风险",
        "high": "高风险",
    }.get(judgment["severity"], judgment["severity"])
    return {
        "mode": "loan-review",
        "source_record_id": context["record_id"],
        "source_revision": context["source"]["revision"],
        "source": context["source"],
        "title": f"借还复核 · {context['desk_date']}",
        "status": context["status"],
        "status_label": context["status_label"],
        "revision": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model_label": model_label,
        "sent_scope": {
            "fields": "台单 ID、日期、设备数/待交接/借用中/逾期/待核对/冲突指标、逐设备状态与预约时段、逐借出单配件与缺件、工具返回",
            "excluded": "借用人姓名、联系方式、用途、备注原文、照片、模型 Key、设置文件、原始表单和服务器路径",
        },
        "judgment": judgment,
        "explanation": explanation,
        "memo": memo,
        "tool_trace": history,
        "stop_reason": stop_reason,
        "severity_label": severity_label,
        "metrics": context["metrics"],
        "counts": context["counts"],
        "summary": f"{severity_label} · {judgment['rationale'][:80]}",
    }


def review_markdown(review: dict[str, Any]) -> str:
    memo = review.get("memo") or {}
    judgment = review.get("judgment") or {}
    explanation = review.get("explanation") or {}
    lines = [
        f"# {memo.get('title', '交接班备忘录')}",
        "",
        f"- 源台单：{review.get('source_record_id', '')}",
        f"- 台单日期：{(review.get('source') or {}).get('desk_date', '')}",
        f"- 判断：{review.get('severity_label', '')}",
        f"- 设备状态：{review.get('status_label', '')}",
        "",
        "## 判断",
        "",
        str(judgment.get("rationale", "")),
        "",
    ]
    for item in judgment.get("uncertainties", []):
        lines.append(f"- 待核实：{item}")
    lines += ["", "### 判断引用", ""]
    for item in judgment.get("citations", []):
        lines.append(f"- `{item['source']}` · {item['label']}：{item['value']}")
    lines += ["", "## 解释", "", str(explanation.get("summary", "")), ""]
    for item in explanation.get("points", []):
        lines.append(f"- {item}")
    if explanation.get("uncertainty"):
        lines += ["", f"待核实：{explanation['uncertainty']}"]
    lines += ["", "## 工具轨迹", "", "| 步 | 工具 | 返回摘要 | 错误 |", "| --- | --- | --- | --- |"]
    for step in review.get("tool_trace", []):
        lines.append(
            f"| {step.get('step', '')} | `{step.get('tool', '')}` | "
            f"{str(step.get('summary', '')).replace('|', '/')} | {str(step.get('error', '') or '').replace('|', '/')} |"
        )
    lines += ["", "## 交接班备忘录", "", str(memo.get("body", "")), ""]
    if memo.get("edited_at"):
        lines.append(f"最后编辑：{memo['edited_at']}")
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "ALLOWED_TOOLS",
    "Citation",
    "Explanation",
    "Judgment",
    "Memo",
    "PlanDecision",
    "ReviewError",
    "build_context",
    "execute_tool",
    "review_markdown",
    "run_review",
]
