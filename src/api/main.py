"""FastAPI surface for the agent + governance admin views.

Run with:  uvicorn api.main:app --reload --app-dir src
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent.graph import run_agent
from mgl import governance

app = FastAPI(title="B2B Agentic Memory Governance", version="0.1.0")

_STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


@app.get("/")
def dashboard() -> FileResponse:
    return FileResponse(_STATIC_DIR / "index.html")


class ChatRequest(BaseModel):
    message: str
    tenant_id: str = "default"
    role: str = "default"
    purpose: str = "default"


class ChatResponse(BaseModel):
    response: str
    intent: str
    meta: dict


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    reply = run_agent(req.message, req.tenant_id, req.role, req.purpose)
    return ChatResponse(response=reply.response, intent=reply.intent, meta=reply.meta)


@app.get("/admin/records")
def list_records(tenant_id: str | None = None):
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
def audit_log(record_id: str | None = None, limit: int = 200):
    return governance.audit_trail(record_id=record_id, limit=limit)


@app.get("/health")
def health():
    return {"status": "ok"}
