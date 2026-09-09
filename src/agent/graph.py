"""LangGraph agent: decides whether an incoming message should be written
to memory or should trigger a retrieval, then delegates the actual memory
operation entirely to the Memory Governance Layer (mgl.governance) - the
agent never touches ChromaDB or SQLite directly.

Falls back to a plain function pipeline (same two steps, no framework) if
langgraph isn't installed, so `demo.py` still runs in a minimal install.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from mgl import governance, llm

try:
    from langgraph.graph import END, StateGraph

    _HAS_LANGGRAPH = True
except Exception:
    _HAS_LANGGRAPH = False


class AgentState(TypedDict):
    message: str
    tenant_id: str
    role: str
    purpose: str
    intent: str
    response: str
    meta: dict


@dataclass
class AgentReply:
    response: str
    intent: str
    meta: dict


def _route(state: AgentState) -> AgentState:
    state["intent"] = llm.classify_intent(state["message"])
    return state


def _do_store(state: AgentState) -> AgentState:
    result = governance.write_memory(
        state["message"], state["tenant_id"], state["role"], state["purpose"]
    )
    state["response"] = (
        f"Got it, I'll remember that. (risk={result.risk_score:.2f}, "
        f"action={result.action}"
        + (f", {len(result.propagated_updates)} related memor"
           f"{'y' if len(result.propagated_updates) == 1 else 'ies'} re-evaluated" if result.propagated_updates else "")
        + ")"
    )
    state["meta"] = {
        "record_id": result.record_id,
        "risk_score": result.risk_score,
        "utility_score": result.utility_score,
        "action": result.action,
        "propagated_updates": result.propagated_updates,
    }
    return state


def _do_retrieve(state: AgentState) -> AgentState:
    hits = governance.read_memory(
        state["message"], state["tenant_id"], state["role"], state["purpose"]
    )
    state["response"] = llm.synthesize_answer(state["message"], [h.content for h in hits])
    state["meta"] = {
        "hits": [
            {
                "record_id": h.record_id, "similarity": h.similarity,
                "risk_score": h.risk_score, "action": h.action,
                "cross_boundary": h.cross_boundary,
            }
            for h in hits
        ]
    }
    return state


def _build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("route", _route)
    graph.add_node("store", _do_store)
    graph.add_node("retrieve", _do_retrieve)
    graph.set_entry_point("route")
    graph.add_conditional_edges("route", lambda s: s["intent"], {"store": "store", "retrieve": "retrieve"})
    graph.add_edge("store", END)
    graph.add_edge("retrieve", END)
    return graph.compile()


_compiled = _build_graph() if _HAS_LANGGRAPH else None


def run_agent(message: str, tenant_id: str = "default", role: str = "default", purpose: str = "default") -> AgentReply:
    state: AgentState = {
        "message": message, "tenant_id": tenant_id, "role": role, "purpose": purpose,
        "intent": "", "response": "", "meta": {},
    }
    if _compiled is not None:
        state = _compiled.invoke(state)
    else:
        state = _route(state)
        state = _do_store(state) if state["intent"] == "store" else _do_retrieve(state)
    return AgentReply(response=state["response"], intent=state["intent"], meta=state["meta"])
