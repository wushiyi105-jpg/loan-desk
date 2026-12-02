"""Generate deterministic tool-branch evidence for Loan Desk v0.1.6.

This script does not call a language model. It drives the real review loop with
a local deterministic decision class so the two planner branches are reproducible.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from loan_desk.app.review import review_markdown, run_review
from loan_desk.app.service import create_desk

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "assets" / "evidence"


class DecisionClient:
    """A deterministic stand-in for the model port; not a language model."""

    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        counts = context["counts"]
        last = history[-1]
        if last["tool"] == "desk_context":
            if counts["attention_loans"] or counts["conflicts"]:
                return {"action": "attention_loans", "args": {}, "reason": "先读需跟进借出"}
            return {"action": "finish", "args": {}, "reason": "没有未归还或待交接设备"}
        if last["tool"] == "attention_loans":
            loan_id = (last.get("result") or {}).get("primary_loan_id")
            if loan_id:
                return {"action": "loan_context", "args": {"loan_id": loan_id}, "reason": "核对第一笔缺件"}
            return {"action": "handover_basis", "args": {}, "reason": "核对处置依据"}
        if last["tool"] == "loan_context":
            return {"action": "handover_basis", "args": {}, "reason": "再看交接规则"}
        return {"action": "finish", "args": {}, "reason": "资料足够"}

    def judge_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        counts = context["counts"]
        if counts["pending"] or counts["overdue"] or counts["conflicts"]:
            return {
                "severity": "high",
                "categories": ["缺件待核对", "逾期", "预约冲突"],
                "rationale": f"{counts['assets']} 台设备，{counts['pending']} 台待核对，{counts['overdue']} 台逾期；不能当作已清台。",
                "citations": [
                    {"source": "metric:待核对", "label": "待核对"},
                    {"source": "metric:逾期", "label": "逾期"},
                    {"source": "loan:LN-002.missing_items", "label": "LN-002 缺件"},
                    {"source": "tool:2", "label": "需跟进借出"},
                ],
                "uncertainties": ["设备实际位置、配件真实数量和借用人身份未验证"],
            }
        return {
            "severity": "none",
            "categories": ["已清台"],
            "rationale": "空台单没有未归还借出、缺件、冲突或待交接。",
            "citations": [{"source": "summary", "label": "摘要"}],
            "uncertainties": ["设备实际位置未验证"],
        }

    def explain_trace(
        self, context: dict[str, Any], history: list[dict[str, Any]], judgment: dict[str, Any],
    ) -> dict[str, Any]:
        counts = context["counts"]
        if counts["pending"] or counts["overdue"] or counts["conflicts"]:
            return {
                "summary": "先核对 LN-002 的 USB 线，再处理 LN-001 逾期和 A-101 预约冲突。",
                "points": ["LN-002 的 USB 线应还 1、实还 0，仍待核对。", "LN-001 已超过应还时间。"],
                "citations": [
                    {"source": "loan:LN-002.missing_items", "label": "LN-002 缺件"},
                    {"source": "asset:A-101.conflict", "label": "A-101 冲突"},
                ],
                "uncertainty": "配件是否落在演播室未验证",
            }
        return {
            "summary": "空台单没有可交接设备，保留记录等待下一次借还。",
            "points": ["没有未归还借出，也没有待交接或冲突。"],
            "citations": [{"source": "summary", "label": "摘要"}],
            "uncertainty": "设备实际位置未验证",
        }

    def generate_memo(
        self, context: dict[str, Any], history: list[dict[str, Any]],
        judgment: dict[str, Any], explanation: dict[str, Any],
    ) -> dict[str, Any]:
        counts = context["counts"]
        if counts["pending"] or counts["overdue"] or counts["conflicts"]:
            body = (
                f"## 当前状态\n\n{counts['assets']} 台设备，{counts['pending']} 台待核对，"
                f"{counts['overdue']} 台逾期，{counts['conflicts']} 组冲突。\n\n"
                "## 需要先处理\n\n- LN-002 缺 USB 线。\n- LN-001 逾期。\n\n"
                "## 交接给下一班\n\n- 现场点数后再关闭缺件。\n\n## 边界\n\n不代替现场确认。"
            )
        else:
            body = "## 当前状态\n\n空台单，没有未归还借出。\n\n## 需要先处理\n\n无。\n\n## 交接给下一班\n\n等待下一次借还。\n\n## 边界\n\n不代替现场确认。"
        return {
            "title": "借还台交接班备忘录（分支证据）",
            "body": body,
            "citations": [{"source": "summary", "label": "摘要"}],
        }

    def propose_fields(self, text: str) -> dict[str, Any]:
        return {"fields": {}, "missing": [], "notes": []}

    def test_connection(self) -> None:
        return None


def _case(name: str, clean: bool) -> dict[str, Any]:
    record = create_desk("blank" if clean else "sample", "2026-11-30")
    review = run_review(record, DecisionClient(), "deterministic decisions")
    return {
        "name": name,
        "record_id": review["source_record_id"],
        "counts": review["counts"],
        "severity": review["judgment"]["severity"],
        "severity_label": review["severity_label"],
        "tools": [item["tool"] for item in review["tool_trace"]],
        "stop_reason": review["stop_reason"],
        "tool_step_count": len(review["tool_trace"]),
        "memo_has_pending": "待处理" in review["memo"]["body"] or "待核实" in review["memo"]["body"],
        "memo_excerpt": review["memo"]["body"][:260],
        "markdown_bytes": len(review_markdown(review).encode("utf-8")),
    }


def main() -> dict:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    result = {
        "version": "v0.1.6",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "decision_source": "local deterministic decision class; not a language model",
        "cases": [
            _case("有逾期/缺件/预约冲突", False),
            _case("空白台单", True),
        ],
    }
    path = EVIDENCE / "loan-desk-v0.1.6-plan-branches.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    result["evidence_file"] = str(path.relative_to(ROOT)).replace("\\", "/")
    result["evidence_bytes"] = path.stat().st_size
    result["evidence_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


if __name__ == "__main__":
    output = main()
    print(json.dumps(output, ensure_ascii=False, indent=2))
