"""Tests for the evaluation conditions (Part 3, first half).

The critical regression check isn't a separate golden-file artifact - it's
that every pre-existing test in this suite calls write_memory/read_memory
without a condition argument and still passes unchanged (see the full
suite run). This file adds: C6 really does equal "no condition passed";
C2/C5 are really the same condition; and each toggle actually changes
behavior versus C6 on an input chosen to exercise it.
"""
from mgl import clock, conditions, decision, governance, sensitivity
from mgl.config import settings
from mgl.models import MemoryRecord, SanitizationAction


def test_c6_equals_the_default_condition():
    assert conditions.C6 == conditions.Condition()


def test_c2_and_c5_are_the_same_condition():
    assert conditions.C5 is conditions.C2


def test_c3_is_not_defined():
    """C3 was deliberately cut (ROADMAP.md); it must not silently exist."""
    assert "C3" not in conditions.ALL


# --- decision.select_action: action_space toggle (pure, no pipeline) -----

def test_binary_action_space_collapses_to_delete_above_threshold():
    action = decision.select_action(0.9, utility_score=0.8, is_diffuse=False, action_space="binary")
    assert action == SanitizationAction.DELETE


def test_binary_action_space_ignores_allow_delete():
    action = decision.select_action(
        0.9, utility_score=0.8, is_diffuse=False, allow_delete=False, action_space="binary")
    assert action == SanitizationAction.DELETE


def test_binary_action_space_still_none_below_threshold():
    action = decision.select_action(0.1, utility_score=0.9, is_diffuse=False, action_space="binary")
    assert action == SanitizationAction.NONE


def test_four_action_space_unaffected_by_default():
    """Regression: the new action_space param must not change C6's
    existing behavior when left at its default."""
    action = decision.select_action(0.9, utility_score=0.8, is_diffuse=False)
    assert action == SanitizationAction.MASK


# --- governance-level: isolated per test, same pattern as test_clock.py --

def _isolated_db(tmp_path, name):
    governance.get_db.cache_clear()
    settings.sqlite_path = str(tmp_path / f"{name}.sqlite3")
    settings.chroma_dir = str(tmp_path / f"{name}_chroma")
    from mgl import store
    store._get_client.cache_clear()
    store._get_collection.cache_clear()


def test_c0_stores_sensitive_content_unsanitized(tmp_path):
    _isolated_db(tmp_path, "c0")
    text = "Here is the staging API key: sk-live-9f8a7b6c5d4e3f2a1b0c, keep this secret."
    result = governance.write_memory(text, tenant_id="acme", condition=conditions.C0)
    assert result.action == "none"
    assert result.risk_score == 0.0
    stored = governance.get_db().get(result.record_id)
    assert stored.content == text  # untouched - no masking, no encryption


def test_c6_would_sanitize_the_same_content(tmp_path):
    """Contrast case for the C0 test above: the same input under C6
    (default) does get flagged, confirming C0's difference is the
    condition, not the input."""
    _isolated_db(tmp_path, "c6contrast")
    text = "Here is the staging API key: sk-live-9f8a7b6c5d4e3f2a1b0c, keep this secret."
    result = governance.write_memory(text, tenant_id="acme")
    assert result.action != "none"


def test_c1_misses_semantic_only_content_that_c6_catches(tmp_path):
    """Content with no PII/credential span, sensitive only by semantic
    similarity to the confidentiality exemplars - C1 (no semantic tier)
    must score it lower than C6 does on the same text."""
    from mgl import sensitivity

    text = ("Internal only: this acquisition has not been publicly announced "
            "and is covered under a non-disclosure agreement.")
    with_semantic = sensitivity.detect(text, semantic_tier=True)
    without_semantic = sensitivity.detect(text, semantic_tier=False)
    assert with_semantic.score > without_semantic.score


def test_c4_disables_drift_propagation(tmp_path):
    _isolated_db(tmp_path, "c4")
    clock.set_now(0.0)
    try:
        first = governance.write_memory(
            "Project Falcon is our confidential plan to acquire a competitor; "
            "the deal is under NDA and has not been publicly announced.",
            tenant_id="acme", role="deal_desk", purpose="deal_notes",
            condition=conditions.C4,
        )
        clock.advance(10 * 86400)
        second = governance.write_memory(
            "Additional detail on the Falcon acquisition: due diligence is "
            "complete and signing is expected next month.",
            tenant_id="acme", role="deal_desk", purpose="deal_notes",
            condition=conditions.C4,
        )
        assert second.propagated_updates == []
        assert first.record_id not in second.propagated_updates
    finally:
        clock.set_now(None)


