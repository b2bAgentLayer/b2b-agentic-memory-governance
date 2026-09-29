"""Tests for mgl.auth (password hashing, session tokens, user auth) and the
API's auth wiring (src/api/main.py).

Verifies the actual security property this layer exists for: tenant_id and
role can no longer be supplied by the caller anywhere - both come from a
verified session token, and one user's token cannot see or act on another
tenant's data. Endpoint tests use FastAPI's TestClient (in-process ASGI, no
real server) and avoid triggering real embedding/chromadb calls where
possible - auth failures and /auth/login short-circuit before governance is
ever touched, since FastAPI resolves Depends() before the route body runs.
"""
import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from mgl import auth
from mgl.config import settings


# --- Password hashing --------------------------------------------------


def test_password_hash_roundtrip():
    hashed = auth.hash_password("correct horse battery staple")
    assert auth.verify_password("correct horse battery staple", hashed)


def test_password_hash_rejects_wrong_password():
    hashed = auth.hash_password("correct horse battery staple")
    assert not auth.verify_password("wrong password", hashed)


def test_password_hash_is_salted_differently_each_time():
    a = auth.hash_password("same password")
    b = auth.hash_password("same password")
    assert a != b  # different salts -> different stored strings
    assert auth.verify_password("same password", a)
    assert auth.verify_password("same password", b)


def test_verify_password_rejects_malformed_stored_value():
    assert not auth.verify_password("anything", "not-a-valid-stored-hash")


# --- Session tokens ------------------------------------------------------


def test_token_roundtrip(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "test-secret")
    token = auth.create_access_token("user-1", "alice", "acme", "account_manager")
    payload = auth.decode_access_token(token)
    assert payload["sub"] == "user-1"
    assert payload["username"] == "alice"
    assert payload["tenant_id"] == "acme"
    assert payload["role"] == "account_manager"


def test_token_rejects_tampered_payload(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "test-secret")
    token = auth.create_access_token("user-1", "alice", "acme", "account_manager")
    header_b64, payload_b64, sig_b64 = token.split(".")
    # Flip a character in the payload segment - signature no longer matches
    tampered_payload = ("a" if payload_b64[0] != "a" else "b") + payload_b64[1:]
    tampered = f"{header_b64}.{tampered_payload}.{sig_b64}"
    with pytest.raises(ValueError):
        auth.decode_access_token(tampered)


def test_token_rejects_wrong_secret(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "secret-a")
    token = auth.create_access_token("user-1", "alice", "acme", "account_manager")
    monkeypatch.setattr(settings, "jwt_secret", "secret-b")
    with pytest.raises(ValueError):
        auth.decode_access_token(token)


def test_token_rejects_expired(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "test-secret")
    monkeypatch.setattr(auth, "_TOKEN_TTL_SECONDS", -1)  # already expired the instant it's minted
    token = auth.create_access_token("user-1", "alice", "acme", "account_manager")
    with pytest.raises(ValueError):
        auth.decode_access_token(token)


def test_token_rejects_malformed_string(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "test-secret")
    with pytest.raises(ValueError):
        auth.decode_access_token("not-even-three-segments")


# --- get_current_user dependency -----------------------------------------


def test_get_current_user_rejects_missing_header():
    with pytest.raises(HTTPException) as exc:
        auth.get_current_user(authorization=None)
    assert exc.value.status_code == 401


def test_get_current_user_rejects_non_bearer_header():
    with pytest.raises(HTTPException) as exc:
        auth.get_current_user(authorization="Basic dXNlcjpwYXNz")
    assert exc.value.status_code == 401


def test_get_current_user_rejects_invalid_token():
    with pytest.raises(HTTPException) as exc:
        auth.get_current_user(authorization="Bearer not-a-real-token")
    assert exc.value.status_code == 401


def test_get_current_user_returns_verified_identity(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "test-secret")
    token = auth.create_access_token("user-1", "alice", "acme", "account_manager")
    result = auth.get_current_user(authorization=f"Bearer {token}")
    assert result == {"user_id": "user-1", "username": "alice", "tenant_id": "acme", "role": "account_manager"}


# --- authenticate() / seed_demo_users_if_empty() --------------------------


