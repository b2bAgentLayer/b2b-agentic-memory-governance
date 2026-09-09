from mgl import decision
from mgl.models import SanitizationAction


def test_below_threshold_is_none():
    assert decision.needs_review(0.1) is False
    assert decision.select_action(0.1, utility_score=0.9, is_diffuse=False) == SanitizationAction.NONE


def test_high_risk_low_utility_is_delete():
    action = decision.select_action(0.9, utility_score=0.1, is_diffuse=False)
    assert action == SanitizationAction.DELETE


def test_high_risk_high_utility_localized_is_mask():
    action = decision.select_action(0.9, utility_score=0.8, is_diffuse=False)
    assert action == SanitizationAction.MASK


def test_high_risk_high_utility_diffuse_is_encrypt():
    action = decision.select_action(0.9, utility_score=0.8, is_diffuse=True)
    assert action == SanitizationAction.ENCRYPT


def test_high_risk_moderate_utility_is_summarize():
    action = decision.select_action(0.9, utility_score=0.45, is_diffuse=False)
    assert action == SanitizationAction.SUMMARIZE
