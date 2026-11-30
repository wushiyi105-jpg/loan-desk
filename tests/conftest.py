"""测试隔离：数据库放到临时目录，设置文件不碰仓库 data。"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEST_DB = ROOT / ".pytest-data" / "loan-desk-test.db"
TEST_DB.parent.mkdir(parents=True, exist_ok=True)
TEST_DB.unlink(missing_ok=True)
os.environ["LOAN_DESK_DB"] = str(TEST_DB)
os.environ.setdefault("LOAN_DESK_SECRET", "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=")


@pytest.fixture(autouse=True)
def clean_records():
    import loan_desk.adapters.db as db

    db.init_db()
    with sqlite3.connect(str(db.DB_PATH)) as conn:
        conn.execute("DELETE FROM records")
        conn.commit()
    yield
    with sqlite3.connect(str(db.DB_PATH)) as conn:
        conn.execute("DELETE FROM records")
        conn.commit()


@pytest.fixture
def isolated_settings(tmp_path, monkeypatch):
    import loan_desk.iface.web as web
    from loan_desk.iface.settings_store import SettingsStore

    store = SettingsStore(tmp_path / "settings.json", tmp_path / ".settings.key")
    monkeypatch.setattr(web, "settings_store", store)
    return store


@pytest.fixture
def client(isolated_settings):
    from fastapi.testclient import TestClient

    import loan_desk.iface.web as web

    web.app.dependency_overrides.clear()
    with TestClient(web.app) as test_client:
        yield test_client
