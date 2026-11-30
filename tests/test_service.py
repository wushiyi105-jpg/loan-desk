"""应用与 SQLite：revision、锁内校验、事务回滚和并发借出。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from time import sleep

import pytest

from loan_desk.adapters.db import RevisionConflict, store
from loan_desk.app.service import apply_action, create_desk, make_desk, state_for
from loan_desk.domain.desk import DomainError, build_report, checkout, seed_state


def saved_sample():
    data = create_desk("sample")
    store.save("loan-desk-session", data["status"], data["fields"], data["result"], data["id"])
    return data


def transform_checkout(fields: dict):
    def transform(state: dict):
        sleep(0.015)
        next_state = apply_action(state, "checkout", fields, "林师傅")
        report = build_report(next_state)
        return next_state, report, report["status"]
    return transform


def test_make_desk_uses_state_builder_and_revision_one():
    data = make_desk(seed_state("2026-11-30"), "fixedid")
    assert data["id"] == "fixedid"
    assert data["fields"]["revision"] == 1
    assert data["fields"]["state"]["desk_date"] == "2026-11-30"
    assert data["status"] == "partial"
    assert "2 台待交接" in data["summary"]


def test_apply_action_rejects_unknown_and_keeps_state_pure():
    state = seed_state("2026-11-30")
    before = state_for({"fields": {"state": state}})
    with pytest.raises(DomainError, match="未知写入动作"):
        apply_action(state, "nope", {}, "林师傅")
    assert before["loans"][0]["status"] == "out"


def test_store_mutate_persists_and_stale_revision_is_rejected():
    data = saved_sample()
    record_id = data["id"]
    fields = {"asset_code": "LGT-3308", "who": "学生会", "at": "2026-11-30T13:45",
              "due_at": "2026-11-30T15:30", "by": "林师傅"}
    revision = store.mutate(record_id, transform_checkout(fields), expected_revision=1)
    assert revision == 2
    persisted = store.get(record_id)
    assert persisted["fields"]["revision"] == 2
    assert any(loan["id"] == "LN-005" for loan in persisted["fields"]["state"]["loans"])
    with pytest.raises(RevisionConflict) as conflict:
        store.mutate(record_id, transform_checkout(fields), expected_revision=1)
    assert conflict.value.current == 2


def test_domain_error_rolls_back_whole_transaction():
    data = saved_sample()
    record_id = data["id"]
    bad = {"asset_code": "EQ-8841", "reservation_id": "RSV-002", "at": "2026-11-30T11:45",
           "due_at": "2026-11-30T13:30", "by": "林师傅"}
    with pytest.raises(DomainError, match="重叠预约"):
        store.mutate(record_id, transform_checkout(bad), expected_revision=1)
    persisted = store.get(record_id)
    assert persisted["fields"]["revision"] == 1
    assert not any(loan["id"] == "LN-005" for loan in persisted["fields"]["state"]["loans"])
    assert next(res for res in persisted["fields"]["state"]["reservations"] if res["id"] == "RSV-002")["status"] == "confirmed"


def test_concurrent_checkout_only_one_wins_domain_rule():
    data = saved_sample()
    record_id = data["id"]
    fields = {"asset_code": "LGT-3308", "who": "学生会", "at": "2026-11-30T13:45",
              "due_at": "2026-11-30T15:30", "by": "林师傅"}
    outcomes = []

    def run():
        try:
            revision = store.mutate(record_id, transform_checkout(fields), expected_revision=None)
            return ("ok", revision)
        except DomainError as exc:
            return ("domain", str(exc))
        except Exception as exc:  # pragma: no cover - unexpected database failure
            return ("other", repr(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [pool.submit(run).result() for _ in range(2)]
    kinds = sorted(item[0] for item in outcomes)
    assert kinds == ["domain", "ok"], outcomes
    domain_message = next(item[1] for item in outcomes if item[0] == "domain")
    assert "仍在借出" in domain_message
    persisted = store.get(record_id)
    assert len([loan for loan in persisted["fields"]["state"]["loans"] if loan["asset_id"] == "A-106"]) == 2


def test_reservation_checkout_cannot_outlast_reserved_window():
    state = seed_state("2026-11-30")
    state = {"assets": state["assets"], "reservations": state["reservations"],
             "loans": state["loans"], "desk_date": state["desk_date"], "site": state["site"],
             "as_of": "2026-11-30T11:00:00+08:00"}
    with pytest.raises(DomainError, match="超出预约"):
        checkout(state, {"asset_code": "CAM-2207", "reservation_id": "RSV-003",
                         "at": "2026-11-30T10:10", "due_at": "2026-11-30T16:30", "by": "林师傅"})
