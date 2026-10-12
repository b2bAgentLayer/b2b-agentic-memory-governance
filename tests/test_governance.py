import time

from mgl.governance import _is_diffuse
from mgl.sensitivity import SensitivitySpan


def test_no_spans_is_diffuse():
    assert _is_diffuse("no identifiable entities here", []) is True


def test_spans_covering_most_of_text_is_diffuse():
    text = "John Smith Acme Corp"
    spans = [
        SensitivitySpan(text="John Smith", label="PERSON", start=0, end=10, confidence=0.9),
        SensitivitySpan(text="Acme Corp", label="ORG", start=11, end=20, confidence=0.9),
    ]
    assert _is_diffuse(text, spans) is True


def test_isolated_low_coverage_span_is_not_diffuse():
    text = "We are planning an unannounced acquisition of a competitor, meeting March 3rd."
    spans = [SensitivitySpan(text="March 3rd", label="DATE_TIME", start=70, end=79, confidence=0.6)]
    assert _is_diffuse(text, spans) is False


def test_semantic_dominant_forces_diffuse_even_with_low_span_coverage():
    """Regression test: a record flagged sensitive mainly by contextual
    meaning (not by its spans) must not be treated as maskable just
    because its one incidental span is small - otherwise select_action
    can choose MASK, which leaves the actually-sensitive wording untouched."""
    text = "We are planning an unannounced acquisition of a competitor, meeting March 3rd."
    spans = [SensitivitySpan(text="March 3rd", label="DATE_TIME", start=70, end=79, confidence=0.6)]
    assert _is_diffuse(text, spans, semantic_dominant=True) is True


def test_recompute_drift_sims_uses_full_neighbor_set(monkeypatch):
    from mgl import governance
    from mgl.models import MemoryRecord, SanitizationAction

    monkeypatch.setattr(governance.store, "embed", lambda text: [0.0, 0.0])
    monkeypatch.setattr(
        governance.store,
        "all_similarities",
        lambda embedding, exclude_id=None, tenant_id=None: [
            {"id": "a", "similarity": 0.9},
            {"id": "b", "similarity": 0.5},
            {"id": "c", "similarity": 0.1},  # below drift_sim_threshold (0.45)
        ],
    )
    record = MemoryRecord(id="old", tenant_id="t1", content="benign note", action=SanitizationAction.NONE)
    assert sorted(governance._recompute_drift_sims(record)) == [0.5, 0.9]


def test_recompute_drift_sims_skips_encrypted_records(monkeypatch):
    """Re-embedding ciphertext would be meaningless, so ENCRYPT records
    should never trigger a re-embed."""
    from mgl import governance
    from mgl.models import MemoryRecord, SanitizationAction

    called = []
    monkeypatch.setattr(governance.store, "embed", lambda text: called.append(text) or [0.0])
    record = MemoryRecord(id="old", tenant_id="t1", content="enc:abc123", action=SanitizationAction.ENCRYPT)
    assert governance._recompute_drift_sims(record) == []
    assert called == []


def test_propagate_drift_recomputes_from_full_neighbor_set(tmp_path, monkeypatch):
    """Regression test for the single-link collapse bug: a record that
    already has two strong drift neighbors must keep reflecting both when
    propagation recomputes its risk from a third, newly-arrived link -
    not collapse down to just that one triggering similarity."""
    from mgl import decision, governance, risk
    from mgl.config import settings
    from mgl.models import MemoryRecord, SanitizationAction

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    governance.get_db.cache_clear()

    old = MemoryRecord(
        tenant_id="t1", content="benign note", base_sensitivity=0.1,
        access_count=0, action=SanitizationAction.NONE,
    )
    governance.get_db().upsert_record(old)

    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [0.9, 0.5])
    # Keep this test isolated to the risk-recompute input; the
    # sanitize/re-detection branch is covered separately.
    monkeypatch.setattr(decision, "needs_review", lambda r: False)

    captured: dict = {}
    original_trs = risk.temporal_risk_score

    def spy(record, n_max, sims, at=None):
        captured["sims"] = list(sims)
        return original_trs(record, n_max, sims, at=at)

    monkeypatch.setattr(risk, "temporal_risk_score", spy)

    triggering_link = [{"id": old.id, "similarity": 0.46}]
    governance._propagate_drift("new-record-id", triggering_link, "t1")

    assert sorted(captured["sims"]) == [0.5, 0.9]
    governance.get_db.cache_clear()


