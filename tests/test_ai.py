"""AI 草稿与设置：Key 加密、模型失败保留原文、草稿只作候选。"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from fastapi.testclient import TestClient

from loan_desk.iface import web
from loan_desk.iface.config import PRODUCT
from loan_desk.iface.settings_store import SettingsStore
from loan_desk.ports.model_client import ModelError


class FakeModel:
    def __init__(self, fields):
        self.fields = fields

    def propose_fields(self, text: str):
        assert text.strip()
        return {"fields": {k: str(v) for k, v in self.fields.items()}}

    def test_connection(self):
        return None


class FailingModel:
    def propose_fields(self, text: str):
        raise ModelError("timeout", "模型请求超过 20 秒")

    def test_connection(self):
        raise ModelError("http", "Key 无效或没有权限")


def _store(tmp_path):
    return SettingsStore(tmp_path / "settings.json", tmp_path / ".settings.key")


def _open_sample(client):
    response = client.post("/app/desks/sample", data={"desk_date": "2026-11-30"}, follow_redirects=False)
    assert response.status_code == 303
    return urlparse(response.headers["location"]).path.rsplit("/", 1)[-1]


def test_settings_save_encrypts_key_without_calling_model(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(web, "settings_store", store)

    def should_not_call(config):
        raise AssertionError("保存配置不应请求模型")

    monkeypatch.setattr(web, "build_model_client", should_not_call)
    client = TestClient(web.app)
    response = client.post("/app/settings/ai", follow_redirects=False, data={
        "base_url": "https://example.com/v1", "model": "fake-model", "api_key": "sk-test-1234",
    })
    assert response.status_code == 303
    raw = (tmp_path / "settings.json").read_text("utf-8")
    assert "sk-test-1234" not in raw
    assert store.ai_view()["key_mask"].endswith("1234")
    assert "••••1234" in client.get("/app/settings/ai").text


def test_model_failure_keeps_text_and_writes_no_draft(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: FailingModel())
    client = TestClient(web.app)
    text = "这是一段不能丢的原文"
    response = client.post("/app/assistant", data={"text": text})
    assert response.status_code == 200
    assert text in response.text
    assert "模型请求超过 20 秒" in response.text
    assert "回填到表单" not in response.text
    assert not web.store.list("assistant-draft", 10)


def test_unconfigured_assistant_does_not_use_local_rules(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(web, "settings_store", store)
    client = TestClient(web.app)
    text = "没有模型也不能假装成功"
    response = client.post("/app/assistant", data={"text": text})
    assert response.status_code == 200
    assert "尚未保存完整的 Base URL" in response.text
    assert text in response.text


def test_draft_is_a_candidate_that_links_back_to_desk_form(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: FakeModel(PRODUCT["sample"]))
    client = TestClient(web.app)
    record_id = _open_sample(client)
    response = client.post("/app/assistant", data={"text": "样例原文"})
    assert response.status_code == 200
    assert "待确认" in response.text
    match = re.search(rf"/app/desks/{record_id}/assets\?draft=([0-9a-f]+)", response.text)
    assert match, response.text
    filled = client.get(f"/app/desks/{record_id}/assets?draft={match.group(1)}")
    assert filled.status_code == 200
    assert "已带入 AI 助手草稿" in filled.text
    assert "EQ-8841" in filled.text and "新媒体社" in filled.text
    assert "2026-11-30 15:00" in filled.text
    # 草稿缺失字段不会被编造；提交依旧走正式表单校验。
    assert "13800001234" in filled.text


def test_model_test_route_reports_failure_without_saving(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: FailingModel())
    client = TestClient(web.app)
    response = client.post("/app/settings/ai/test", follow_redirects=False)
    assert response.status_code == 200
    assert "Key 无效或没有权限" in response.text
    page = client.get("/app/settings/ai")
    assert "Key 无效或没有权限" in page.text
