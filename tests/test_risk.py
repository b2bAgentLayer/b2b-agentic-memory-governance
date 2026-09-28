import time

from mgl import risk
from mgl.models import MemoryRecord, Obligation


def test_recency_decays_with_half_life():
    now = time.time()
    fresh = risk.recency_score(now, at=now)
    half_life_ago = risk.recency_score(now - 30 * 86400, at=now)
    assert fresh == 1.0
    assert 0.45 < half_life_ago < 0.55  # ~0.5 at the configured 30-day half-life


def test_frequency_score_monotonic():
    assert risk.frequency_score(0, 100) == 0.0
    assert risk.frequency_score(50, 100) < risk.frequency_score(100, 100)
    assert risk.frequency_score(100, 100) == 1.0


def test_drift_score_empty_is_zero():
    assert risk.drift_score([]) == 0.0


def test_drift_score_blends_mean_and_max():
    score = risk.drift_score([0.8, 0.9])
    assert 0.8 <= score <= 0.9


def test_obligation_expiry_reduces_but_does_not_zero_sensitivity():
    now = time.time()
    expired = Obligation(kind="business_confidential", severity=0.8, expires_at=now - 1)
    reduced = risk.obligation_modulated_sensitivity(0.9, [expired], at=now)
    assert 0 < reduced < 0.9


def test_active_obligation_keeps_full_sensitivity():
    now = time.time()
    active = Obligation(kind="credential_or_pii", severity=1.0, expires_at=None)
    full = risk.obligation_modulated_sensitivity(0.9, [active], at=now)
    assert full == 0.9


def test_any_active_obligation_keeps_full_sensitivity_regardless_of_severity():
    """Regression test: severity used to discount sensitivity even while an
    obligation was still actively in force (a business-confidential
    obligation, severity 0.8, got mu=0.83 while active) - meaning a record
    under a known, live confidentiality obligation could score *lower* than
    an otherwise identical record with no obligation at all. A live
    instrument should keep content at full sensitivity regardless of its
    type's severity; severity only governs the floor once every obligation
    has actually expired."""
    now = time.time()
    low = Obligation(kind="business_confidential", severity=0.8, expires_at=now + 999_999)
    high = Obligation(kind="credential_or_pii", severity=1.0, expires_at=None)
    low_result = risk.obligation_modulated_sensitivity(0.9, [low], at=now)
    high_result = risk.obligation_modulated_sensitivity(0.9, [high], at=now)
    assert low_result == high_result == 0.9


def test_one_active_obligation_gives_full_weight_even_if_another_is_expired():
    """A currently-active obligation must win outright over an expired one,
    regardless of which has higher severity - any live instrument is
    sufficient grounds for full sensitivity."""
    now = time.time()
    obligations = [
        Obligation(kind="credential_or_pii", severity=1.0, expires_at=now - 1),  # expired
        Obligation(kind="business_confidential", severity=0.8, expires_at=now + 999_999),  # active
    ]
    result = risk.obligation_modulated_sensitivity(0.9, obligations, at=now)
    assert result == 0.9


def test_post_expiry_floor_uses_max_severity_across_all_expired_obligations():
    """Once every obligation has lapsed, the residual floor should reflect
    the most severe obligation type that ever applied - a record that was
    once under both a credential-level and a business-confidential
    obligation shouldn't decay all the way down as if only the lower
    severity one had ever existed."""
    now = time.time()
    obligations = [
        Obligation(kind="credential_or_pii", severity=1.0, expires_at=now - 1),
        Obligation(kind="business_confidential", severity=0.8, expires_at=now - 1),
    ]
    result = risk.obligation_modulated_sensitivity(0.9, obligations, at=now)
    only_low = risk.obligation_modulated_sensitivity(
        0.9, [Obligation(kind="business_confidential", severity=0.8, expires_at=now - 1)], at=now
    )
    assert result > only_low


def test_temporal_risk_score_in_bounds():
    now = time.time()
    record = MemoryRecord(
        base_sensitivity=0.9, last_accessed_at=now, access_count=5,
        obligations=[Obligation(kind="credential_or_pii", severity=1.0)],
    )
    r = risk.temporal_risk_score(record, n_max=10, similarities_above_threshold=[0.8], at=now)
    assert 0.0 <= r <= 1.0
