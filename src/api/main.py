"""FastAPI surface for the agent + governance admin views.

Run with:  uvicorn api.main:app --reload --app-dir src

POST /auth/login with {username, password} returns a session token. Every
route below except /, /health, and /auth/login requires
Authorization: Bearer <token>, verified by mgl.auth.get_current_user.
tenant_id and role both come from the verified user - the caller can no
longer set either in a request and get another tenant's data. purpose stays
caller-supplied; see mgl/auth.py for why that boundary was drawn there.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent.graph import run_agent
from mgl import governance
from mgl.auth import authenticate, create_access_token, get_current_user, seed_demo_users_if_empty


@asynccontextmanager
async def _lifespan(app: FastAPI):
    seed_demo_users_if_empty()
    yield


app = FastAPI(title="B2B Agentic Memory Governance", version="0.1.0", lifespan=_lifespan)

_STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


@app.get("/")
def dashboard() -> FileResponse:
    return FileResponse(_STATIC_DIR / "index.html")


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    tenant_id: str
    role: str


@app.post("/auth/login", response_model=LoginResponse)
def login(req: LoginRequest) -> LoginResponse:
    user = authenticate(req.username, req.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    token = create_access_token(user["id"], user["username"], user["tenant_id"], user["role"])
    return LoginResponse(
        access_token=token, username=user["username"], tenant_id=user["tenant_id"], role=user["role"]
    )


@app.get("/auth/me")
def me(user: dict = Depends(get_current_user)):
    return user


class ChatRequest(BaseModel):
    message: str
    role: str = "default"
    purpose: str = "default"


class ChatResponse(BaseModel):
    response: str
    intent: str
    meta: dict


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, user: dict = Depends(get_current_user)) -> ChatResponse:
    reply = run_agent(req.message, user["tenant_id"], req.role, req.purpose)
    return ChatResponse(response=reply.response, intent=reply.intent, meta=reply.meta)


@app.get("/admin/records")
def list_records(user: dict = Depends(get_current_user)):
    records = governance.list_records(tenant_id=user["tenant_id"])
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
def audit_log(user: dict = Depends(get_current_user), record_id: str | None = None, limit: int = 200):
    return governance.audit_trail(record_id=record_id, limit=limit, tenant_id=user["tenant_id"])


@app.post("/admin/sweep")
def run_sweep(user: dict = Depends(get_current_user)):
    """M10 nightly-sweep trigger, exposed for manual/cron invocation until a
    real scheduler is wired up. Recomputes risk for every active record in
    the caller's own tenant so obligation expiry and recency/exposure decay
    are reflected even for records nobody has read or drift-linked since."""
    return governance.run_periodic_sweep(tenant_id=user["tenant_id"])


@app.get("/health")
def health():
    return {"status": "ok"}