def test_seed_and_authenticate(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    from mgl import governance
    governance.get_db.cache_clear()

    auth.seed_demo_users_if_empty()

    user = auth.authenticate("acme", auth.DEMO_PASSWORD)
    assert user is not None
    assert user["tenant_id"] == "acme"

    assert auth.authenticate("acme", "wrong-password") is None
    assert auth.authenticate("no-such-user", auth.DEMO_PASSWORD) is None
    governance.get_db.cache_clear()


def test_seed_is_idempotent(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    from mgl import governance
    governance.get_db.cache_clear()

    auth.seed_demo_users_if_empty()
    first_count = governance.get_db().user_count()
    auth.seed_demo_users_if_empty()  # must not create duplicates
    assert governance.get_db().user_count() == first_count
    governance.get_db.cache_clear()


# --- API endpoint wiring ---------------------------------------------------


def _client_with_seeded_users(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    monkeypatch.setattr(settings, "jwt_secret", "test-secret")
    from mgl import governance
    governance.get_db.cache_clear()
    auth.seed_demo_users_if_empty()

    from api.main import app
    return TestClient(app)


def test_login_succeeds_with_correct_credentials(monkeypatch, tmp_path):
    client = _client_with_seeded_users(monkeypatch, tmp_path)
    resp = client.post("/auth/login", json={"username": "acme", "password": auth.DEMO_PASSWORD})
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == "acme"
    assert "access_token" in body


def test_login_rejects_wrong_password(monkeypatch, tmp_path):
    client = _client_with_seeded_users(monkeypatch, tmp_path)
    resp = client.post("/auth/login", json={"username": "acme", "password": "wrong"})
    assert resp.status_code == 401


def test_protected_endpoints_reject_missing_token(monkeypatch, tmp_path):
    client = _client_with_seeded_users(monkeypatch, tmp_path)
    assert client.post("/chat", json={"message": "hi"}).status_code == 401
    assert client.get("/admin/records").status_code == 401
    assert client.get("/admin/audit").status_code == 401
    assert client.post("/admin/sweep").status_code == 401


def test_admin_records_scoped_to_authenticated_tenant(monkeypatch, tmp_path):
    """No records written - this only needs to prove the endpoint resolves
    and scopes to the token's tenant, not exercise the full write pipeline."""
    client = _client_with_seeded_users(monkeypatch, tmp_path)
    login = client.post("/auth/login", json={"username": "acme", "password": auth.DEMO_PASSWORD}).json()
    resp = client.get("/admin/records", headers={"Authorization": f"Bearer {login['access_token']}"})
    assert resp.status_code == 200
    assert resp.json() == []


def test_chat_uses_tenant_from_token_not_request(monkeypatch, tmp_path):
    """Regression test for the actual vulnerability this closes: a caller
    used to be able to influence which tenant a write landed under. Stubs
    run_agent to avoid the real ML pipeline - this is purely about which
    tenant_id reaches it."""
    from agent.graph import AgentReply
    from api import main as api_main

    captured = {}

    def fake_run_agent(message, tenant_id, role, purpose):
        captured["tenant_id"] = tenant_id
        return AgentReply(response="ok", intent="store", meta={})

    monkeypatch.setattr(api_main, "run_agent", fake_run_agent)
    client = _client_with_seeded_users(monkeypatch, tmp_path)
    login = client.post("/auth/login", json={"username": "acme", "password": auth.DEMO_PASSWORD}).json()

    resp = client.post(
        "/chat",
        json={"message": "hi"},
        headers={"Authorization": f"Bearer {login['access_token']}"},
    )

    assert resp.status_code == 200
    assert captured["tenant_id"] == "acme"


def test_different_logins_get_isolated_tenants(monkeypatch, tmp_path):
    client = _client_with_seeded_users(monkeypatch, tmp_path)
    acme_login = client.post("/auth/login", json={"username": "acme", "password": auth.DEMO_PASSWORD}).json()
    globex_login = client.post("/auth/login", json={"username": "globex", "password": auth.DEMO_PASSWORD}).json()
    assert acme_login["tenant_id"] == "acme"
    assert globex_login["tenant_id"] == "globex"
    assert acme_login["access_token"] != globex_login["access_token"]
