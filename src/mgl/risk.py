"""M2/M3/M4 - Temporal Risk Score computation.

Implements, verbatim, the formula from the project report (Section 3.4.1):

    R(m,t) = w1*S(m,t) + w2*A(m,t) + w3*F(m,t) + w4*D(m,t) + w5*X(m,t)

    S(m,t) = S0(m) * mu(t), mu(t) = 1 if any obligation is active at t,
             else floor + (1-floor) * max(severity of every obligation)
    A(m,t) = exp(-lambda_r * (t - t_last_access))          lambda_r = ln2/half_life
    F(m,t) = log(1 + n) / log(1 + n_max)
    D(m,t) = min(1, (1-delta)*mean(sims_above_theta) + delta*max(sims_above_theta))
    X(m,t) = min(1, sum(beta(boundary) * exp(-lambda_x * (t - t_event))))

A floor (`_SENSITIVITY_FLOOR`) is applied so an expired obligation reduces
but never fully eliminates sensitivity - "personal data stays personal
data after an NDA lapses" (report, Section 3.4.1).
"""
from __future__ import annotations

import math

from . import clock
from .config import settings
from .models import MemoryRecord, Obligation

_SENSITIVITY_FLOOR = 0.15


def obligation_modulated_sensitivity(base_sensitivity: float, obligations: list[Obligation], at: float | None = None) -> float:
    """While any obligation is currently active, mu=1.0 - a live
    confidentiality instrument keeps content at full sensitivity regardless
    of its type's severity, whether that's a credential/PII leak or a
    lower-severity business-confidential clause. Severity only governs the
    *post-expiry* floor: once every obligation has actually lapsed, mu
    decays to floor + (1-floor)*max(severity across all of them, expired
    included) - never zero ("personal data stays personal data after an NDA
    lapses"), and higher-severity obligation types leave a higher residual
    floor than lower-severity ones.

    Previously, severity discounted sensitivity even while an obligation was
    still actively in force (a business-confidential obligation, severity
    0.8, got mu=0.83 while active) - meaning a record with a known, live
    confidentiality obligation could score *lower* than an otherwise
    identical record with no obligation at all (mu=1.0 via the no-obligation
    branch below). That inverted the intent: an active obligation is
    evidence sensitivity should be reinforced, not discounted."""
    at = at if at is not None else clock.now()
    if not obligations:
        return base_sensitivity
    if any(o.active(at) for o in obligations):
        return base_sensitivity
    max_severity = max(o.severity for o in obligations)
    mu = _SENSITIVITY_FLOOR + (1 - _SENSITIVITY_FLOOR) * max_severity
    return base_sensitivity * mu


def _lambda_from_half_life(half_life_days: float) -> float:
    return math.log(2) / max(half_life_days, 1e-6)


def recency_score(last_accessed_at: float, at: float | None = None) -> float:
    at = at if at is not None else clock.now()
    days_elapsed = max(0.0, (at - last_accessed_at) / 86400)
    lam = _lambda_from_half_life(settings.recency_half_life_days)
    return math.exp(-lam * days_elapsed)


def frequency_score(access_count: int, n_max: int) -> float:
    n_max = max(n_max, 1)
    return math.log(1 + access_count) / math.log(1 + n_max)


def drift_score(similarities_above_threshold: list[float]) -> float:
    if not similarities_above_threshold:
        return 0.0
    mean_sim = sum(similarities_above_threshold) / len(similarities_above_threshold)
    max_sim = max(similarities_above_threshold)
    delta = settings.drift_blend_delta
    return min(1.0, (1 - delta) * mean_sim + delta * max_sim)


def exposure_score(exposure_events: list[tuple[float, float]], at: float | None = None) -> float:
    """exposure_events: list of (beta_weight, event_timestamp)."""
    at = at if at is not None else clock.now()
    lam = _lambda_from_half_life(settings.exposure_half_life_days)
    total = sum(beta * math.exp(-lam * max(0.0, (at - ts) / 86400)) for beta, ts in exposure_events)
    return min(1.0, total)


def temporal_risk_score(
    record: MemoryRecord,
    n_max: int,
    similarities_above_threshold: list[float],
    at: float | None = None,
) -> float:
    at = at if at is not None else clock.now()
    s = obligation_modulated_sensitivity(record.base_sensitivity, record.obligations, at)
    a = recency_score(record.last_accessed_at, at)
    f = frequency_score(record.access_count, n_max)
    d = drift_score(similarities_above_threshold)
    x = exposure_score(record.exposure_events, at)

    r = (
        settings.w_sensitivity * s
        + settings.w_recency * a
        + settings.w_frequency * f
        + settings.w_drift * d
        + settings.w_exposure * x
    )
    return max(0.0, min(1.0, r))