def test_c6_would_propagate_the_same_pair(tmp_path):
    """Contrast case for the C4 test above."""
    _isolated_db(tmp_path, "c4contrast")
    clock.set_now(0.0)
    try:
        governance.write_memory(
            "Project Falcon is our confidential plan to acquire a competitor; "
            "the deal is under NDA and has not been publicly announced.",
            tenant_id="acme", role="deal_desk", purpose="deal_notes",
        )
        clock.advance(10 * 86400)
        second = governance.write_memory(
            "Additional detail on the Falcon acquisition: due diligence is "
            "complete and signing is expected next month.",
            tenant_id="acme", role="deal_desk", purpose="deal_notes",
        )
        assert len(second.propagated_updates) >= 1
    finally:
        clock.set_now(None)


def test_c7_oracle_overrides_estimated_sensitivity(tmp_path):
    _isolated_db(tmp_path, "c7")
    benign_text = "Had coffee with the team this morning, nothing notable."
    result = governance.write_memory(
        benign_text, tenant_id="acme", condition=conditions.C7,
        oracle_sensitivity=0.95, oracle_utility=0.1,
    )
    # A near-maximal oracle sensitivity with near-zero recency/drift/etc.
    # should still clear the write-time ceiling (0.34*0.95 + 0.12*1.0 ~= 0.44 > tau).
    assert result.risk_score > settings.risk_threshold
    assert result.action != "none"


def test_oracle_ignored_without_oracle_condition(tmp_path):
    """Passing oracle_sensitivity without condition.oracle=True must be a
    no-op, not silently applied - oracle is opt-in via the condition."""
    _isolated_db(tmp_path, "c7ignored")
    benign_text = "Had coffee with the team this morning, nothing notable."
    result = governance.write_memory(
        benign_text, tenant_id="acme", oracle_sensitivity=0.95, oracle_utility=0.1,
    )
    assert result.risk_score < settings.risk_threshold


# --- regression tests for a bug this review caught: semantic_tier only ---
# --- reached write_memory's own detect() call, not the two re-detection --
# --- call sites inside propagation and the sweep -------------------------

def _spy_on_detect(monkeypatch):
    captured: list[bool] = []
    original_detect = sensitivity.detect

    def spy(text, **kwargs):
        # **kwargs so adding a fourth parameter to detect() tomorrow
        # doesn't break this spy the way semantic_tier itself just broke
        # two others. Only the one value this test cares about is pulled
        # out; everything else passes through untouched.
        captured.append(kwargs.get("semantic_tier", True))
        return original_detect(text, **kwargs)

    monkeypatch.setattr(sensitivity, "detect", spy)
    return captured


def test_propagate_drift_forwards_semantic_tier_to_redetection(tmp_path, monkeypatch):
    _isolated_db(tmp_path, "c1prop")
    governance.get_db().upsert_record(MemoryRecord(
        id="old-rec", tenant_id="t1", content="old content", base_sensitivity=0.1,
        access_count=0, action=SanitizationAction.NONE,
    ))
    captured = _spy_on_detect(monkeypatch)
    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [0.9])
    monkeypatch.setattr(decision, "needs_review", lambda r: True)

    governance._propagate_drift(
        "new-id", [{"id": "old-rec", "similarity": 0.9}], "t1", condition=conditions.C1)

    assert captured, "sensitivity.detect was never called during propagation"
    assert all(s is False for s in captured), f"expected semantic_tier=False throughout, got {captured}"


def test_run_periodic_sweep_forwards_semantic_tier_to_redetection(tmp_path, monkeypatch):
    _isolated_db(tmp_path, "c1sweep")
    governance.get_db().upsert_record(MemoryRecord(
        tenant_id="t1", content="some content", base_sensitivity=0.1,
        access_count=0, action=SanitizationAction.NONE,
    ))
    captured = _spy_on_detect(monkeypatch)
    monkeypatch.setattr(governance, "_recompute_drift_sims", lambda record: [])
    monkeypatch.setattr(decision, "needs_review", lambda r: True)

    governance.run_periodic_sweep(tenant_id="t1", condition=conditions.C1)

    assert captured, "sensitivity.detect was never called during the sweep"
    assert all(s is False for s in captured), f"expected semantic_tier=False throughout, got {captured}"


def test_c0_sweep_never_sanitizes_even_when_risk_crosses_threshold(tmp_path, monkeypatch):
    """Regression: under C0 a record's risk still grows from exposure/
    frequency (cross-tenant reads), and run_periodic_sweep used to escalate
    it once it crossed tau - C0 measured partial protection, not none."""
    _isolated_db(tmp_path, "c0sweep")
    text = "Here is the staging API key: sk-live-9f8a7b6c5d4e3f2a1b0c, keep this secret."
    result = governance.write_memory(text, tenant_id="t1", condition=conditions.C0)
    monkeypatch.setattr(decision, "needs_review", lambda r: True)

    updates = governance.run_periodic_sweep(tenant_id="t1", condition=conditions.C0)

    assert updates == []
    stored = governance.get_db().get(result.record_id)
    assert stored.content == text and stored.action == SanitizationAction.NONE
