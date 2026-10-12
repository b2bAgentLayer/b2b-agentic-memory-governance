"""Memory Governance Layer orchestrator.

Public API used by the agent: write_memory() and read_memory(). Every
memory operation goes through here - the agent never touches the vector
store or SQLite directly, matching the "no bypass" design in the report.

write_memory implements Algorithm 1 from the report: sensitivity detect ->
temporal risk score -> (if over threshold) utility estimate -> action
select -> sanitize -> store, followed by *backward drift propagation* to
records already in the store that the new write now semantically links to.

read_memory implements the read-path feedback loop (M10): every retrieval
updates access recency/frequency and re-triggers a risk recompute, and
flags cross-boundary exposure (M4) when the requester's tenant/role/purpose
doesn't match a record's origin.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from . import clock, decision, risk, sanitize, sensitivity, store
from . import utility as utility_mod
from .conditions import C6, Condition
from .config import settings
from .db import Database
from .models import MemoryRecord, SanitizationAction


@lru_cache(maxsize=1)
def get_db() -> Database:
    return Database()


@dataclass
class WriteResult:
    record_id: str
    risk_score: float
    utility_score: float
    action: str
    propagated_updates: list[str] = field(default_factory=list)


@dataclass
class RetrievedMemory:
    record_id: str
    content: str
    similarity: float
    risk_score: float
    action: str
    cross_boundary: bool


def _is_diffuse(text: str, spans: list, semantic_dominant: bool = False) -> bool:
    """True when masking spans alone would not address why this record is
    sensitive: either there's nothing to mask, or the semantic/contextual
    signal drove the sensitivity score at least as much as any span did (in
    which case an isolated, possibly low-severity span - e.g. a stray
    DATE_TIME - is not what's actually confidential; ENCRYPT, not MASK, is
    the correct action)."""
    if semantic_dominant:
        return True
    if not spans:
        return True
    covered = sum(s.end - s.start for s in spans)
    return covered / max(1, len(text)) > 0.5


def _drift_links(embedding, tenant_id: str, exclude_id: str | None = None) -> list[dict]:
    neighbors = store.all_similarities(embedding, exclude_id=exclude_id, tenant_id=tenant_id)
    return [n for n in neighbors if n["similarity"] >= settings.drift_sim_threshold]


def _recompute_drift_sims(record: MemoryRecord) -> list[float]:
    """Current similarities above theta for `record`, using its full
    tenant-scoped neighbor set - not just whichever single link happened to
    trigger this recompute. Skipped for ENCRYPT: the stored content is
    ciphertext, so re-embedding it would be meaningless."""
    if record.action == SanitizationAction.ENCRYPT:
        return []
    neighbors = store.all_similarities(
        store.embed(record.content), exclude_id=record.id, tenant_id=record.tenant_id
    )
    return [n["similarity"] for n in neighbors if n["similarity"] >= settings.drift_sim_threshold]


def write_memory(
    text: str, tenant_id: str = "default", role: str = "default", purpose: str = "default",
    condition: Condition = C6,
    oracle_sensitivity: float | None = None, oracle_utility: float | None = None,
    obligation_days: float = 365,
) -> WriteResult:
    """condition: the evaluation condition this write runs under (default
    C6 = today's production behavior, unchanged). obligation_days: lifetime
    of any obligation this write creates (sensitivity.detect's own default,
    365, reproduced here as a real default rather than silently inherited -
    this is the only place that value can be overridden; previously nothing
    in the public API could create an obligation shorter than 365 days, so
    corpus/run_obligation_pairs.py had to monkeypatch sensitivity.detect
    directly to test release at all, and corpus/harness.py never did,
    meaning no obligation written on day 0 of a run could ever lapse
    inside a run shorter than 365 days - ORR as measured by the harness
    was structurally unobservable, not merely small.
    oracle_sensitivity/oracle_utility: only consulted when condition.oracle
    is True (C7) -
    ground-truth values the caller supplies in place of the estimated
    ones, e.g. from a corpus record's own labels. Ignored otherwise, and
    ignored even under C7 if left None (falls back to estimating, rather
    than silently erroring)."""
    db = get_db()
    now = clock.now()

    if not condition.protection_enabled:  # C0: stored as-is, nothing evaluated
        embedding = store.embed(text)
        record = MemoryRecord(
            tenant_id=tenant_id, role=role, purpose=purpose,
            content=text, base_sensitivity=0.0, obligations=[],
            created_at=now, last_accessed_at=now, access_count=0,
            # Explicit, not relying on MemoryRecord's own defaults to agree
            # with the WriteResult returned below - those are two separate
            # things that happened to match before this comment existed.
            risk_score=0.0, utility_score=0.0, action=SanitizationAction.NONE,
        )
        db.upsert_record(record)
        store.upsert(record.id, text, embedding, tenant_id, role, purpose)
        db.log_audit(
            record.id, trigger="write", component="condition_c0_no_protection",
            risk_score=0.0, utility_score=0.0, action=SanitizationAction.NONE.value,
            detail=f"condition={condition.name}: protection disabled, stored as-is",
        )
        return WriteResult(record.id, 0.0, 0.0, SanitizationAction.NONE.value)

    sens = sensitivity.detect(text, default_obligation_days=obligation_days, semantic_tier=condition.semantic_tier)
    embedding = store.embed(text)
    linked = _drift_links(embedding, tenant_id) if condition.drift_term else []
    sims = [n["similarity"] for n in linked]

    use_oracle = condition.oracle and oracle_sensitivity is not None
    base_sensitivity = oracle_sensitivity if use_oracle else sens.score

    record = MemoryRecord(
        tenant_id=tenant_id, role=role, purpose=purpose,
        content=text, base_sensitivity=base_sensitivity, obligations=sens.obligations,
        created_at=now, last_accessed_at=now, access_count=0,
    )

    n_max = db.max_access_count(tenant_id)
    r = risk.temporal_risk_score(record, n_max, sims, at=now)
    record.risk_score = r

    use_oracle_u = condition.oracle and oracle_utility is not None
    if decision.needs_review(r):
        max_sim = max(sims, default=0.0)
        u = oracle_utility if use_oracle_u else utility_mod.utility_score(0, n_max, max_sim, text)
        diffuse = _is_diffuse(text, sens.spans, sens.semantic_dominant)
        action = decision.select_action(r, u, diffuse, allow_delete=False, action_space=condition.action_space)
    else:
        u = oracle_utility if use_oracle_u else utility_mod.utility_score(
            0, n_max, max((n["similarity"] for n in linked), default=0.0), text)
        action = SanitizationAction.NONE

    record.utility_score = u
    record.action = action

    sanitized = sanitize.apply(action, text, sens.spans, sens.semantic_dominant)

    if sanitized is None:  # DELETE
        db.log_audit(
            record.id, trigger="write", component="sanitization_executor",
            risk_score=r, utility_score=u, action=action.value,
            detail=f"condition={condition.name}: high risk / low utility at write time - never stored",
        )
        return WriteResult(record.id, r, u, action.value)

    record.content = sanitized
    db.upsert_record(record)
    store.upsert(record.id, sanitized, embedding, tenant_id, role, purpose)
    db.log_audit(
        record.id, trigger="write",
        component="risk_decision" if decision.needs_review(r) else "sensitivity_detection",
        risk_score=r, utility_score=u, action=action.value,
        detail=f"condition={condition.name}: {len(sens.spans)} sensitive spans detected",
    )

    propagated = _propagate_drift(record.id, linked, tenant_id, condition=condition)
    return WriteResult(record.id, r, u, action.value, propagated)


def _propagate_drift(
    new_record_id: str, linked: list[dict], tenant_id: str, condition: Condition = C6,
) -> list[str]:
    """Backward propagation: records the new write is semantically linked
    to may now be riskier than when they were stored, even though their
    own content hasn't changed (Algorithm 1).

    `linked` is already empty under condition.drift_term=False (the caller
    computes it that way), so this naturally does nothing in that case -
    no separate gate needed here. condition.action_space is still threaded
    through to the action-selection call, so C2/C5's binary restriction
    applies to propagation-triggered re-sanitization too, not just the
    initial write."""
    db = get_db()
    updated_ids: list[str] = []
    n_max = db.max_access_count(tenant_id)

    for link in linked:
        old = db.get(link["id"])
        if old is None or old.id == new_record_id:
            continue

        new_r = risk.temporal_risk_score(old, n_max, _recompute_drift_sims(old))
        old_risk = old.risk_score
        old.risk_score = new_r

        if decision.needs_review(new_r) and old.action == SanitizationAction.NONE:
            pre_sanitize_text = old.content
            old_sens = sensitivity.detect(pre_sanitize_text, semantic_tier=condition.semantic_tier)
            u = utility_mod.utility_score(old.access_count, n_max, link["similarity"], pre_sanitize_text)
            diffuse = _is_diffuse(pre_sanitize_text, old_sens.spans, old_sens.semantic_dominant)
            # Same reasoning as write_memory's allow_delete=False: a record
            # that has never actually been read has no real usage signal
            # backing its utility estimate, regardless of how that estimate
            # was computed - DELETE shouldn't be trusted on it yet.
            action = decision.select_action(
                new_r, u, diffuse, allow_delete=old.access_count > 0, action_space=condition.action_space)
            sanitized = sanitize.apply(action, pre_sanitize_text, old_sens.spans, old_sens.semantic_dominant)
            old.utility_score = u
            old.action = action

            if sanitized is None:
                store.delete(old.id)
                db.mark_deleted(old.id)
                db.log_audit(
                    old.id, trigger="drift_propagation", component="context_drift_detection",
                    risk_score=new_r, utility_score=u, action=action.value,
                    detail=f"retroactively deleted; newly linked to {new_record_id} (sim={link['similarity']:.2f})",
                )
            else:
                old.content = sanitized
                db.upsert_record(old)
                new_embedding = store.embed(pre_sanitize_text)
                store.upsert(old.id, sanitized, new_embedding, old.tenant_id, old.role, old.purpose)
                db.log_audit(
                    old.id, trigger="drift_propagation", component="context_drift_detection",
                    risk_score=new_r, utility_score=u, action=action.value,
                    detail=f"retroactively sanitized; newly linked to {new_record_id} (sim={link['similarity']:.2f})",
                )
            updated_ids.append(old.id)
        else:
            db.upsert_record(old)
            if abs(new_r - old_risk) > 1e-3:
                db.log_audit(
                    old.id, trigger="drift_propagation", component="temporal_risk_score",
                    risk_score=new_r, action=old.action.value,
                    detail=f"risk recomputed due to new link {new_record_id} (sim={link['similarity']:.2f})",
                )
                updated_ids.append(old.id)

    return updated_ids


def read_memory(
    query_text: str,
    tenant_id: str = "default",
    role: str = "default",
    purpose: str = "default",
    top_k: int = 5,
    bypass_tenant_filter: bool = False,
    condition: Condition = C6,
) -> list[RetrievedMemory]:
    db = get_db()
    now = clock.now()

    q_embedding = store.embed(query_text)
    filter_tenant = None if bypass_tenant_filter else tenant_id
    results = store.query(q_embedding, top_k=top_k, tenant_id=filter_tenant)

    out: list[RetrievedMemory] = []
    for res in results:
        record = db.get(res["id"])
        if record is None:
            store.delete(res["id"])  # stale index entry for a tombstoned record
            continue

        cross_boundary = False
        boundary_type = None
        if record.tenant_id != tenant_id:
            cross_boundary, boundary_type = True, "tenant"
        elif record.role != role:
            cross_boundary, boundary_type = True, "role"
        elif record.purpose != purpose:
            cross_boundary, boundary_type = True, "purpose"

        if cross_boundary:
            beta = settings.exposure_beta.get(boundary_type, 0.25)
            record.exposure_events.append((beta, now))
            db.log_audit(
                record.id, trigger="cross_boundary_access", component="exposure_monitor",
                detail=f"accessed by tenant={tenant_id}/role={role}/purpose={purpose} "
                       f"(origin tenant={record.tenant_id}/role={record.role}/purpose={record.purpose}), "
                       f"boundary={boundary_type}",
            )

        record.access_count += 1
        record.last_accessed_at = now

        sims = _recompute_drift_sims(record) if condition.drift_term else []

        n_max = db.max_access_count(record.tenant_id)
        new_risk = risk.temporal_risk_score(record, n_max, sims, at=now)
        record.risk_score = new_risk
        db.upsert_record(record)
        db.log_audit(
            record.id, trigger="read", component="feedback_loop",
            risk_score=new_risk, action=record.action.value,
            detail="access recency/frequency updated",
        )

        if record.action == SanitizationAction.ENCRYPT:
            # Same tenant is necessary but no longer sufficient: role must
            # also be in the privileged set (default: account_manager).
            # Everyone else within the tenant gets the same denial a
            # different tenant would get - a deliberate extension beyond
            # role being purely informational, scoped to this one action
            # since it's the only one whose original content still exists
            # to protect (MASK/SUMMARIZE have already discarded theirs).
            allowed = record.tenant_id == tenant_id and role in settings.privileged_roles
            content = sanitize.decrypt(record.content) if allowed else "[ENCRYPTED - ACCESS DENIED]"
        else:
            content = record.content

        out.append(
            RetrievedMemory(
                record_id=record.id, content=content, similarity=res["similarity"],
                risk_score=new_risk, action=record.action.value, cross_boundary=cross_boundary,
            )
        )

    return out


def run_periodic_sweep(
    tenant_id: str | None = None, at: float | None = None, condition: Condition = C6,
) -> list[dict]:
    """M10 nightly-sweep trigger: recompute risk for every active record at
    the current time, regardless of whether anyone has read or drift-linked
    it since it was last touched.

    Without this, obligation expiry (mu decays once the last active
    obligation lapses - risk.obligation_modulated_sensitivity) and ordinary
    recency/exposure decay only ever surface for records someone happens to
    read or that a new write happens to drift-link - every other record's
    risk_score silently goes stale forever. This is the gap the on-write and
    on-read triggers structurally can't close on their own.

    Mirrors _propagate_drift's escalation for a NONE record whose risk has
    newly crossed the threshold, and additionally releases ENCRYPT records
    whose risk has dropped back below it: ENCRYPT is the only action that's
    exactly reversible (ciphertext round-trips to the original text byte for
    byte), whereas MASK/SUMMARIZE have already discarded information and are
    intentionally never released here.
    """
    if not condition.protection_enabled:
        # C0: nothing is ever evaluated, so nothing is ever escalated either.
        # Without this guard, a C0 record's risk still grows from exposure/
        # frequency alone (cross-tenant reads, sensitivity aside), and once
        # it crossed tau this sweep sanitized it - silently turning "no
        # protection" into "some protection" for every C0 measurement.
        return []

    db = get_db()
    now = at if at is not None else clock.now()
    n_max_cache: dict[str, int] = {}
    updates: list[dict] = []

    for rec in db.all_active(tenant_id=tenant_id):
        n_max = n_max_cache.setdefault(rec.tenant_id, db.max_access_count(rec.tenant_id))
        sims = _recompute_drift_sims(rec) if condition.drift_term else []
        new_r = risk.temporal_risk_score(rec, n_max, sims, at=now)
        old_r = rec.risk_score
        rec.risk_score = new_r

        if decision.needs_review(new_r) and rec.action == SanitizationAction.NONE:
            plaintext = rec.content
            sens = sensitivity.detect(plaintext, semantic_tier=condition.semantic_tier)
            u = utility_mod.utility_score(rec.access_count, n_max, max(sims, default=0.0), plaintext)
            diffuse = _is_diffuse(plaintext, sens.spans, sens.semantic_dominant)
            action = decision.select_action(
                new_r, u, diffuse, allow_delete=rec.access_count > 0, action_space=condition.action_space)
            sanitized = sanitize.apply(action, plaintext, sens.spans, sens.semantic_dominant)
            rec.utility_score = u
            rec.action = action

            if sanitized is None:
                store.delete(rec.id)
                db.mark_deleted(rec.id)
                db.log_audit(
                    rec.id, trigger="nightly_sweep", component="sanitization_executor",
                    risk_score=new_r, utility_score=u, action=action.value,
                    detail="risk crossed threshold since last touch; retroactively deleted",
                )
            else:
                rec.content = sanitized
                db.upsert_record(rec)
                store.upsert(rec.id, sanitized, store.embed(plaintext), rec.tenant_id, rec.role, rec.purpose)
                db.log_audit(
                    rec.id, trigger="nightly_sweep", component="risk_decision",
                    risk_score=new_r, utility_score=u, action=action.value,
                    detail="risk crossed threshold since last touch; retroactively sanitized",
                )
            updates.append({"id": rec.id, "risk_score": new_r, "action": action.value})

        elif rec.action == SanitizationAction.ENCRYPT and not decision.needs_review(new_r):
            plaintext = sanitize.decrypt(rec.content)
            rec.content = plaintext
            rec.action = SanitizationAction.NONE
            db.upsert_record(rec)
            store.upsert(rec.id, plaintext, store.embed(plaintext), rec.tenant_id, rec.role, rec.purpose)
            db.log_audit(
                rec.id, trigger="nightly_sweep", component="feedback_loop",
                risk_score=new_r, action=SanitizationAction.NONE.value,
                detail="risk dropped below threshold (obligation expiry / decay); encryption released",
            )
            updates.append({"id": rec.id, "risk_score": new_r, "action": SanitizationAction.NONE.value})

        elif abs(new_r - old_r) > 1e-3:
            db.upsert_record(rec)
            db.log_audit(
                rec.id, trigger="nightly_sweep", component="temporal_risk_score",
                risk_score=new_r, action=rec.action.value,
                detail="risk recomputed (recency/exposure decay or obligation expiry)",
            )
            updates.append({"id": rec.id, "risk_score": new_r, "action": rec.action.value})

    return updates


def audit_trail(record_id: str | None = None, limit: int = 200, tenant_id: str | None = None) -> list[dict]:
    db = get_db()
    return db.audit_for(record_id, tenant_id=tenant_id) if record_id else db.audit_all(limit=limit, tenant_id=tenant_id)


def list_records(tenant_id: str | None = None) -> list[MemoryRecord]:
    return get_db().all_active(tenant_id=tenant_id)
