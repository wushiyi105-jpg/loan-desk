"""设备预约冲突与查询时段。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from ._base import DomainError, finish, rows, table_section

FMT = "%Y-%m-%d %H:%M"


def _dt(value: str, label: str) -> datetime:
    try:
        return datetime.strptime(value, FMT)
    except ValueError:
        raise DomainError(f"{label}格式应为 YYYY-MM-DD HH:MM") from None


def run(fields: dict[str, Any]) -> dict[str, Any]:
    assets = rows(str(fields.get("assets", "")), ("asset", "name", "kit"), "设备")
    res = rows(str(fields.get("reservations", "")), ("asset", "start", "end", "who"), "预约")
    want_start = _dt(str(fields.get("want_start", "")).strip(), "查询开始")
    want_end = _dt(str(fields.get("want_end", "")).strip(), "查询结束")
    if want_end <= want_start:
        raise DomainError("查询结束必须晚于开始")
    conflicts = []
    for i, a in enumerate(res):
        for b in res[i + 1:]:
            if a["asset"] == b["asset"]:
                s1, e1 = _dt(a["start"], "预约开始"), _dt(a["end"], "预约结束")
                s2, e2 = _dt(b["start"], "预约开始"), _dt(b["end"], "预约结束")
                if s1 < e2 and s2 < e1:
                    conflicts.append([a["asset"], a["who"], b["who"], f"{s1:%H:%M}–{e1:%H:%M}", f"{s2:%H:%M}–{e2:%H:%M}"])
    out = []
    for a in assets:
        busy = any(_dt(r["start"], "预约开始") < want_end and want_start < _dt(r["end"], "预约结束") and r["asset"] == a["asset"] for r in res)
        out.append([a["asset"], a["name"], a["kit"], "占用" if busy else "可借"])
    status = "partial" if conflicts else "ok"
    summary = f"{len(conflicts)} 组重叠；查询时段 {len([x for x in out if x[3] == '可借'])} 台可借。"
    sections = [table_section("设备状态", ["编号", "名称", "配件", "查询时段"], out),
                table_section("重叠预约", ["设备", "申请人A", "申请人B", "A 时段", "B 时段"], conflicts)]
    return finish(status, "借还检查", summary,
                  [{"label": "设备", "value": str(len(assets))}, {"label": "重叠", "value": str(len(conflicts)), "tone": "bad" if conflicts else "good"},
                   {"label": "可借", "value": str(len([x for x in out if x[3] == '可借']))}],
                  sections, "借还检查.csv", ["asset", "name", "kit", "status"], out)