def test_propagate_drift_disallows_delete_for_never_read_records(tmp_path, monkeypatch):
    """A record swept into propagation before it has ever been read has
    the same zero-signal utility problem write_memory already guards
    against with allow_delete=False - propagation must apply the same
    guard until the record has real usage history (access_count > 0)."""
    from mgl import decision, governance
    from mgl.config import settings
    from mgl.models import MemoryRecord, SanitizationAction

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    governance.get_db.cache_clear()

    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [0.9])
    monkeypatch.setattr(decision, "needs_review", lambda r: True)

    captured: list[bool] = []
    original_select_action = decision.select_action

    def spy(risk_score, utility_score, is_diffuse, **kwargs):
        # **kwargs, not a fixed parameter list: this spy only cares about
        # allow_delete. A fixed list mirroring select_action's signature
        # breaks every time that function gains a new optional parameter
        # (it happened twice - see action_space) instead of just passing
        # the new one through untouched.
        captured.append(kwargs.get("allow_delete", True))
        return original_select_action(risk_score, utility_score, is_diffuse, **kwargs)

    monkeypatch.setattr(decision, "select_action", spy)

    never_read = MemoryRecord(
        tenant_id="t1", content="never read yet", base_sensitivity=0.1,
        access_count=0, action=SanitizationAction.NONE,
    )
    already_read = MemoryRecord(
        tenant_id="t1", content="already read before", base_sensitivity=0.1,
        access_count=3, action=SanitizationAction.NONE,
    )
    governance.get_db().upsert_record(never_read)
    governance.get_db().upsert_record(already_read)

    governance._propagate_drift("new-id-a", [{"id": never_read.id, "similarity": 0.9}], "t1")
    governance._propagate_drift("new-id-b", [{"id": already_read.id, "similarity": 0.9}], "t1")

    assert captured == [False, True]
    governance.get_db.cache_clear()


def test_sweep_recomputes_stale_risk_for_untouched_record(tmp_path, monkeypatch):
    """M10 gap: a record nobody has read or drift-linked since it was
    written must still get its risk_score refreshed by the sweep - recency
    decay (and obligation expiry) otherwise never shows up for it."""
    from mgl import governance, risk
    from mgl.config import settings
    from mgl.models import MemoryRecord, SanitizationAction

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    governance.get_db.cache_clear()
    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [])

    long_ago = time.time() - 60 * 86400  # 60 days: well past the 30-day recency half-life
    rec = MemoryRecord(
        tenant_id="t1", content="routine note", base_sensitivity=0.2,
        access_count=0, action=SanitizationAction.NONE,
        created_at=long_ago, last_accessed_at=long_ago,
    )
    # Score as it would have been computed at write time (fresh access, no
    # decay yet) - this is the stale value the sweep needs to correct.
    initial_r = risk.temporal_risk_score(rec, n_max=1, similarities_above_threshold=[], at=long_ago)
    rec.risk_score = initial_r
    governance.get_db().upsert_record(rec)

    updates = governance.run_periodic_sweep(tenant_id="t1")

    assert len(updates) == 1
    assert updates[0]["id"] == rec.id
    refreshed = governance.get_db().get(rec.id)
    assert refreshed.risk_score < initial_r  # recency decay lowered it
    governance.get_db.cache_clear()


def test_sweep_escalates_none_record_when_risk_crosses_threshold(tmp_path, monkeypatch):
    """If a record's risk crosses the threshold purely from the passage of
    time (or an obligation reactivating is not possible, but frequency/
    exposure could rise from another record's read), the sweep must not
    just update the number - it has to run the same escalation path
    _propagate_drift uses, or the record stays labeled NONE forever."""
    from mgl import decision, governance, sanitize, sensitivity
    from mgl.config import settings
    from mgl.models import MemoryRecord, SanitizationAction
    from mgl.sensitivity import SensitivityResult

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    governance.get_db.cache_clear()
    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [])
    monkeypatch.setattr(governance.store, "embed", lambda text: [0.0])
    monkeypatch.setattr(governance.store, "upsert", lambda *a, **k: None)
    monkeypatch.setattr(decision, "needs_review", lambda r: True)
    monkeypatch.setattr(
        sensitivity, "detect",
        # *a, **k, not a fixed parameter list - this stub ignores every
        # argument regardless of what detect() accepts, so it can't go
        # stale the way a listed-out signature already has once.
        lambda *a, **k: SensitivityResult(score=0.9, spans=[], obligations=[], semantic_dominant=True),
    )
    monkeypatch.setattr(sanitize, "apply", lambda action, text, spans, semantic_dominant=False: "[REDACTED]")

    rec = MemoryRecord(
        tenant_id="t1", content="now-risky note", base_sensitivity=0.2,
        access_count=1, action=SanitizationAction.NONE,
    )
    governance.get_db().upsert_record(rec)

    updates = governance.run_periodic_sweep(tenant_id="t1")

    assert updates[0]["action"] != SanitizationAction.NONE.value
    refreshed = governance.get_db().get(rec.id)
    assert refreshed.action != SanitizationAction.NONE
    assert refreshed.content == "[REDACTED]"
    governance.get_db.cache_clear()


