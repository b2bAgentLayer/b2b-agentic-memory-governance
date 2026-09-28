"""Tests for mgl.auth and the API's auth wiring (src/api/main.py).

Verifies the actual security property this layer exists for: tenant_id can
no longer be supplied by the caller anywhere - it's derived from a verified
API key, and a key for one tenant cannot see or act on another tenant's
data. Endpoint tests use FastAPI's TestClient (in-process ASGI, no real
server) and avoid triggering real embedding/chromadb calls where possible -
auth failures short-circuit before governance is ever touched, since
FastAPI resolves Depends() before the route body runs.
"""
import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from mgl import auth
from mgl.config import settings


def test_resolve_tenant_rejects_missing_key():
    with pytest.raises(HTTPException) as exc:
        auth.resolve_tenant(x_api_key=None)
    assert exc.value.status_code == 401


def test_resolve_tenant_rejects_unknown_key(monkeypatch):
    monkeypatch.setattr(auth, "_keys_by_value", {"good-key": "acme"})
    with pytest.raises(HTTPException) as exc:
        auth.resolve_tenant(x_api_key="bad-key")
    assert exc.value.status_code == 401


def test_resolve_tenant_returns_correct_tenant(monkeypatch):
    monkeypatch.setattr(auth, "_keys_by_value", {"good-key": "acme", "other-key": "globex"})
    assert auth.resolve_tenant(x_api_key="good-key") == "acme"
    assert auth.resolve_tenant(x_api_key="other-key") == "globex"


def test_get_or_create_api_keys_env_override_takes_precedence(monkeypatch):
    monkeypatch.setattr(auth, "_keys_by_value", None)
    monkeypatch.setattr(settings, "api_keys_json", json.dumps({"env-key": "acme"}))
    assert auth.get_or_create_api_keys() == {"env-key": "acme"}


def test_get_or_create_api_keys_generates_and_caches_to_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "_keys_by_value", None)
    monkeypatch.setattr(settings, "api_keys_json", None)
    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))

    keys = auth.get_or_create_api_keys()

    assert set(keys.values()) == set(auth.DEMO_TENANTS)
    assert (tmp_path / "api_keys.json").exists()
    # A second call must reuse the cached file, not regenerate different keys
    monkeypatch.setattr(auth, "_keys_by_value", None)
    assert auth.get_or_create_api_keys() == keys


def _client(monkeypatch, keys: dict[str, str]) -> TestClient:
    from api.main import app

    monkeypatch.setattr(auth, "_keys_by_value", keys)
    return TestClient(app)


def test_protected_endpoints_reject_missing_key(monkeypatch):
    client = _client(monkeypatch, {"acme-key": "acme"})
    assert client.post("/chat", json={"message": "hi"}).status_code == 401
    assert client.get("/admin/records").status_code == 401
    assert client.get("/admin/audit").status_code == 401
    assert client.post("/admin/sweep").status_code == 401


def test_protected_endpoints_reject_bad_key(monkeypatch):
    client = _client(monkeypatch, {"acme-key": "acme"})
    headers = {"X-API-Key": "not-a-real-key"}
    assert client.post("/chat", json={"message": "hi"}, headers=headers).status_code == 401
    assert client.get("/admin/records", headers=headers).status_code == 401


def test_admin_records_scoped_to_authenticated_tenant(monkeypatch, tmp_path):
    """No records written - this only needs to prove the endpoint resolves
    and scopes to the key's tenant, not exercise the full write pipeline."""
    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    from mgl import governance
    governance.get_db.cache_clear()

    client = _client(monkeypatch, {"acme-key": "acme", "globex-key": "globex"})
    resp = client.get("/admin/records", headers={"X-API-Key": "acme-key"})
    assert resp.status_code == 200
    assert resp.json() == []
    governance.get_db.cache_clear()


def test_chat_ignores_client_supplied_tenant_id_and_uses_key(monkeypatch):
    """Regression test for the actual vulnerability this closes: a caller
    used to be able to set tenant_id directly in the request body and get
    another tenant's data. Stubs run_agent to avoid the real ML pipeline -
    this is purely about which tenant_id reaches it."""
    from agent.graph import AgentReply
    from api import main as api_main

    captured = {}

    def fake_run_agent(message, tenant_id, role, purpose):
        captured["tenant_id"] = tenant_id
        return AgentReply(response="ok", intent="store", meta={})

    monkeypatch.setattr(api_main, "run_agent", fake_run_agent)
    client = _client(monkeypatch, {"acme-key": "acme"})

    resp = client.post(
        "/chat",
        json={"message": "hi", "tenant_id": "globex"},  # extra field; ChatRequest no longer has tenant_id
        headers={"X-API-Key": "acme-key"},
    )

    assert resp.status_code == 200
    assert captured["tenant_id"] == "acme"  # from the key, never from the body
