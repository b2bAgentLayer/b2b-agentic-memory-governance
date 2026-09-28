"""M5 - Risk Decision (threshold gate) and M7 - Sanitization Action
Selection (risk/utility quadrant policy), per report Section 3.4.4.
"""
from __future__ import annotations

from .config import settings
from .models import SanitizationAction

# Quadrant thresholds (utility axis)
_HIGH_UTILITY = 0.6
_LOW_UTILITY = 0.3


def needs_review(risk_score: float) -> bool:
    """M5: is this above the risk threshold and therefore routed to
    utility estimation + action selection, instead of stored as-is?"""
    return risk_score >= settings.risk_threshold


def select_action(
    risk_score: float, utility_score: float, is_diffuse: bool, allow_delete: bool = True
) -> SanitizationAction:
    """M7: least-destructive action consistent with risk/utility.

    is_diffuse: True when the sensitive content is spread through the
    whole memory rather than isolated in identifiable spans (drives the
    mask-vs-encrypt choice in the high/high quadrant).

    allow_delete: utility's retrieval-frequency term is necessarily 0 for
    a record that has never been accessed, which would otherwise bias a
    brand-new record's *first* utility estimate low regardless of how
    useful it turns out to be. Per the report's own confidence-bound
    principle (low-confidence utility -> reversible action), write-time
    calls should pass False; DELETE is only reachable once a record has
    had a chance to accumulate real usage signal (drift propagation /
    periodic sweep).
    """
    if not needs_review(risk_score):
        return SanitizationAction.NONE

    if utility_score <= _LOW_UTILITY:
        return SanitizationAction.DELETE if allow_delete else SanitizationAction.SUMMARIZE

    if utility_score >= _HIGH_UTILITY:
        return SanitizationAction.ENCRYPT if is_diffuse else SanitizationAction.MASK

    return SanitizationAction.SUMMARIZE
