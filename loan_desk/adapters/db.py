"""SQLite 适配器。业务层不导入这里。"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import JSON, DateTime, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("LOAN_DESK_DB", str(ROOT / "data" / "loan-desk.db")))


class Base(DeclarativeBase):
    pass


class Record(Base):
    __tablename__ = "records"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    status: Mapped[str] = mapped_column(String(16), default="ok")
    fields: Mapped[dict[str, Any]] = mapped_column(JSON)
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class RevisionConflict(Exception):
    """页面提交的 revision 已过时；服务端不静默覆盖。"""

    def __init__(self, current: int) -> None:
        self.current = current
        super().__init__(f"当前 revision={current}")


DB_PATH.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}", future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)


def init_db() -> None:
    """用 Alembic 建/升级 schema；重复启动不会因 records 已存在而失败。"""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{DB_PATH}")
    command.upgrade(cfg, "head")


class SqlStore:
    def save(self, kind: str, status: str, fields: dict[str, Any], result: dict[str, Any], record_id: str) -> str:
        with SessionLocal.begin() as db:
            if db.get(Record, record_id) is not None:
                return record_id
            db.add(Record(id=record_id, kind=kind, status=status, fields=fields, result=result))
        return record_id

    def get(self, record_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(Record, record_id)
            if row is None:
                return None
            return {"id": row.id, "kind": row.kind, "status": row.status, "fields": row.fields,
                    "result": row.result, "created_at": row.created_at.isoformat(),
                    "updated_at": row.updated_at.isoformat()}

    def mutate(
        self,
        record_id: str,
        transform: Callable[[dict[str, Any]], tuple[dict[str, Any], dict[str, Any], str]],
        expected_revision: int | None = None,
    ) -> int:
        """在 SQLite IMMEDIATE 锁内读取、校验、写回整个快照。

        transform 在锁内执行；它抛出的 DomainError 会回滚，不会留下半成品。
        """
        conn = sqlite3.connect(str(DB_PATH), timeout=8, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT fields FROM records WHERE id = ?", (record_id,)).fetchone()
            if row is None:
                conn.rollback()
                raise KeyError(record_id)
            current_fields = json.loads(row["fields"])
            current = int(current_fields.get("revision", 0))
            if expected_revision is not None and current != expected_revision:
                conn.rollback()
                raise RevisionConflict(current)
            state = current_fields.get("state") or {}
            next_state, result, status = transform(state)
            next_fields = {"state": next_state, "revision": current + 1}
            conn.execute(
                "UPDATE records SET status = ?, fields = ?, result = ?, updated_at = ? WHERE id = ?",
                (status, json.dumps(next_fields, ensure_ascii=False), json.dumps(result, ensure_ascii=False),
                 datetime.now(timezone.utc).isoformat(), record_id),
            )
            conn.commit()
            return current + 1
        finally:
            conn.close()

    def update_fields(
        self,
        record_id: str,
        fields: dict[str, Any],
        result: dict[str, Any],
        status: str,
        expected_revision: int | None = None,
    ) -> int:
        """更新非台单记录（如 AI 复核备忘录），仍按 revision 拒绝旧页面覆盖。"""
        conn = sqlite3.connect(str(DB_PATH), timeout=8, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT fields FROM records WHERE id = ?", (record_id,)).fetchone()
            if row is None:
                conn.rollback()
                raise KeyError(record_id)
            current_fields = json.loads(row["fields"])
            current = int(current_fields.get("revision", 0))
            if expected_revision is not None and current != expected_revision:
                conn.rollback()
                raise RevisionConflict(current)
            next_fields = dict(fields)
            next_fields["revision"] = current + 1
            conn.execute(
                "UPDATE records SET status = ?, fields = ?, result = ?, updated_at = ? WHERE id = ?",
                (status, json.dumps(next_fields, ensure_ascii=False), json.dumps(result, ensure_ascii=False),
                 datetime.now(timezone.utc).isoformat(), record_id),
            )
            conn.commit()
            return current + 1
        finally:
            conn.close()

    def list(self, kind: str, limit: int = 20) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rows = db.scalars(select(Record).where(Record.kind == kind).order_by(Record.created_at.desc()).limit(limit)).all()
            return [{"id": r.id, "kind": r.kind, "status": r.status, "summary": r.result.get("summary", ""),
                     "desk_date": r.result.get("desk_date", ""), "created_at": r.created_at.isoformat()}
                    for r in rows]


store = SqlStore()