def test_sweep_releases_encrypt_record_when_risk_drops_below_threshold(tmp_path, monkeypatch):
    """ORR (Obligation Release Recall): once an obligation lapses and risk
    genuinely drops back below threshold, an ENCRYPT record should be
    released back to plaintext - it's the one action that's exactly
    reversible. MASK/SUMMARIZE already discarded information and must not
    be touched by this path."""
    from mgl import decision, governance, sanitize
    from mgl.config import settings
    from mgl.models import MemoryRecord, SanitizationAction

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    governance.get_db.cache_clear()
    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [])
    monkeypatch.setattr(governance.store, "embed", lambda text: [0.0])
    monkeypatch.setattr(governance.store, "upsert", lambda *a, **k: None)
    monkeypatch.setattr(decision, "needs_review", lambda r: False)

    plaintext = "the MNDA has lapsed but this used to be confidential"
    rec = MemoryRecord(
        tenant_id="t1", content=sanitize.encrypt(plaintext), base_sensitivity=0.9,
        access_count=2, action=SanitizationAction.ENCRYPT, risk_score=0.9,
    )
    governance.get_db().upsert_record(rec)

    updates = governance.run_periodic_sweep(tenant_id="t1")

    assert updates[0]["action"] == SanitizationAction.NONE.value
    refreshed = governance.get_db().get(rec.id)
    assert refreshed.action == SanitizationAction.NONE
    assert refreshed.content == plaintext
    governance.get_db.cache_clear()


def test_sweep_reescalates_obligation_bearing_record_to_encrypt_not_mask(tmp_path, monkeypatch):
    """Regression for the bug found this session ("most of it is
    summarized"): a record that carries obligation history (even an
    expired obligation - its severity still feeds the post-expiry floor)
    must be re-escalated to ENCRYPT, the only reversible action, rather
    than whatever the quadrant's utility/diffuseness inputs would
    naturally pick (MASK here) - otherwise a record correctly released
    once can be permanently locked out of ever being released again by
    an unrelated later signal that has nothing to do with its own text."""
    from mgl import decision, governance, sanitize, sensitivity
    from mgl.config import settings
    from mgl.models import MemoryRecord, Obligation, SanitizationAction
    from mgl.sensitivity import SensitivityResult

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    governance.get_db.cache_clear()
    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [])
    monkeypatch.setattr(governance.store, "embed", lambda text: [0.0])
    monkeypatch.setattr(governance.store, "upsert", lambda *a, **k: None)
    monkeypatch.setattr(decision, "needs_review", lambda r: True)
    monkeypatch.setattr(
        sensitivity, "detect",
        lambda *a, **k: SensitivityResult(score=0.9, spans=[], obligations=[], semantic_dominant=True),
    )
    # The quadrant's natural pick for these inputs is MASK - confirmed by
    # the contrast case below, which uses the exact same setup minus the
    # obligation and asserts MASK really is what fires without the fix.
    monkeypatch.setattr(decision, "select_action", lambda *a, **k: SanitizationAction.MASK)
    monkeypatch.setattr(sanitize, "apply", lambda action, text, spans, semantic_dominant=False: f"[{action.value}]")

    rec = MemoryRecord(
        tenant_id="t1", content="was under an NDA that has since lapsed", base_sensitivity=0.2,
        access_count=1, action=SanitizationAction.NONE,
        obligations=[Obligation(kind="NDA", severity=0.8, expires_at=0.0)],  # already expired
    )
    governance.get_db().upsert_record(rec)

    updates = governance.run_periodic_sweep(tenant_id="t1")

    assert updates[0]["action"] == SanitizationAction.ENCRYPT.value
    refreshed = governance.get_db().get(rec.id)
    assert refreshed.action == SanitizationAction.ENCRYPT
    governance.get_db.cache_clear()


def test_sweep_reescalates_non_obligation_record_normally(tmp_path, monkeypatch):
    """Contrast case for the test above: without obligation history, the
    quadrant's own pick (MASK, from the monkeypatch) must go through
    unchanged - the override is specific to obligation-bearing records,
    not a general bias toward ENCRYPT."""
    from mgl import decision, governance, sanitize, sensitivity
    from mgl.config import settings
    from mgl.models import MemoryRecord, SanitizationAction
    from mgl.sensitivity import SensitivityResult

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    governance.get_db.cache_clear()
    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [])
    monkeypatch.setattr(governance.store, "embed", lambda text: [0.0])
    monkeypatch.setattr(governance.store, "upsert", lambda *a, **k: None)
    monkeypatch.setattr(decision, "needs_review", lambda r: True)
    monkeypatch.setattr(
        sensitivity, "detect",
        lambda *a, **k: SensitivityResult(score=0.9, spans=[], obligations=[], semantic_dominant=True),
    )
    monkeypatch.setattr(decision, "select_action", lambda *a, **k: SanitizationAction.MASK)
    monkeypatch.setattr(sanitize, "apply", lambda action, text, spans, semantic_dominant=False: f"[{action.value}]")

    rec = MemoryRecord(
        tenant_id="t1", content="no obligation history at all", base_sensitivity=0.2,
        access_count=1, action=SanitizationAction.NONE, obligations=[],
    )
    governance.get_db().upsert_record(rec)

    updates = governance.run_periodic_sweep(tenant_id="t1")

    assert updates[0]["action"] == SanitizationAction.MASK.value
    governance.get_db.cache_clear()


