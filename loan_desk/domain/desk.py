"""借还台领域模型：设备、预约、借出、归还核对和配件缺件。

只做纯计算，不依赖 Web、数据库或模型。页面、CLI、测试和导出共用同一份状态。
"""
from __future__ import annotations

import copy
import csv
import io
from datetime import date, datetime, timedelta, timezone
from typing import Any

from ._base import DomainError

BUSINESS_TZ = timezone(timedelta(hours=8))


def business_now() -> str:
    """产品是北京时间单机台单；naive 输入和默认时间都按 +08:00 解释。"""
    return datetime.now(BUSINESS_TZ).isoformat(timespec="minutes")

ASSET_STATUS_LABELS = {
    "available": "可借",
    "reserved": "已预约",
    "out": "借用中",
    "pending": "待核对",
    "overdue": "已逾期",
    "conflict": "预约冲突",
}
LOAN_STATUS_LABELS = {"out": "借用中", "pending": "待核对", "returned": "已归还"}
RESERVATION_STATUS_LABELS = {"confirmed": "已确认", "fulfilled": "已借出", "cancelled": "已取消"}
CHECK_RESULT_LABELS = {"pass": "齐套", "missing": "缺件"}


def _text(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise DomainError(f"{label}为空")
    return text


def _optional(value: Any) -> str:
    return str(value or "").strip()


def _int(value: Any, label: str, *, minimum: int = 0) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise DomainError(f"{label}必须是整数：{value}") from exc
    if number < minimum:
        raise DomainError(f"{label}不能小于 {minimum}")
    return number


def _datetime(value: Any, label: str, *, required: bool = True) -> str:
    text = _optional(value)
    if not text:
        if required:
            raise DomainError(f"{label}为空")
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DomainError(f"{label}必须是 ISO 时间：{text}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=BUSINESS_TZ)
    else:
        parsed = parsed.astimezone(BUSINESS_TZ)
    return parsed.isoformat(timespec="minutes")


def _day(value: Any, label: str = "台单日期") -> str:
    text = _optional(value)
    if not text:
        raise DomainError(f"{label}为空")
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise DomainError(f"{label}必须是 YYYY-MM-DD：{text}") from exc


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _label(value: str) -> str:
    return _dt(value).strftime("%m-%d %H:%M") if value else "—"


def _hhmm(value: str) -> str:
    return _dt(value).strftime("%H:%M") if value else "—"


def _overlaps(a_start: str, a_end: str, b_start: str, b_end: str) -> bool:
    return _dt(a_start) < _dt(b_end) and _dt(b_start) < _dt(a_end)


def _unique_ids(items: list[dict[str, Any]], label: str) -> set[str]:
    seen: set[str] = set()
    for item in items:
        item_id = _optional(item.get("id"))
        if not item_id:
            raise DomainError(f"{label}存在空 ID")
        if item_id in seen:
            raise DomainError(f"{label} ID 重复：{item_id}")
        seen.add(item_id)
    return seen


def _asset(
    asset_id: str,
    code: str,
    name: str,
    category: str,
    serial: str,
    location: str,
    photo: str,
    kit: list[tuple[str, int]],
    note: str = "",
) -> dict[str, Any]:
    return {
        "id": asset_id,
        "code": code,
        "name": name,
        "category": category,
        "serial": serial,
        "location": location,
        "photo": photo,
        "kit": [{"name": n, "qty": q} for n, q in kit],
        "note": note,
    }


def _reservation(res_id: str, asset_id: str, who: str, start: str, end: str, purpose: str,
                 status: str = "confirmed", contact: str = "") -> dict[str, Any]:
    return {
        "id": res_id,
        "asset_id": asset_id,
        "who": who,
        "contact": contact,
        "purpose": purpose,
        "start": start,
        "end": end,
        "status": status,
    }


def _check(check_id: str, phase: str, at: str, by: str, result: str, items: list[dict[str, Any]],
           missing: list[dict[str, Any]], note: str = "", resolved: bool = False) -> dict[str, Any]:
    return {
        "id": check_id,
        "phase": phase,
        "at": at,
        "by": by,
        "result": result,
        "items": copy.deepcopy(items),
        "missing": copy.deepcopy(missing),
        "note": note,
        "resolved": resolved,
    }


def _loan(
    loan_id: str,
    asset_id: str,
    reservation_id: str,
    who: str,
    contact: str,
    purpose: str,
    checked_out_at: str,
    due_at: str,
    status: str,
    kit: list[dict[str, Any]],
    checks: list[dict[str, Any]],
    *,
    returned_at: str = "",
    received_by: str = "",
    missing: list[dict[str, Any]] | None = None,
    note: str = "",
    resolution: str = "",
    resolved_at: str = "",
    resolved_by: str = "",
) -> dict[str, Any]:
    return {
        "id": loan_id,
        "asset_id": asset_id,
        "reservation_id": reservation_id,
        "who": who,
        "contact": contact,
        "purpose": purpose,
        "checked_out_at": checked_out_at,
        "due_at": due_at,
        "returned_at": returned_at,
        "received_by": received_by,
        "status": status,
        "kit": copy.deepcopy(kit),
        "checks": copy.deepcopy(checks),
        "missing": copy.deepcopy(missing or []),
        "note": note,
        "resolution": resolution,
        "resolved_at": resolved_at,
        "resolved_by": resolved_by,
    }


def _kit_out(items: list[tuple[str, int]]) -> list[dict[str, Any]]:
    return [{"name": n, "qty": q, "returned_qty": 0} for n, q in items]


def empty_state(desk_date: str = "") -> dict[str, Any]:
    day = _day(desk_date or date.today().isoformat())
    return {
        "desk_date": day,
        "site": "南门工具库",
        "as_of": business_now(),
        "assets": [],
        "reservations": [],
        "loans": [],
    }


def seed_state(desk_date: str = "2026-11-30") -> dict[str, Any]:
    """六台设备、每台三件配件、两组重叠预约和四笔借还记录。"""
    day = _day(desk_date)
    at = f"{day}T"
    assets = [
        _asset("A-101", "EQ-8841", "便携投影仪", "影音", "PJ-8841", "A 架 2 层", "projector",
              [("电源", 1), ("遥控器", 1), ("HDMI 线", 1)], "招新周高频使用"),
        _asset("A-102", "CAM-2207", "微单相机", "影像", "ILCE-7M3", "B 柜 1 层", "camera",
              [("电池", 2), ("背带", 1), ("存储卡", 1)], "存储卡在机身内，交接时确认"),
        _asset("A-103", "TRI-1180", "碳纤维三脚架", "支撑", "TR-1180", "C 架 1 层", "tripod",
              [("云台", 1), ("快装板", 1), ("收纳袋", 1)], "云台锁紧旋钮易漏"),
        _asset("A-104", "REC-0906", "领夹录音笔", "音频", "RC-0906", "B 柜 3 层", "recorder",
              [("USB 线", 1), ("耳机", 1), ("收纳袋", 1)], "上次归还缺 USB 线，待核对"),
        _asset("A-105", "TAB-5512", "教学平板", "移动", "TB-5512", "D 柜 2 层", "tablet",
              [("充电器", 1), ("触控笔", 1), ("保护套", 1)], "支教队下午 17:00 前归还"),
        _asset("A-106", "LGT-3308", "补光灯架", "灯光", "LT-3308", "C 架 3 层", "light",
              [("灯罩", 1), ("电源线", 1), ("收纳袋", 1)], "今晚 16:00 有预约"),
    ]
    reservations = [
        _reservation("RSV-001", "A-101", "新媒体社", f"{at}09:00:00+08:00", f"{at}12:00:00+08:00", "招新宣讲"),
        _reservation("RSV-002", "A-101", "学生会", f"{at}11:30:00+08:00", f"{at}14:00:00+08:00", "社团联席会"),
        _reservation("RSV-003", "A-102", "校刊编辑部", f"{at}10:00:00+08:00", f"{at}16:00:00+08:00", "新生采风"),
        _reservation("RSV-004", "A-105", "支教队", f"{at}11:00:00+08:00", f"{at}17:00:00+08:00", "周五课堂",
                     status="fulfilled"),
        _reservation("RSV-005", "A-104", "广播站", f"{at}09:00:00+08:00", f"{at}11:00:00+08:00", "午间节目",
                     status="fulfilled"),
        _reservation("RSV-006", "A-103", "摄影社", f"{at}09:00:00+08:00", f"{at}13:00:00+08:00", "校园采风",
                     status="fulfilled"),
        _reservation("RSV-007", "A-106", "后勤组", f"{at}16:00:00+08:00", f"{at}18:00:00+08:00", "晚间拍摄"),
        _reservation("RSV-008", "A-106", "后勤组", f"{at}08:00:00+08:00", f"{at}09:30:00+08:00", "晨间布光",
                     status="fulfilled"),
    ]
    loans = [
        _loan("LN-001", "A-103", "RSV-006", "摄影社", "13800001234", "校园采风",
              f"{at}09:10:00+08:00", f"{at}13:00:00+08:00", "out",
              _kit_out([("云台", 1), ("快装板", 1), ("收纳袋", 1)]),
              [_check("CHK-001", "out", f"{at}09:10:00+08:00", "林师傅", "pass",
                      _kit_out([("云台", 1), ("快装板", 1), ("收纳袋", 1)]), [], "交接签收")],
              note="拍摄社在 3 号楼外拍"),
        _loan("LN-002", "A-104", "RSV-005", "广播站", "13900005678", "午间节目",
              f"{at}09:20:00+08:00", f"{at}11:30:00+08:00", "pending",
              [{"name": "USB 线", "qty": 1, "returned_qty": 0},
               {"name": "耳机", "qty": 1, "returned_qty": 1},
               {"name": "收纳袋", "qty": 1, "returned_qty": 1}],
              [_check("CHK-002", "return", f"{at}12:50:00+08:00", "林师傅", "missing",
                      [{"name": "USB 线", "qty": 1, "returned_qty": 0},
                       {"name": "耳机", "qty": 1, "returned_qty": 1},
                       {"name": "收纳袋", "qty": 1, "returned_qty": 1}],
                      [{"name": "USB 线", "expected": 1, "actual": 0, "qty": 1}],
                      "归还时未找到 USB 线，保留待核对")],
              returned_at=f"{at}12:50:00+08:00", received_by="林师傅", missing=[
                  {"name": "USB 线", "expected": 1, "actual": 0, "qty": 1}
              ], note="广播站说线可能落在演播室"),
        _loan("LN-003", "A-105", "RSV-004", "支教队", "13700001111", "周五课堂",
              f"{at}11:05:00+08:00", f"{at}17:00:00+08:00", "out",
              _kit_out([("充电器", 1), ("触控笔", 1), ("保护套", 1)]),
              [_check("CHK-003", "out", f"{at}11:05:00+08:00", "周老师", "pass",
                      _kit_out([("充电器", 1), ("触控笔", 1), ("保护套", 1)]), [], "交接签收")],
              note="明天上午还有一节线上课"),
        _loan("LN-004", "A-106", "RSV-008", "后勤组", "13600002222", "晨间布光",
              f"{at}08:10:00+08:00", f"{at}10:00:00+08:00", "returned",
              [{"name": "灯罩", "qty": 1, "returned_qty": 1},
               {"name": "电源线", "qty": 1, "returned_qty": 1},
               {"name": "收纳袋", "qty": 1, "returned_qty": 1}],
              [_check("CHK-004", "out", f"{at}08:10:00+08:00", "林师傅", "pass",
                      [{"name": "灯罩", "qty": 1, "returned_qty": 0},
                       {"name": "电源线", "qty": 1, "returned_qty": 0},
                       {"name": "收纳袋", "qty": 1, "returned_qty": 0}], [], "交接签收"),
               _check("CHK-005", "return", f"{at}09:20:00+08:00", "林师傅", "pass",
                      [{"name": "灯罩", "qty": 1, "returned_qty": 1},
                       {"name": "电源线", "qty": 1, "returned_qty": 1},
                       {"name": "收纳袋", "qty": 1, "returned_qty": 1}], [], "全部配件齐套")],
              returned_at=f"{at}09:20:00+08:00", received_by="林师傅"),
    ]
    return {
        "desk_date": day,
        "site": "南门工具库",
        "as_of": f"{at}13:40:00+08:00",
        "assets": assets,
        "reservations": reservations,
        "loans": loans,
    }


def _normalise_kit(raw: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise DomainError(f"{label}至少需要一件配件")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise DomainError(f"{label}配件格式不正确")
        name = _text(item.get("name"), f"{label}配件名")
        if name in seen:
            raise DomainError(f"{label}配件名重复：{name}")
        seen.add(name)
        qty = _int(item.get("qty"), f"{label}配件数量", minimum=1)
        out.append({"name": name, "qty": qty, "returned_qty": max(0, min(qty, _int(item.get("returned_qty", 0), "已归还数量")))})
    return out


def validate_state(state: dict[str, Any]) -> dict[str, Any]:
    """标准化并核对状态；不替用户修改业务判断。"""
    if not isinstance(state, dict):
        raise DomainError("台单状态不是对象")
    data = copy.deepcopy(state)
    data["desk_date"] = _day(data.get("desk_date"))
    data["site"] = _text(data.get("site"), "站点")
    data["as_of"] = _datetime(data.get("as_of"), "计算时间")
    for key in ("assets", "reservations", "loans"):
        if not isinstance(data.get(key), list):
            raise DomainError(f"{key} 必须是列表")
    _unique_ids(data["assets"], "设备")
    _unique_ids(data["reservations"], "预约")
    _unique_ids(data["loans"], "借出记录")
    asset_ids = {a["id"] for a in data["assets"]}
    res_ids = {r["id"] for r in data["reservations"]}
    for asset in data["assets"]:
        asset["code"] = _text(asset.get("code"), f"{asset['id']} 编号")
        asset["name"] = _text(asset.get("name"), f"{asset['id']} 名称")
        asset["category"] = _text(asset.get("category"), f"{asset['id']} 分类")
        asset["serial"] = _optional(asset.get("serial"))
        asset["location"] = _optional(asset.get("location"))
        asset["photo"] = _optional(asset.get("photo")) or "generic"
        asset["note"] = _optional(asset.get("note"))
        asset["kit"] = _normalise_kit(asset.get("kit"), f"{asset['id']} 配件")
    for res in data["reservations"]:
        if res.get("asset_id") not in asset_ids:
            raise DomainError(f"预约 {res['id']} 指向不存在的设备")
        res["who"] = _text(res.get("who"), f"预约 {res['id']} 借用人")
        res["start"] = _datetime(res.get("start"), f"预约 {res['id']} 开始")
        res["end"] = _datetime(res.get("end"), f"预约 {res['id']} 结束")
        if _dt(res["end"]) <= _dt(res["start"]):
            raise DomainError(f"预约 {res['id']} 结束必须晚于开始")
        status = _optional(res.get("status")) or "confirmed"
        if status not in RESERVATION_STATUS_LABELS:
            raise DomainError(f"预约 {res['id']} 状态未知：{status}")
        res["status"] = status
        res["purpose"] = _optional(res.get("purpose"))
        res["contact"] = _optional(res.get("contact"))
    for loan in data["loans"]:
        if loan.get("asset_id") not in asset_ids:
            raise DomainError(f"借出 {loan['id']} 指向不存在的设备")
        if loan.get("reservation_id") and loan["reservation_id"] not in res_ids:
            raise DomainError(f"借出 {loan['id']} 指向不存在的预约")
        loan["who"] = _text(loan.get("who"), f"借出 {loan['id']} 借用人")
        loan["checked_out_at"] = _datetime(loan.get("checked_out_at"), f"借出 {loan['id']} 借出时间")
        loan["due_at"] = _datetime(loan.get("due_at"), f"借出 {loan['id']} 应还时间")
        if _dt(loan["due_at"]) <= _dt(loan["checked_out_at"]):
            raise DomainError(f"借出 {loan['id']} 应还时间必须晚于借出时间")
        loan["returned_at"] = _datetime(loan.get("returned_at"), f"借出 {loan['id']} 归还时间", required=False)
        status = _optional(loan.get("status")) or "out"
        if status not in LOAN_STATUS_LABELS:
            raise DomainError(f"借出 {loan['id']} 状态未知：{status}")
        loan["status"] = status
        loan["kit"] = _normalise_kit(loan.get("kit"), f"借出 {loan['id']} 配件")
        if not isinstance(loan.get("checks"), list):
            raise DomainError(f"借出 {loan['id']} 检查记录必须是列表")
        for check in loan["checks"]:
            check["at"] = _datetime(check.get("at"), f"检查 {check.get('id', '')} 时间")
            check["result"] = _optional(check.get("result")) or "pass"
            if check["result"] not in CHECK_RESULT_LABELS:
                raise DomainError(f"检查 {check.get('id', '')} 结果未知")
        loan["missing"] = copy.deepcopy(loan.get("missing") or [])
        loan["note"] = _optional(loan.get("note"))
        loan["resolution"] = _optional(loan.get("resolution"))
        loan["resolved_at"] = _datetime(loan.get("resolved_at"), "核对时间", required=False)
        loan["resolved_by"] = _optional(loan.get("resolved_by"))
        loan["contact"] = _optional(loan.get("contact"))
        loan["purpose"] = _optional(loan.get("purpose"))
    active = [loan for loan in data["loans"] if loan["status"] in {"out", "pending"}]
    active_assets: set[str] = set()
    for loan in active:
        if loan["asset_id"] in active_assets:
            raise DomainError(f"设备 {loan['asset_id']} 同时存在两笔未归还记录")
        active_assets.add(loan["asset_id"])
    return data


def asset_by_code(state: dict[str, Any], code: str) -> dict[str, Any] | None:
    needle = _optional(code).casefold()
    for asset in state["assets"]:
        if needle in {asset["id"].casefold(), asset["code"].casefold(), asset["serial"].casefold()}:
            return asset
    return None


def _active_loan(state: dict[str, Any], asset_id: str) -> dict[str, Any] | None:
    for loan in state["loans"]:
        if loan["asset_id"] == asset_id and loan["status"] in {"out", "pending"}:
            return loan
    return None


def _confirmed_reservations(state: dict[str, Any], asset_id: str) -> list[dict[str, Any]]:
    return [r for r in state["reservations"] if r["asset_id"] == asset_id and r["status"] == "confirmed"]


def _conflict_pairs(state: dict[str, Any]) -> list[dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    confirmed = [r for r in state["reservations"] if r["status"] == "confirmed"]
    for index, left in enumerate(confirmed):
        for right in confirmed[index + 1:]:
            if left["asset_id"] == right["asset_id"] and _overlaps(left["start"], left["end"], right["start"], right["end"]):
                asset = next(item for item in state["assets"] if item["id"] == left["asset_id"])
                pairs.append({
                    "asset_id": left["asset_id"],
                    "asset_name": asset["name"],
                    "asset_code": asset["code"],
                    "left": left,
                    "right": right,
                    "left_range": f"{_hhmm(left['start'])}–{_hhmm(left['end'])}",
                    "right_range": f"{_hhmm(right['start'])}–{_hhmm(right['end'])}",
                })
    return pairs


def _reservation_view(state: dict[str, Any], res: dict[str, Any], conflicts: set[str]) -> dict[str, Any]:
    asset = next(a for a in state["assets"] if a["id"] == res["asset_id"])
    return {
        **res,
        "asset_name": asset["name"],
        "asset_code": asset["code"],
        "start_label": _label(res["start"]),
        "end_label": _label(res["end"]),
        "status_label": RESERVATION_STATUS_LABELS.get(res["status"], res["status"]),
        "conflict": res["id"] in conflicts,
    }


def _asset_view(state: dict[str, Any], asset: dict[str, Any], asset_conflicts: set[str],
                reservation_conflicts: set[str], as_of: str) -> dict[str, Any]:
    active = _active_loan(state, asset["id"])
    confirmed = _confirmed_reservations(state, asset["id"])
    current = next((r for r in confirmed if _dt(r["start"]) <= _dt(as_of) < _dt(r["end"])), None)
    upcoming = sorted([r for r in confirmed if _dt(r["start"]) > _dt(as_of)], key=lambda r: r["start"])
    current_view = _reservation_view(state, current, reservation_conflicts) if current else None
    upcoming_view = _reservation_view(state, upcoming[0], reservation_conflicts) if upcoming else None
    active_view = _loan_view(state, active, as_of) if active else None
    if active:
        status = "pending" if active["status"] == "pending" else ("overdue" if _dt(active["due_at"]) < _dt(as_of) else "out")
    elif asset["id"] in asset_conflicts:
        status = "conflict"
    elif current:
        status = "reserved"
    else:
        status = "available"
    return {
        **asset,
        "status": status,
        "status_label": ASSET_STATUS_LABELS[status],
        "active_loan_id": active["id"] if active else "",
        "active_loan": active_view,
        "current_reservation": current_view,
        "next_reservation": upcoming_view,
        "reservation_count": len(confirmed),
        "kit_count": sum(item["qty"] for item in asset["kit"]),
        "missing_count": active_view["missing_count"] if active_view else 0,
        "tone": "bad" if status in {"overdue", "pending", "conflict"} else ("good" if status == "available" else "warn"),
        "as_of": as_of,
    }


def _loan_view(state: dict[str, Any], loan: dict[str, Any], as_of: str) -> dict[str, Any]:
    asset = next(a for a in state["assets"] if a["id"] == loan["asset_id"])
    missing = copy.deepcopy(loan.get("missing") or [])
    overdue = loan["status"] == "out" and _dt(loan["due_at"]) < _dt(as_of)
    return {
        **loan,
        "asset_name": asset["name"],
        "asset_code": asset["code"],
        "asset_id": asset["id"],
        "checked_out_label": _label(loan["checked_out_at"]),
        "due_label": _label(loan["due_at"]),
        "returned_label": _label(loan.get("returned_at", "")),
        "status_label": "已逾期" if overdue else LOAN_STATUS_LABELS.get(loan["status"], loan["status"]),
        "overdue": overdue,
        "missing": missing,
        "missing_count": sum(int(item.get("qty", 0)) for item in missing),
        "kit_total": sum(item["qty"] for item in loan["kit"]),
        "kit_returned": sum(item["returned_qty"] for item in loan["kit"]),
        "check_label": CHECK_RESULT_LABELS.get((loan["checks"][-1]["result"] if loan["checks"] else "pass"), ""),
        "can_return": loan["status"] == "out",
        "can_resolve": loan["status"] == "pending",
        "tone": "bad" if loan["status"] == "pending" or (loan["status"] == "out" and _dt(loan["due_at"]) < _dt(as_of)) else ("good" if loan["status"] == "returned" else "warn"),
    }


def build_report(state: dict[str, Any]) -> dict[str, Any]:
    """把状态变成工作台、详情页、导出共用的报告。"""
    data = validate_state(state)
    now = data["as_of"]
    conflicts = _conflict_pairs(data)
    conflict_reservation_ids = {p["left"]["id"] for p in conflicts} | {p["right"]["id"] for p in conflicts}
    conflict_asset_ids = {p["asset_id"] for p in conflicts}
    assets = [_asset_view(data, asset, conflict_asset_ids, conflict_reservation_ids, now) for asset in data["assets"]]
    loans = [_loan_view(data, loan, now) for loan in data["loans"]]
    reservations = [_reservation_view(data, res, conflict_reservation_ids) for res in data["reservations"]]

    active = [loan for loan in loans if loan["status"] in {"out", "pending"}]
    overdue = [loan for loan in loans if loan["overdue"]]
    pending = [loan for loan in loans if loan["status"] == "pending"]
    handover: list[dict[str, Any]] = []
    for res in reservations:
        if res["status"] != "confirmed":
            continue
        end = _dt(res["end"])
        start = _dt(res["start"])
        if end <= _dt(now) or start > _dt(now) + timedelta(hours=2):
            continue
        asset = next(item for item in assets if item["id"] == res["asset_id"])
        waiting = "已到点" if start <= _dt(now) else f"{int((start - _dt(now)).total_seconds() // 60)} 分钟后"
        handover.append({
            "type": "handover",
            "asset_id": asset["id"],
            "asset_name": asset["name"],
            "asset_code": asset["code"],
            "who": res["who"],
            "purpose": res["purpose"],
            "start": res["start"],
            "end": res["end"],
            "start_label": res["start_label"],
            "end_label": res["end_label"],
            "reservation_id": res["id"],
            "waiting": waiting,
            "tone": "bad" if res["conflict"] else "warn",
            "blocked": res["conflict"],
        })
    queue = sorted(handover + [
        {
            "type": "return" if loan["status"] == "out" else "pending",
            "asset_id": loan["asset_id"],
            "asset_name": loan["asset_name"],
            "asset_code": loan["asset_code"],
            "who": loan["who"],
            "purpose": loan["purpose"],
            "start": loan["checked_out_at"],
            "end": loan["due_at"],
            "start_label": loan["checked_out_label"],
            "end_label": loan["due_label"],
            "loan_id": loan["id"],
            "waiting": "已逾期" if loan["overdue"] else ("待核对" if loan["status"] == "pending" else f"应还 {_hhmm(loan['due_at'])}"),
            "tone": "bad" if loan["status"] == "pending" or loan["overdue"] else "warn",
            "blocked": False,
        }
        for loan in active
    ], key=lambda row: row.get("start", ""))

    missing = [
        {
            "loan_id": loan["id"],
            "asset_name": loan["asset_name"],
            "who": loan["who"],
            "items": "、".join(f"{item['name']} {item['qty']}" for item in loan["missing"]),
            "note": loan["note"],
        }
        for loan in pending
    ]
    total_assets = len(assets)
    available = len([asset for asset in assets if asset["status"] == "available"])
    active_out = len([loan for loan in active if loan["status"] == "out"])
    handover_count = len(handover)
    conflict_count = len(conflicts)
    status = "partial" if (conflict_count or overdue or pending or handover_count) else "ok"
    summary = (
        f"{total_assets} 台设备，{handover_count} 台待交接、{active_out} 台借用中、"
        f"{len(overdue)} 台逾期、{len(pending)} 台待核对、{conflict_count} 组预约冲突；"
        f"{_hhmm(now)} 可用 {available} 台。"
    )
    return {
        "title": "今日借还台",
        "desk_date": data["desk_date"],
        "site": data["site"],
        "as_of": now,
        "as_of_label": _label(now),
        "summary": summary,
        "status": status,
        "status_label": "有待处理" if status == "partial" else "可以交接",
        "metrics": [
            {"label": "待交接", "value": str(handover_count), "tone": "warn" if handover_count else "good"},
            {"label": "借用中", "value": str(active_out), "tone": ""},
            {"label": "逾期", "value": str(len(overdue)), "tone": "bad" if overdue else "good"},
            {"label": "待核对", "value": str(len(pending)), "tone": "bad" if pending else "good"},
            {"label": "预约冲突", "value": str(conflict_count), "tone": "bad" if conflict_count else "good"},
        ],
        "assets": sorted(assets, key=lambda a: (a["status"] != "available", a["code"])),
        "loans": sorted(loans, key=lambda loan: loan["checked_out_at"], reverse=True),
        "reservations": sorted(reservations, key=lambda res: res["start"]),
        "conflicts": conflicts,
        "conflict_assets": [asset for asset in assets if asset["status"] == "conflict"],
        "handover": handover,
        "queue": queue,
        "missing": missing,
        "active": active,
        "history": [loan for loan in loans if loan["status"] == "returned"],
        "available_count": available,
        "asset_count": total_assets,
        "borrowers": sorted({loan["who"] for loan in loans} | {res["who"] for res in reservations}),
    }


def check_availability(state: dict[str, Any], start: Any, end: Any) -> list[dict[str, Any]]:
    """查询某时段每台设备的可借状态；这是工作台的显式动作。"""
    data = validate_state(state)
    start_at = _datetime(start, "查询开始")
    end_at = _datetime(end, "查询结束")
    if _dt(end_at) <= _dt(start_at):
        raise DomainError("查询结束必须晚于开始")
    result = []
    for asset in data["assets"]:
        active = _active_loan(data, asset["id"])
        overlap = [
            res for res in _confirmed_reservations(data, asset["id"])
            if _overlaps(start_at, end_at, res["start"], res["end"])
        ]
        if active:
            available = False
            reason = f"{active['id']} 仍在借出或待核对"
        elif overlap:
            available = False
            reason = f"{overlap[0]['who']} 已预约 {_hhmm(overlap[0]['start'])}–{_hhmm(overlap[0]['end'])}"
        else:
            available = True
            reason = "空档可借"
        result.append({
            "asset_id": asset["id"],
            "asset_code": asset["code"],
            "asset_name": asset["name"],
            "available": available,
            "label": "可借" if available else "不可借",
            "reason": reason,
            "start": start_at,
            "end": end_at,
            "start_label": _label(start_at),
            "end_label": _label(end_at),
        })
    return result


def add_asset(state: dict[str, Any], fields: dict[str, Any], at: str = "") -> dict[str, Any]:
    data = validate_state(state)
    asset_id = _optional(fields.get("asset_id")) or f"A-{100 + len(data['assets']) + 1:03d}"
    if any(asset["id"] == asset_id for asset in data["assets"]):
        raise DomainError(f"设备 ID 已存在：{asset_id}")
    code = _text(fields.get("code"), "设备编号")
    if any(asset["code"].casefold() == code.casefold() for asset in data["assets"]):
        raise DomainError(f"设备编号已存在：{code}")
    kit_raw = _text(fields.get("kit"), "配件清单")
    kit: list[tuple[str, int]] = []
    for part in kit_raw.replace("；", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            name, qty = part.split(":", 1)
        else:
            name, qty = part, "1"
        kit.append((_text(name, "配件名"), _int(qty, "配件数量", minimum=1)))
    if not kit:
        raise DomainError("配件清单至少一项，例如：电源:1;遥控器:1")
    if len({name for name, _ in kit}) != len(kit):
        raise DomainError("配件名不能重复")
    data["assets"].append(_asset(
        asset_id,
        code,
        _text(fields.get("name"), "设备名称"),
        _text(fields.get("category"), "设备分类"),
        _optional(fields.get("serial")),
        _optional(fields.get("location")),
        _optional(fields.get("photo")) or "generic",
        kit,
        _optional(fields.get("note")),
    ))
    return validate_state(data)


def add_reservation(state: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    data = validate_state(state)
    code = _optional(fields.get("asset_code") or fields.get("asset_id"))
    asset = asset_by_code(data, code)
    if asset is None:
        raise DomainError(f"找不到设备：{code or '未填写'}")
    start = _datetime(fields.get("start"), "预约开始")
    end = _datetime(fields.get("end"), "预约结束")
    if _dt(end) <= _dt(start):
        raise DomainError("预约结束必须晚于开始")
    existing = [
        res for res in _confirmed_reservations(data, asset["id"])
        if _overlaps(start, end, res["start"], res["end"])
    ]
    if existing:
        raise DomainError(f"与 {existing[0]['who']} 的 {_hhmm(existing[0]['start'])}–{_hhmm(existing[0]['end'])} 预约重叠")
    next_number = max([int(res["id"].split("-")[-1]) for res in data["reservations"] if res["id"].startswith("RSV-")] or [0]) + 1
    data["reservations"].append(_reservation(
        f"RSV-{next_number:03d}",
        asset["id"],
        _text(fields.get("who"), "借用人"),
        start,
        end,
        _optional(fields.get("purpose")),
        contact=_optional(fields.get("contact")),
    ))
    return validate_state(data)


def cancel_reservation(state: dict[str, Any], reservation_id: str) -> dict[str, Any]:
    data = validate_state(state)
    res = next((r for r in data["reservations"] if r["id"] == reservation_id), None)
    if res is None:
        raise DomainError("预约不存在")
    if res["status"] == "fulfilled":
        raise DomainError("预约已借出，不能取消")
    if res["status"] == "cancelled":
        raise DomainError("预约已经取消")
    res["status"] = "cancelled"
    return validate_state(data)


def checkout(state: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    data = validate_state(state)
    code = _optional(fields.get("asset_code") or fields.get("asset_id"))
    asset = asset_by_code(data, code)
    if asset is None:
        raise DomainError(f"找不到设备：{code or '未填写'}")
    if _active_loan(data, asset["id"]):
        raise DomainError(f"{asset['code']} 仍在借出或待核对，不能再次借出")
    at = _datetime(fields.get("at"), "借出时间")
    due = _datetime(fields.get("due_at"), "应还时间")
    if _dt(due) <= _dt(at):
        raise DomainError("应还时间必须晚于借出时间")
    reservation_id = _optional(fields.get("reservation_id"))
    reservation: dict[str, Any] | None = None
    if reservation_id:
        reservation = next((r for r in data["reservations"] if r["id"] == reservation_id), None)
        if reservation is None:
            raise DomainError("预约不存在")
        if reservation["asset_id"] != asset["id"]:
            raise DomainError("预约设备与当前设备不一致")
        if reservation["status"] != "confirmed":
            raise DomainError("预约不是可交接状态")
        if _dt(at) > _dt(reservation["end"]):
            raise DomainError("预约时段已过，请改约或直接登记新借出")
        if _dt(due) > _dt(reservation["end"]):
            raise DomainError("应还时间超出预约时段，请缩短借用或改约")
        other = [
            res for res in _confirmed_reservations(data, asset["id"])
            if res["id"] != reservation["id"] and _overlaps(at, due, res["start"], res["end"])
        ]
        if other:
            raise DomainError(f"该时段仍有 {other[0]['who']} 的重叠预约，先取消一条")
        who = reservation["who"]
        purpose = reservation["purpose"]
        contact = reservation["contact"]
    else:
        overlapping = [
            res for res in _confirmed_reservations(data, asset["id"])
            if _overlaps(at, due, res["start"], res["end"])
        ]
        if overlapping:
            raise DomainError(f"该时段已有 {overlapping[0]['who']} 的预约，先取消或按预约交接")
        who = _text(fields.get("who"), "借用人")
        purpose = _optional(fields.get("purpose"))
        contact = _optional(fields.get("contact"))
        reservation_id = ""
    next_number = max([int(loan["id"].split("-")[-1]) for loan in data["loans"] if loan["id"].startswith("LN-")] or [0]) + 1
    loan_id = f"LN-{next_number:03d}"
    checked_kit = [{"name": item["name"], "qty": item["qty"], "returned_qty": 0} for item in asset["kit"]]
    data["loans"].append(_loan(
        loan_id, asset["id"], reservation_id, who, contact, purpose, at, due, "out", checked_kit,
        [_check(f"CHK-{next_number:03d}-OUT", "out", at, _optional(fields.get("by")) or "本机管理员",
                "pass", checked_kit, [], _optional(fields.get("note")) or "交接签收")],
        note=_optional(fields.get("note")),
    ))
    if reservation is not None:
        reservation["status"] = "fulfilled"
    return validate_state(data)


def return_loan(state: dict[str, Any], loan_id: str, actuals: list[int], at: str, by: str, note: str = "") -> dict[str, Any]:
    data = validate_state(state)
    loan = next((item for item in data["loans"] if item["id"] == loan_id), None)
    if loan is None:
        raise DomainError("借出记录不存在")
    if loan["status"] != "out":
        raise DomainError("这笔记录不是借用中，不能直接归还")
    if len(actuals) != len(loan["kit"]):
        raise DomainError("归还配件数量与借出清单不一致")
    missing: list[dict[str, Any]] = []
    for item, actual in zip(loan["kit"], actuals):
        actual = _int(actual, f"{item['name']} 归还数量")
        if actual > item["qty"]:
            raise DomainError(f"{item['name']} 归还数量不能超过 {item['qty']}")
        item["returned_qty"] = actual
        if actual < item["qty"]:
            missing.append({"name": item["name"], "expected": item["qty"], "actual": actual, "qty": item["qty"] - actual})
    loan["returned_at"] = at
    loan["received_by"] = by
    loan["note"] = note or loan.get("note", "")
    loan["missing"] = missing
    loan["status"] = "pending" if missing else "returned"
    loan["checks"].append(_check(
        f"CHK-{loan['id'].split('-')[-1]}-RET",
        "return",
        at,
        by,
        "missing" if missing else "pass",
        loan["kit"],
        missing,
        note or ("缺件待核对" if missing else "全部配件齐套"),
    ))
    return validate_state(data)


def resolve_loan(state: dict[str, Any], loan_id: str, decision: str, by: str, at: str, note: str = "") -> dict[str, Any]:
    data = validate_state(state)
    loan = next((item for item in data["loans"] if item["id"] == loan_id), None)
    if loan is None:
        raise DomainError("借出记录不存在")
    if loan["status"] != "pending":
        raise DomainError("这笔记录没有待核对缺件")
    if decision not in {"found", "lost"}:
        raise DomainError("核对结论只能是 found 或 lost")
    if decision == "found":
        for item in loan["kit"]:
            item["returned_qty"] = item["qty"]
        missing: list[dict[str, Any]] = []
        result = "pass"
        message = note or "缺件已找回，配件齐套"
    else:
        missing = loan["missing"]
        result = "missing"
        message = note or "缺件确认遗失，已登记处理"
    loan["status"] = "returned"
    loan["missing"] = missing
    loan["resolution"] = decision
    loan["resolved_at"] = at
    loan["resolved_by"] = by
    loan["note"] = message
    loan["checks"].append(_check(
        f"CHK-{loan['id'].split('-')[-1]}-RES",
        "resolve",
        at,
        by,
        result,
        loan["kit"],
        missing,
        message,
        resolved=True,
    ))
    return validate_state(data)


def export_loans_csv(state: dict[str, Any]) -> str:
    report = build_report(state)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["借出单", "设备编号", "设备", "借用人", "用途", "状态", "借出", "应还", "归还", "缺件"])
    for loan in report["loans"]:
        writer.writerow([
            loan["id"], loan["asset_code"], loan["asset_name"], loan["who"], loan["purpose"],
            loan["status_label"], loan["checked_out_label"], loan["due_label"], loan["returned_label"],
            "、".join(f"{item['name']} x{item['qty']}" for item in loan["missing"]),
        ])
    return out.getvalue()


def export_assets_csv(state: dict[str, Any]) -> str:
    report = build_report(state)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["设备ID", "编号", "名称", "分类", "状态", "配件件数", "当前借出", "当前预约", "位置"])
    for asset in report["assets"]:
        writer.writerow([
            asset["id"], asset["code"], asset["name"], asset["category"], asset["status_label"],
            asset["kit_count"], asset.get("active_loan_id", ""),
            asset["current_reservation"]["who"] if asset.get("current_reservation") else "",
            asset["location"],
        ])
    return out.getvalue()


def export_queue_csv(state: dict[str, Any]) -> str:
    report = build_report(state)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["类型", "设备编号", "设备", "对象", "时段", "状态", "引用"])
    for row in report["queue"]:
        writer.writerow([
            "待交接" if row["type"] == "handover" else ("待核对" if row["type"] == "pending" else "待归还"),
            row["asset_code"], row["asset_name"], row["who"], f"{row['start_label']}–{row['end_label']}",
            row["waiting"], row.get("loan_id") or row.get("reservation_id"),
        ])
    return out.getvalue()


def export_markdown(state: dict[str, Any]) -> str:
    report = build_report(state)
    lines = [f"# {report['title']}", "", f"{report['site']} · {report['desk_date']} · 计算时间 {report['as_of_label']}", "", report["summary"], ""]
    lines += ["## 设备状态", "", "| 编号 | 设备 | 状态 | 当前借出 | 下一预约 |", "| --- | --- | --- | --- | --- |"]
    for asset in report["assets"]:
        next_res = asset.get("next_reservation")
        next_text = f"{next_res['who']} {_hhmm(next_res['start'])}" if next_res else "—"
        lines.append(f"| {asset['code']} | {asset['name']} | {asset['status_label']} | {asset.get('active_loan_id') or '—'} | {next_text} |")
    lines += ["", "## 待交接与归还", ""]
    if report["queue"]:
        for row in report["queue"]:
            lines.append(f"- {row['asset_code']} {row['asset_name']} · {row['who']} · {row['start_label']}–{row['end_label']} · {row['waiting']}")
    else:
        lines.append("- 没有待交接或待归还设备。")
    lines += ["", "## 异常", ""]
    if report["conflicts"]:
        for conflict in report["conflicts"]:
            lines.append(f"- 预约冲突：{conflict['asset_id']} · {conflict['left']['who']} {conflict['left_range']} / {conflict['right']['who']} {conflict['right_range']}")
    for item in report["missing"]:
        lines.append(f"- 缺件待核对：{item['loan_id']} · {item['asset_name']} · {item['who']} · {item['items']}")
    if not report["conflicts"] and not report["missing"]:
        lines.append("- 没有阻塞异常。")
    lines += ["", "## 借还记录", "", "| 借出单 | 设备 | 借用人 | 状态 | 应还 | 缺件 |", "| --- | --- | --- | --- | --- | --- |"]
    for loan in report["loans"]:
        missing = "、".join(item["name"] for item in loan["missing"]) or "—"
        lines.append(f"| {loan['id']} | {loan['asset_name']} | {loan['who']} | {loan['status_label']} | {loan['due_label']} | {missing} |")
    return "\n".join(lines) + "\n"
