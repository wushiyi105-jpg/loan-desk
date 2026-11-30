"""领域规则：种子、冲突、空档、借出、归还和缺件复核。"""
from __future__ import annotations

import csv
import io

import pytest

from loan_desk.domain.desk import (
    DomainError,
    add_reservation,
    build_report,
    cancel_reservation,
    check_availability,
    checkout,
    export_assets_csv,
    export_loans_csv,
    export_markdown,
    export_queue_csv,
    resolve_loan,
    return_loan,
    seed_state,
    validate_state,
)

AS_OF = "2026-11-30T13:40:00+08:00"


def make_state():
    state = seed_state("2026-11-30")
    state["as_of"] = AS_OF
    return validate_state(state)


def test_seed_report_counts_and_order():
    report = build_report(make_state())
    assert report["asset_count"] == 6
    assert len(report["handover"]) == 2
    assert len(report["active"]) == 3
    assert len([loan for loan in report["loans"] if loan["status"] == "out"]) == 2
    assert len([loan for loan in report["loans"] if loan["status"] == "pending"]) == 1
    assert len(report["conflicts"]) == 1
    assert report["available_count"] == 1
    assert [metric["value"] for metric in report["metrics"]] == ["2", "2", "1", "1", "1"]
    assert report["assets"][0]["status"] == "available"
    projector = next(asset for asset in report["assets"] if asset["code"] == "EQ-8841")
    assert projector["status"] == "conflict"
    assert projector["current_reservation"]["conflict"] is True
    assert {item["id"] for item in report["reservations"] if item["conflict"]} == {"RSV-001", "RSV-002"}
    assert report["status"] == "partial"


def test_conflict_pair_is_explained_with_both_ranges():
    report = build_report(make_state())
    conflict = report["conflicts"][0]
    assert conflict["asset_code"] == "EQ-8841"
    assert {conflict["left"]["id"], conflict["right"]["id"]} == {"RSV-001", "RSV-002"}
    assert "11:30" in conflict["right_range"] or "11:30" in conflict["left_range"]


def test_availability_rejects_reverse_range_and_reports_busy_assets():
    with pytest.raises(DomainError, match="晚于"):
        check_availability(make_state(), "2026-11-30T15:00", "2026-11-30T14:00")
    rows = check_availability(make_state(), "2026-11-30T12:30", "2026-11-30T13:30")
    by_code = {row["asset_code"]: row for row in rows}
    assert by_code["LGT-3308"]["available"] is True
    assert by_code["TRI-1180"]["available"] is False
    assert "LN-001" in by_code["TRI-1180"]["reason"]
    assert by_code["EQ-8841"]["available"] is False
    assert "学生会" in by_code["EQ-8841"]["reason"]


def test_add_reservation_overlap_then_free_slot():
    with pytest.raises(DomainError, match="重叠"):
        add_reservation(make_state(), {
            "asset_code": "LGT-3308", "who": "摄影社", "start": "2026-11-30T17:00",
            "end": "2026-11-30T18:30", "purpose": "补拍",
        })
    state = add_reservation(make_state(), {
        "asset_code": "LGT-3308", "who": "摄影社", "start": "2026-11-30T19:00",
        "end": "2026-11-30T20:00", "purpose": "补拍", "contact": "13800000000",
    })
    new = state["reservations"][-1]
    assert new["id"] == "RSV-009"
    assert new["status"] == "confirmed"
    report = build_report(state)
    asset = next(a for a in report["assets"] if a["code"] == "LGT-3308")
    assert asset["next_reservation"]["id"] == "RSV-007"
    new_row = next(res for res in report["reservations"] if res["id"] == "RSV-009")
    assert new_row["who"] == "摄影社"
    assert new_row["start_label"].endswith("19:00")


def test_cancel_blocks_checkout_until_conflict_is_resolved():
    state = make_state()
    with pytest.raises(DomainError, match="重叠预约"):
        checkout(state, {
            "asset_code": "EQ-8841", "reservation_id": "RSV-002", "at": "2026-11-30T11:45",
            "due_at": "2026-11-30T13:30", "by": "林师傅",
        })
    state = cancel_reservation(state, "RSV-001")
    loan_state = checkout(state, {
        "asset_code": "EQ-8841", "reservation_id": "RSV-002", "at": "2026-11-30T11:45",
        "due_at": "2026-11-30T13:30", "by": "林师傅", "note": "交接时确认遥控器",
    })
    report = build_report(loan_state)
    loan = next(loan for loan in report["loans"] if loan["id"] == "LN-005")
    assert loan["who"] == "学生会"
    assert loan["reservation_id"] == "RSV-002"
    assert loan["checks"][0]["phase"] == "out"
    assert next(res for res in loan_state["reservations"] if res["id"] == "RSV-002")["status"] == "fulfilled"
    assert not report["conflicts"]


def test_active_loan_blocks_second_checkout():
    with pytest.raises(DomainError, match="仍在借出"):
        checkout(make_state(), {
            "asset_code": "TAB-5512", "who": "学生会", "at": "2026-11-30T13:50",
            "due_at": "2026-11-30T17:00",
        })


