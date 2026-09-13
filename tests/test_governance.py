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

    def spy(risk_score, utility_score, is_diffuse, allow_delete=True):
        captured.append(allow_delete)
        return original_select_action(risk_score, utility_score, is_diffuse, allow_delete=allow_delete)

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
