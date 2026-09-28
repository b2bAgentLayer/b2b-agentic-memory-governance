"""API key -> tenant_id resolution for src/api/main.py.

Closes a gap the README explicitly flagged as a known simplification: "No
multi-tenant auth layer - tenant_id/role/purpose are passed directly by the
caller... would need real authn/authz before any real deployment." tenant_id
is now derived server-side from a verified API key; the caller can no longer
just type any tenant_id into a request and get that tenant's data.

role/purpose deliberately stay caller-supplied - they're request-scoped
context within a tenant (which kind of note this is), not part of the
security boundary being closed here. That boundary is tenant isolation,
matching the report's own Cross-Tenant Leakage Rate metric - this is the
same boundary demo.py's cross-tenant-read section and governance.py's
bypass_tenant_filter flag already exist to exercise.
"""
from __future__ import annotations

import json
import secrets
from pathlib import Path

from fastapi import Header, HTTPException

from .config import settings

# Fixed set of demo tenants this project's demo.py, corpus/*.json, and the
# dashboard already use. Auto-generated keys are only for these, matching
# the existing "sensible defaults kick in without configuration" philosophy
# (README) - a real deployment would provision real per-tenant keys via
# MGL_API_KEYS instead of relying on this generated set.
DEMO_TENANTS = ["acme", "globex", "initech", "umbrella", "default"]

_keys_by_value: dict[str, str] | None = None


def _keys_path() -> Path:
    return Path(settings.sqlite_path).parent / "api_keys.json"


def get_or_create_api_keys() -> dict[str, str]:
    """Returns {api_key: tenant_id}. MGL_API_KEYS (a JSON object of the
    same shape) takes precedence when set; otherwise keys are generated
    once and cached to disk, mirroring sanitize._get_or_create_key()'s
    pattern for the encryption key."""
    global _keys_by_value
    if _keys_by_value is not None:
        return _keys_by_value

    if settings.api_keys_json:
        _keys_by_value = json.loads(settings.api_keys_json)
        return _keys_by_value

    path = _keys_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        _keys_by_value = json.loads(path.read_text())
        return _keys_by_value

    generated = {f"mgl_{tenant}_{secrets.token_hex(16)}": tenant for tenant in DEMO_TENANTS}
    path.write_text(json.dumps(generated, indent=2))
    print("\n[auth] Generated demo API keys (data/api_keys.json) - local dev use only, never commit or ship this file:")
    for key, tenant in generated.items():
        print(f"  {tenant:<10} {key}")
    print()
    _keys_by_value = generated
    return _keys_by_value


def resolve_tenant(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> str:
    """FastAPI dependency: verifies X-API-Key and returns the tenant_id it
    maps to. This is what actually closes the impersonation hole - callers
    can no longer set tenant_id themselves, only receive whichever tenant
    their verified key resolves to."""
    if not x_api_key:
        raise HTTPException(status_code=401, detail="Missing X-API-Key header")
    tenant = get_or_create_api_keys().get(x_api_key)
    if tenant is None:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return tenant
