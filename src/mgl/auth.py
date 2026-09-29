"""User accounts, password hashing, and JWT-style session tokens for
src/api/main.py.

Replaces the earlier static-API-key-per-tenant scheme with real per-user
login: a user authenticates with a username/password, receives a signed,
expiring session token, and every subsequent request is verified against
that token rather than a caller-supplied identity. tenant_id and role both
now come from the verified user record - the client can no longer set
either one directly (role stays informational within the governance logic
itself, same as before; it's just no longer a free-typed, unverified field
at the API boundary for anything auth-related).

Password hashing (PBKDF2-HMAC-SHA256) and the session token (a hand-rolled
HS256-style JWT: base64url(header).base64url(payload).base64url(HMAC-SHA256
signature)) are both implemented with the standard library only - no bcrypt,
no PyJWT/python-jose. This project's dependency installs have repeatedly hit
a Windows Smart App Control block on compiled extensions in unrelated
packages (see ROADMAP.md / README's troubleshooting notes); avoiding a new
pip dependency here sidesteps that risk entirely, and PBKDF2 + HMAC-SHA256
are both NIST-approved, standard primitives - not a toy substitute.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid

from fastapi import Header, HTTPException

from .config import settings

# Demo tenants this project's corpus/demo/dashboard already use. One demo
# user is seeded per tenant on first run - see seed_demo_users().
DEMO_TENANTS = ["acme", "globex", "initech", "umbrella", "default"]
DEMO_PASSWORD = "demo1234"  # shared across every seeded demo account, deliberately - see seed_demo_users()

_PBKDF2_ITERATIONS = 200_000
_TOKEN_TTL_SECONDS = 24 * 3600  # generous on purpose - a login shouldn't expire mid-demo


def _get_jwt_secret() -> bytes:
    """Mirrors sanitize._get_or_create_key()'s pattern: env override takes
    precedence, otherwise generated once and cached to disk."""
    if settings.jwt_secret:
        return settings.jwt_secret.encode("utf-8")
    from pathlib import Path

    path = Path(settings.sqlite_path).parent / "jwt_secret.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_text().encode("utf-8")
    secret = secrets.token_hex(32)
    path.write_text(secret)
    return secret.encode("utf-8")


# --- Password hashing (PBKDF2-HMAC-SHA256) ---------------------------------


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"{_PBKDF2_ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        iterations_str, salt_b64, digest_b64 = stored.split("$")
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations_str))
    return hmac.compare_digest(actual, expected)


# --- Session tokens (hand-rolled HS256 JWT) ---------------------------------


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_access_token(user_id: str, username: str, tenant_id: str, role: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user_id,
        "username": username,
        "tenant_id": tenant_id,
        "role": role,
        "iat": int(time.time()),
        "exp": int(time.time()) + _TOKEN_TTL_SECONDS,
    }
    signing_input = f"{_b64url_encode(json.dumps(header).encode())}.{_b64url_encode(json.dumps(payload).encode())}"
    signature = hmac.new(_get_jwt_secret(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64url_encode(signature)}"


def decode_access_token(token: str) -> dict:
    """Raises ValueError on any malformed/tampered/expired token."""
    try:
        header_b64, payload_b64, signature_b64 = token.split(".")
    except ValueError:
        raise ValueError("malformed token")

    signing_input = f"{header_b64}.{payload_b64}"
    expected_sig = hmac.new(_get_jwt_secret(), signing_input.encode(), hashlib.sha256).digest()
    actual_sig = _b64url_decode(signature_b64)
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise ValueError("bad signature")

    payload = json.loads(_b64url_decode(payload_b64))
    if payload.get("exp", 0) < time.time():
        raise ValueError("expired")
    return payload


# --- User management ---------------------------------------------------


def seed_demo_users_if_empty() -> None:
    """Called once at API startup. If no users exist yet, creates one demo
    account per DEMO_TENANTS, all sharing DEMO_PASSWORD - deliberately a
    single, memorable password rather than random per-account ones, so a
    live demo can log in as any tenant without needing to look anything up.
    A real deployment would never do this; see the module docstring."""
    from .governance import get_db

    db = get_db()
    if db.user_count() > 0:
        return

    print("\n[auth] Seeding demo user accounts (local dev use only):")
    for tenant in DEMO_TENANTS:
        db.create_user(
            user_id=str(uuid.uuid4()),
            username=tenant,
            password_hash=hash_password(DEMO_PASSWORD),
            tenant_id=tenant,
            role="account_manager",
        )
        print(f"  username={tenant:<10} password={DEMO_PASSWORD}")
    print()


def authenticate(username: str, password: str) -> dict | None:
    """Returns the user row on success, None on bad username/password."""
    from .governance import get_db

    user = get_db().get_user_by_username(username)
    if user is None or not verify_password(password, user["password_hash"]):
        return None
    return user


# --- FastAPI dependency -------------------------------------------------


def get_current_user(authorization: str | None = Header(default=None)) -> dict:
    """FastAPI dependency: verifies the Authorization: Bearer <token>
    header and returns {"user_id", "username", "tenant_id", "role"}. This
    is what closes the impersonation gap - tenant_id and role both come
    from the verified token, never from anything the caller can set
    directly in a request."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or malformed Authorization header")
    token = authorization[len("Bearer "):]
    try:
        payload = decode_access_token(token)
    except ValueError as e:
        raise HTTPException(status_code=401, detail=f"Invalid session token: {e}")
    return {
        "user_id": payload["sub"],
        "username": payload["username"],
        "tenant_id": payload["tenant_id"],
        "role": payload["role"],
    }
