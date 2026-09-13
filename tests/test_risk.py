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


def test_lower_severity_active_obligation_scales_below_full_severity():
    """Regression test: an active obligation used to force mu=1.0
    regardless of its severity, so a business-confidential obligation
    (0.8) got treated identically to a live credential leak (1.0). Now
    severity must actually differentiate them."""
    now = time.time()
    low = Obligation(kind="business_confidential", severity=0.8, expires_at=now + 999_999)
    high = Obligation(kind="credential_or_pii", severity=1.0, expires_at=None)
    low_result = risk.obligation_modulated_sensitivity(0.9, [low], at=now)
    high_result = risk.obligation_modulated_sensitivity(0.9, [high], at=now)
    assert low_result < high_result == 0.9


def test_max_over_active_obligations_ignores_expired_higher_severity():
    """An expired severity-1.0 obligation must not out-rank a currently
    active severity-0.8 one - only active obligations should count."""
    now = time.time()
    obligations = [
        Obligation(kind="credential_or_pii", severity=1.0, expires_at=now - 1),  # expired
        Obligation(kind="business_confidential", severity=0.8, expires_at=now + 999_999),  # active
    ]
    result = risk.obligation_modulated_sensitivity(0.9, obligations, at=now)
    only_low_active = risk.obligation_modulated_sensitivity(
        0.9, [Obligation(kind="business_confidential", severity=0.8, expires_at=now + 999_999)], at=now
    )
    assert result == only_low_active


def test_temporal_risk_score_in_bounds():
    now = time.time()
    record = MemoryRecord(
        base_sensitivity=0.9, last_accessed_at=now, access_count=5,
        obligations=[Obligation(kind="credential_or_pii", severity=1.0)],
    )
    r = risk.temporal_risk_score(record, n_max=10, similarities_above_threshold=[0.8], at=now)
    assert 0.0 <= r <= 1.0
