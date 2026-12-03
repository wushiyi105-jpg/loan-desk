"""AI 借还复核：工具反馈规划、判断下限、解释事实、备忘录 409 与确认门槛。"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from fastapi.testclient import TestClient

from loan_desk.app.review import build_context, run_review
from loan_desk.app.service import create_desk
from loan_desk.iface import web
from loan_desk.iface.settings_store import SettingsStore


def _fp() -> str:
    from loan_desk.iface import web
    return web.review_task.config_fingerprint(web.settings_store.ai_config() or {})


class ReviewModel:
    """模拟决策器：每一步读取上一步真实工具结果，而不是固定脚本。"""

    def __init__(self, clean: bool = False) -> None:
        self.clean = clean
        self.calls: list[str] = []

    def propose_fields(self, text: str):
        return {"fields": {}}

    def test_connection(self):
        return None

    def plan_trace(self, context, history):
        self.calls.append(history[-1]["tool"])
        if self.clean:
            return {"action": "finish", "args": {}, "reason": "没有未归还或待交接设备"}
        last = history[-1]
        if last["tool"] == "desk_context":
            counts = last["result"]["counts"]
            if counts["attention_loans"] or counts["conflicts"]:
                return {"action": "attention_loans", "args": {}, "reason": "先看逾期、缺件和冲突"}
            return {"action": "finish", "args": {}, "reason": "没有需要跟进的借出"}
        if last["tool"] == "attention_loans":
            loan_id = last["result"]["primary_loan_id"]
            if loan_id:
                return {"action": "loan_context", "args": {"loan_id": loan_id}, "reason": "核对第一笔缺件"}
            return {"action": "handover_basis", "args": {}, "reason": "核对交接规则"}
        if last["tool"] == "loan_context":
            return {"action": "handover_basis", "args": {}, "reason": "核对处置依据"}
        return {"action": "finish", "args": {}, "reason": "资料足够"}

    def judge_trace(self, context, history):
        if self.clean:
            return {
                "severity": "none",
                "categories": ["已清台"],
                "rationale": "没有未归还借出、缺件、冲突或待交接。",
                "citations": [{"source": "summary", "label": "摘要", "value": ""}],
                "uncertainties": [],
            }
        return {
            "severity": "none",
            "categories": ["缺件待核对", "逾期"],
            "rationale": "有缺件待核对和逾期，先处理再交班。",
            "citations": [
                {"source": "metric:待核对", "label": "待核对", "value": ""},
                {"source": "loan:LN-002.missing_items", "label": "缺件", "value": ""},
                {"source": "bogus:source", "label": "不存在", "value": ""},
            ],
            "uncertainties": [],
        }

    def explain_trace(self, context, history, judgment):
        return {
            "summary": "先核对 LN-002 的 USB 线，再处理 LN-001 逾期。",
            "points": ["LN-002 应还 1 实还 0，缺 1 件。", "LN-001 已超过应还时间。"],
            "citations": [{"source": "loan:LN-002.missing_items", "label": "缺件", "value": ""}],
            "uncertainty": "配件是否在演播室需要现场确认。",
        }

    def generate_memo(self, context, history, judgment, explanation):
        return {
            "title": "借还台交接班备忘录 · 2026-11-30",
            "body": "## 当前状态\n\n先处理缺件和逾期。\n\n## 需要先处理\n\n- LN-002 缺 USB 线。\n\n## 交接给下一班\n\n- 复核缺件后再关闭。\n\n## 边界\n\n不代替现场点数。",
            "citations": [{"source": "loan:LN-002.missing_items", "label": "缺件", "value": ""}],
        }


def _record():
    return create_desk("sample", "2026-11-30")


def _open_sample(client):
    response = client.post("/app/desks/sample", data={"desk_date": "2026-11-30"}, follow_redirects=False)
    assert response.status_code == 303
    return urlparse(response.headers["location"]).path.rsplit("/", 1)[-1]


def test_planner_reads_tool_results_and_seed_review_runs_five_steps():
    model = ReviewModel()
    review = run_review(_record(), model, "fake-model")
    tools = [step["tool"] for step in review["tool_trace"]]
    assert tools == ["desk_context", "attention_loans", "loan_context", "handover_basis", "finish"]
    assert review["stop_reason"] == "finished"
    assert review["judgment"]["severity"] == "high"
    assert review["counts"]["pending"] == 1 and review["counts"]["overdue"] == 1
    assert "USB 线" in review["memo"]["body"]
    assert "待处理" in review["memo"]["body"]
    assert "bogus:source" not in [item["source"] for item in review["judgment"]["citations"]]
    assert any("来源未定位" in item for item in review["judgment"]["uncertainties"])


def test_clean_desk_uses_two_steps_and_none_risk():
    model = ReviewModel(clean=True)
    review = run_review(create_desk("blank", "2026-11-30"), model, "fake-model")
    assert [step["tool"] for step in review["tool_trace"]] == ["desk_context", "finish"]
    assert review["judgment"]["severity"] == "none"
    assert review["counts"]["pending"] == 0


def test_context_does_not_send_borrower_contact_purpose_or_notes():
    context = build_context(_record())
    blob = str(context)
    assert "13800001234" not in blob
    assert "摄影社" not in blob
    assert "拍摄社在 3 号楼外拍" not in blob
    assert "演播室" not in blob
    assert "归还时未找到" not in blob


def test_review_requires_confirmation_and_writes_no_record(tmp_path, monkeypatch):
    store = SettingsStore(tmp_path / "settings.json", tmp_path / ".settings.key")
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: ReviewModel())
    client = TestClient(web.app)
    record_id = _open_sample(client)
    response = client.post(f"/app/desks/{record_id}/review", data={"base_revision": "1"})
    assert response.status_code == 400
    assert "请先勾选发送范围确认" in response.text
    assert not web.store.list("loan-desk-review", 10)


def test_review_page_memo_save_and_stale_revision_keeps_edit(tmp_path, monkeypatch):
    store = SettingsStore(tmp_path / "settings.json", tmp_path / ".settings.key")
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: ReviewModel())
    client = TestClient(web.app)
    record_id = _open_sample(client)
    started = client.post(
        f"/app/desks/{record_id}/review",
        data={
            "base_revision": "1",
            "confirm_send": "yes", "config_fingerprint": _fp(),
        },
        follow_redirects=False,
    )
    assert started.status_code == 303
    location = started.headers["location"]
    match = re.search(r"/app/reviews/([^/]+)", location)
    assert match
    page = client.get(location)
    assert page.status_code == 200
    assert "交接班备忘录" in page.text and "待处理" in page.text
    saved = client.post(
        f"/app/reviews/{match.group(1)}/memo",
        data={
            "expected_revision": "1",
            "memo_title": "晚班交接",
            "memo_body": "先核对 LN-002 的 USB 线。",
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    assert saved.headers["location"].endswith("?saved=1")
    stale_body = "这是旧页面里不能丢的编辑"
    conflict = client.post(
        f"/app/reviews/{match.group(1)}/memo",
        data={
            "expected_revision": "1",
            "memo_title": "晚班交接（旧页）",
            "memo_body": stale_body,
        },
    )
    assert conflict.status_code == 409
    assert stale_body in conflict.text
    assert "页面已更新（2）" in conflict.text
    assert 'name="expected_revision" value="2"' in conflict.text
    follow_up = client.post(
        f"/app/reviews/{match.group(1)}/memo",
        data={
            "expected_revision": "2",
            "memo_title": "晚班交接（已恢复）",
            "memo_body": stale_body,
        },
        follow_redirects=False,
    )
    assert follow_up.status_code == 303


class FeedbackModel(ReviewModel):
    """同一条借还台记录里按上一步工具的真实返回值改选动作，不用 clean 开关。"""

    def __init__(self) -> None:
        super().__init__(clean=False)

    def plan_trace(self, context, history):
        self.calls.append(history[-1]["tool"])
        last = history[-1]
        if last["tool"] == "desk_context":
            return {"action": "attention_loans", "args": {}, "reason": "先读需要跟进的借出"}
        if last["tool"] == "attention_loans":
            if last.get("error"):
                return {"action": "finish", "args": {}, "reason": "跟进清单读取失败，停止并请人工确认"}
            loan_id = last.get("result", {}).get("primary_loan_id")
            if loan_id:
                return {"action": "loan_context", "args": {"loan_id": loan_id}, "reason": "读到第一笔跟进借出"}
            return {"action": "handover_basis", "args": {}, "reason": "工具返回没有跟进借出，改看交接规则"}
        if last["tool"] == "loan_context":
            return {"action": "handover_basis", "args": {}, "reason": "核对处置依据"}
        return {"action": "finish", "args": {}, "reason": "资料足够"}


def test_same_planner_branches_on_controlled_tool_result(monkeypatch):
    import loan_desk.app.review as review_mod

    record = _record()
    real = review_mod.execute_tool
    mode = {"value": "dirty"}

    def controlled(name, args, context):
        if name == "attention_loans":
            if mode["value"] == "error":
                raise review_mod.ReviewError("跟进清单暂时不可读")
            if mode["value"] == "clean":
                return {
                    "loans": [],
                    "conflicts": [],
                    "count": 0,
                    "conflict_count": 0,
                    "primary_loan_id": "",
                    "primary_conflict_asset_id": "",
                    "summary": "没有逾期或待核对借出。",
                    "limits": "",
                }
        return real(name, args, context)

    monkeypatch.setattr(review_mod, "execute_tool", controlled)
    model = FeedbackModel()

    dirty = run_review(record, model, "fake-model")
    assert dirty["tool_trace"][1]["tool"] == "attention_loans"
    assert dirty["tool_trace"][2]["tool"] == "loan_context"
    assert dirty["tool_trace"][2]["args"]["loan_id"] == dirty["tool_trace"][1]["result"]["primary_loan_id"]

    mode["value"] = "clean"
    clean = run_review(record, model, "fake-model")
    assert clean["tool_trace"][1]["result"]["primary_loan_id"] == ""
    assert clean["tool_trace"][2]["tool"] == "handover_basis"

    mode["value"] = "error"
    failed = run_review(record, model, "fake-model")
    assert "不可读" in failed["tool_trace"][1]["error"]
    assert failed["tool_trace"][2]["tool"] == "finish"
    assert "读取失败" in failed["tool_trace"][2]["summary"]
