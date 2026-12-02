"""Local OpenAI-compatible test double for Loan Desk AI review evidence.

It is NOT a language model. It exercises the real HTTP adapter, tool planning,
judgment, explanation, memo save and revision-conflict paths without a key.
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _review_response(system: str, payload: dict) -> dict | None:
    if "Loan Desk 借还复核规划器" in system:
        context = payload.get("context") or {}
        history = payload.get("history") or []
        counts = context.get("counts") or {}
        last = history[-1] if history else {}
        tool = last.get("tool")
        if tool == "desk_context":
            action = "attention_loans" if counts.get("attention_loans") or counts.get("conflicts") else "finish"
        elif tool == "attention_loans":
            action = "loan_context" if (last.get("result") or {}).get("primary_loan_id") else "handover_basis"
        elif tool == "loan_context":
            action = "handover_basis"
        else:
            action = "finish"
        args: dict = {}
        if action == "loan_context":
            args = {"loan_id": (last.get("result") or {}).get("primary_loan_id") or "LN-002"}
        return {"action": action, "args": args, "reason": f"根据 {tool} 的真实返回继续"}
    if "Loan Desk 借还风险判断" in system:
        context = payload.get("context") or {}
        counts = context.get("counts") or {}
        high = bool(counts.get("pending") or counts.get("overdue") or counts.get("conflicts"))
        medium = bool(counts.get("handover") or counts.get("due_soon"))
        severity = "high" if high else ("medium" if medium else ("low" if counts.get("out") else "none"))
        categories = []
        if counts.get("pending"):
            categories.append("缺件待核对")
        if counts.get("overdue"):
            categories.append("逾期")
        if counts.get("conflicts"):
            categories.append("预约冲突")
        if counts.get("handover"):
            categories.append("待交接")
        if counts.get("due_soon"):
            categories.append("临近应还")
        if not categories:
            categories.append("已清台" if severity == "none" else "借用中")
        return {
            "severity": severity,
            "categories": categories,
            "rationale": (
                f"今天 {counts.get('assets', 0)} 台设备，{counts.get('pending', 0)} 台待核对，"
                f"{counts.get('overdue', 0)} 台逾期，{counts.get('conflicts', 0)} 组预约冲突；"
                + ("不能当作已清台。" if high else "仍需核对现场配件。")
            ),
            "citations": [
                {"source": "metric:待核对", "label": "待核对"},
                {"source": "metric:逾期", "label": "逾期"},
                {"source": "loan:LN-002.missing_items", "label": "LN-002 缺件"},
                {"source": "tool:2", "label": "需跟进借出"},
            ],
            "uncertainties": ["设备实际位置、配件真实数量和借用人身份未验证"],
        }
    if "Loan Desk 借还解释" in system:
        context = payload.get("context") or {}
        counts = context.get("counts") or {}
        return {
            "summary": "先核对 LN-002 的 USB 线，再处理 LN-001 逾期和 A-101 预约冲突。",
            "points": [
                f"今天 {counts.get('assets', 0)} 台设备，{counts.get('handover', 0)} 台待交接，"
                f"{counts.get('out', 0)} 台借用中，{counts.get('overdue', 0)} 台逾期。",
                "LN-002 的 USB 线应还 1、实还 0，仍待核对；LN-001 已超过应还时间。",
                "A-101 有两条预约重叠，交接前先取消一条。",
            ],
            "citations": [
                {"source": "loan:LN-002.missing_items", "label": "LN-002 缺件"},
                {"source": "asset:A-101.conflict", "label": "A-101 冲突"},
            ],
            "uncertainty": "配件是否落在演播室、设备实际位置和借用人身份未验证",
        }
    if "Loan Desk 交接班备忘录" in system:
        context = payload.get("context") or {}
        counts = context.get("counts") or {}
        return {
            "title": f"借还台交接班备忘录 · {(context.get('source') or {}).get('desk_date') or context.get('desk_date')}",
            "body": (
                f"## 当前状态\n\n{counts.get('assets', 0)} 台设备，{counts.get('handover', 0)} 台待交接，"
                f"{counts.get('out', 0)} 台借用中，{counts.get('overdue', 0)} 台逾期，"
                f"{counts.get('pending', 0)} 台待核对，{counts.get('conflicts', 0)} 组预约冲突。\n\n"
                "## 需要先处理\n\n- LN-002 缺 USB 线，配件应还 1、实还 0，先核对后再关闭。\n"
                "- LN-001 已逾期，先登记归还或联系借用人。\n- A-101 预约重叠，先取消一条。\n\n"
                "## 交接给下一班\n\n- 按预约开始时间处理待交接设备，配件逐项点数。\n\n"
                "## 边界\n\n不代替现场点数和借用人确认。"
            ),
            "citations": [
                {"source": "loan:LN-002.missing_items", "label": "LN-002 缺件"},
                {"source": "metric:逾期", "label": "逾期"},
            ],
        }
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "LoanDeskLocalStub/0.0"
    log_path: Path | None = None

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
            messages = payload.get("messages") or []
            system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
            user = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
        except (json.JSONDecodeError, AttributeError):
            self.send_error(400, "bad json")
            return
        if "只回复 ok" in user:
            content = "ok"
        else:
            try:
                review = _review_response(system, json.loads(user))
            except (json.JSONDecodeError, AttributeError):
                review = None
            content = json.dumps(
                review if review is not None else {"fields": {}, "missing": [], "notes": []},
                ensure_ascii=False,
            )
        body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        if self.log_path:
            with self.log_path.open("a", encoding="utf-8") as out:
                out.write(json.dumps({"user": user, "returned": json.loads(content)}, ensure_ascii=False) + "\n")

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8812)
    parser.add_argument("--log", default="")
    args = parser.parse_args()
    Handler.log_path = Path(args.log) if args.log else None
    if Handler.log_path:
        Handler.log_path.parent.mkdir(parents=True, exist_ok=True)
        Handler.log_path.write_text("", encoding="utf-8")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