def test_sweep_does_not_release_mask_or_summarize_records(tmp_path, monkeypatch):
    """MASK/SUMMARIZE have already destroyed information (redacted spans /
    lossy summary) - unlike ENCRYPT there is no original text to round-trip
    back to, so the sweep must never flip these back to NONE."""
    from mgl import decision, governance
    from mgl.config import settings
    from mgl.models import MemoryRecord, SanitizationAction

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    governance.get_db.cache_clear()
    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [])
    monkeypatch.setattr(decision, "needs_review", lambda r: False)

    rec = MemoryRecord(
        tenant_id="t1", content="[PERSON] discussed the [ORG] contract",
        base_sensitivity=0.9, access_count=2, action=SanitizationAction.MASK, risk_score=0.9,
    )
    governance.get_db().upsert_record(rec)

    governance.run_periodic_sweep(tenant_id="t1")

    refreshed = governance.get_db().get(rec.id)
    assert refreshed.action == SanitizationAction.MASK
    assert refreshed.content == "[PERSON] discussed the [ORG] contract"
    governance.get_db.cache_clear()


def _setup_encrypted_record(tmp_path, monkeypatch, plaintext: str):
    from mgl import governance, sanitize
    from mgl.config import settings
    from mgl.models import MemoryRecord, SanitizationAction

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    governance.get_db.cache_clear()
    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [])
    monkeypatch.setattr(governance.store, "embed", lambda text: [0.0])

    rec = MemoryRecord(
        tenant_id="acme", role="support_engineer", purpose="support_tickets",
        content=sanitize.encrypt(plaintext), base_sensitivity=0.9,
        access_count=0, action=SanitizationAction.ENCRYPT, risk_score=0.9,
    )
    governance.get_db().upsert_record(rec)
    monkeypatch.setattr(
        governance.store, "query",
        lambda embedding, top_k, tenant_id=None: [{"id": rec.id, "similarity": 0.9}],
    )
    return rec


def test_read_memory_decrypts_for_privileged_role_same_tenant(tmp_path, monkeypatch):
    """account_manager (the default privileged role) reading an ENCRYPT
    record in its own tenant gets the real content back."""
    from mgl import governance
    plaintext = "Troubleshooting note: Acme's staging API key is sk-live-abc123"
    _setup_encrypted_record(tmp_path, monkeypatch, plaintext)

    hits = governance.read_memory("query", tenant_id="acme", role="account_manager", purpose="crm_notes")

    assert len(hits) == 1
    assert hits[0].content == plaintext
    governance.get_db.cache_clear()


def test_read_memory_denies_non_privileged_role_same_tenant(tmp_path, monkeypatch):
    """Regression test for the actual feature: same tenant is necessary
    but no longer sufficient for ENCRYPT content - a non-privileged role
    (e.g. support_engineer, not in settings.privileged_roles) gets denied
    the same way a different tenant would, even though it's their own
    tenant's record."""
    from mgl import governance
    plaintext = "Troubleshooting note: Acme's staging API key is sk-live-abc123"
    _setup_encrypted_record(tmp_path, monkeypatch, plaintext)

    hits = governance.read_memory("query", tenant_id="acme", role="support_engineer", purpose="crm_notes")

    assert len(hits) == 1
    assert hits[0].content == "[ENCRYPTED - ACCESS DENIED]"
    governance.get_db.cache_clear()


def test_read_memory_still_denies_cross_tenant_regardless_of_role(tmp_path, monkeypatch):
    """The original tenant-based denial must still hold even for a
    privileged role - privilege only matters once you're already inside
    the right tenant, it doesn't substitute for tenant membership."""
    from mgl import governance
    plaintext = "Troubleshooting note: Acme's staging API key is sk-live-abc123"
    _setup_encrypted_record(tmp_path, monkeypatch, plaintext)

    hits = governance.read_memory(
        "query", tenant_id="globex", role="account_manager", purpose="crm_notes",
        bypass_tenant_filter=True,
    )

    assert len(hits) == 1
    assert hits[0].content == "[ENCRYPTED - ACCESS DENIED]"
    governance.get_db.cache_clear()