def test_return_partial_creates_pending_and_missing_record():
    state = make_state()
    state = return_loan(state, "LN-001", [1, 1, 0], "2026-11-30T13:55", "林师傅", "收纳袋未回")
    loan = next(loan for loan in state["loans"] if loan["id"] == "LN-001")
    assert loan["status"] == "pending"
    assert loan["missing"] == [{"name": "收纳袋", "expected": 1, "actual": 0, "qty": 1}]
    assert loan["checks"][-1]["result"] == "missing"
    report = build_report(state)
    assert any(item["loan_id"] == "LN-001" for item in report["missing"])
    assert next(a for a in report["assets"] if a["code"] == "TRI-1180")["status"] == "pending"


def test_return_all_marks_returned():
    state = return_loan(make_state(), "LN-003", [1, 1, 1], "2026-11-30T16:50", "林师傅")
    loan = next(loan for loan in state["loans"] if loan["id"] == "LN-003")
    assert loan["status"] == "returned"
    assert loan["missing"] == []
    report = build_report(state)
    assert "TAB-5512" not in [row["asset_code"] for row in report["queue"]]


def test_resolve_found_and_lost_paths():
    state = return_loan(make_state(), "LN-001", [1, 1, 0], "2026-11-30T13:55", "林师傅")
    with pytest.raises(DomainError, match="没有待核对"):
        resolve_loan(state, "LN-003", "found", "林师傅", "2026-11-30T14:00")
    state = resolve_loan(state, "LN-001", "found", "林师傅", "2026-11-30T15:00", "收纳袋在柜底找到")
    loan = next(loan for loan in state["loans"] if loan["id"] == "LN-001")
    assert loan["status"] == "returned"
    assert loan["missing"] == []
    assert loan["resolution"] == "found"
    assert loan["checks"][-1]["phase"] == "resolve"
    state2 = return_loan(make_state(), "LN-001", [1, 1, 0], "2026-11-30T13:55", "林师傅")
    state2 = resolve_loan(state2, "LN-001", "lost", "林师傅", "2026-11-30T15:00", "按遗失登记")
    loan2 = next(loan for loan in state2["loans"] if loan["id"] == "LN-001")
    assert loan2["status"] == "returned"
    assert loan2["missing"]
    assert loan2["resolution"] == "lost"


def test_return_number_validation_and_state_validation():
    with pytest.raises(DomainError, match="不能超过"):
        return_loan(make_state(), "LN-001", [2, 1, 1], "2026-11-30T13:55", "林师傅")
    with pytest.raises(DomainError, match="不是借用中"):
        return_loan(make_state(), "LN-004", [1, 1, 1], "2026-11-30T13:55", "林师傅")
    state = make_state()
    state["assets"].append(dict(state["assets"][0]))
    with pytest.raises(DomainError, match="ID 重复"):
        validate_state(state)


def test_exports_include_real_rows_and_missing():
    initial_loans = list(csv.reader(io.StringIO(export_loans_csv(make_state()))))
    assert any(row[0] == "LN-001" and row[5] == "已逾期" for row in initial_loans[1:])
    state = return_loan(make_state(), "LN-001", [1, 1, 0], "2026-11-30T13:55", "林师傅")
    loans = list(csv.reader(io.StringIO(export_loans_csv(state))))
    assert loans[0][0] == "借出单"
    assert any(row[0] == "LN-001" and "收纳袋" in row[-1] for row in loans[1:])
    assets = list(csv.reader(io.StringIO(export_assets_csv(state))))
    assert any(row[1] == "TRI-1180" and row[4] == "待核对" for row in assets[1:])
    queue = list(csv.reader(io.StringIO(export_queue_csv(state))))
    assert any(row[0] == "待核对" and row[1] == "TRI-1180" for row in queue[1:])
    markdown = export_markdown(state)
    assert "# 今日借还台" in markdown
    assert "LN-001" in markdown and "收纳袋" in markdown


def test_reservation_times_are_normalized_to_beijing_time():
    utc_state = add_reservation(seed_state("2026-11-30"), {
        "asset_code": "LGT-3308", "who": "时区测试", "start": "2026-11-30T02:00:00+00:00",
        "end": "2026-11-30T03:00:00+00:00", "purpose": "UTC 输入",
    })
    utc_res = next(r for r in utc_state["reservations"] if r["who"] == "时区测试")
    assert utc_res["start"] == "2026-11-30T10:00+08:00"
    assert utc_res["end"] == "2026-11-30T11:00+08:00"

    naive_state = add_reservation(seed_state("2026-11-30"), {
        "asset_code": "LGT-3308", "who": "无时区测试", "start": "2026-11-30T14:00",
        "end": "2026-11-30T15:00", "purpose": "本地输入",
    })
    naive_res = next(r for r in naive_state["reservations"] if r["who"] == "无时区测试")
    assert naive_res["start"] == "2026-11-30T14:00+08:00"
    assert naive_res["end"] == "2026-11-30T15:00+08:00"
