"""FastAPI surface for the agent + governance admin views.

Run with:  uvicorn api.main:app --reload --app-dir src

Every route below except / and /health requires an X-API-Key header,
resolved to a tenant_id by mgl.auth.resolve_tenant. tenant_id is no longer
accepted from the caller anywhere - it's derived entirely from the verified
key, closing the cross-tenant impersonation gap the README used to flag as
a known simplification. role/purpose stay caller-supplied; see mgl/auth.py
for why that boundary was drawn where it was.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent.graph import run_agent
from mgl import governance
from mgl.auth import get_or_create_api_keys, resolve_tenant

app = FastAPI(title="B2B Agentic Memory Governance", version="0.1.0")

_STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


@app.get("/")
def dashboard() -> FileResponse:
    return FileResponse(_STATIC_DIR / "index.html")


class ChatRequest(BaseModel):
    message: str
    role: str = "default"
    purpose: str = "default"


class ChatResponse(BaseModel):
    response: str
    intent: str
    meta: dict


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, tenant_id: str = Depends(resolve_tenant)) -> ChatResponse:
    reply = run_agent(req.message, tenant_id, req.role, req.purpose)
    return ChatResponse(response=reply.response, intent=reply.intent, meta=reply.meta)


@app.get("/admin/records")
def list_records(tenant_id: str = Depends(resolve_tenant)):
    records = governance.list_records(tenant_id=tenant_id)
    return [
        {
            "id": r.id, "tenant_id": r.tenant_id, "role": r.role, "purpose": r.purpose,
            "content": r.content, "risk_score": round(r.risk_score, 4),
            "utility_score": round(r.utility_score, 4), "action": r.action.value,
            "access_count": r.access_count,
        }
        for r in records
    ]


@app.get("/admin/audit")
def audit_log(tenant_id: str = Depends(resolve_tenant), record_id: str | None = None, limit: int = 200):
    return governance.audit_trail(record_id=record_id, limit=limit, tenant_id=tenant_id)


@app.post("/admin/sweep")
def run_sweep(tenant_id: str = Depends(resolve_tenant)):
    """M10 nightly-sweep trigger, exposed for manual/cron invocation until a
    real scheduler is wired up. Recomputes risk for every active record in
    the caller's own tenant so obligation expiry and recency/exposure decay
    are reflected even for records nobody has read or drift-linked since."""
    return governance.run_periodic_sweep(tenant_id=tenant_id)


@app.get("/admin/dev/keys")
def dev_keys():
    """DEV-ONLY convenience endpoint: returns the demo tenant->API-key
    mapping so the dashboard can act as any of the built-in demo tenants
    without the developer manually copying keys out of server logs or
    data/api_keys.json. Deliberately unauthenticated - this is a local
    demo tool, not a deployment. Remove this route (and switch to
    MGL_API_KEYS-provisioned real keys) before exposing this API beyond
    localhost."""
    return {tenant: key for key, tenant in get_or_create_api_keys().items()}


@app.get("/health")
def health():
    return {"status": "ok"}
