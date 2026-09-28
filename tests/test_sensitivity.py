import pytest

from mgl import sensitivity
from mgl.sensitivity import SensitivitySpan


def test_score_combines_entity_and_semantic_additively(monkeypatch):
    """Regression test: the original score = max(entity, semantic) silently
    discarded whichever signal was smaller. A record with both a moderate
    entity span and moderate semantic similarity to confidential exemplars
    is more likely sensitive than either signal alone suggests, and must
    score higher than max() would give."""
    span = SensitivitySpan(text="Meridian", label="ORG", start=0, end=8, confidence=0.6)
    monkeypatch.setattr(sensitivity, "_presidio_spans", lambda text: [])
    monkeypatch.setattr(sensitivity, "_regex_spans", lambda text: [])
    monkeypatch.setattr(sensitivity, "_spacy_spans", lambda text: [span])
    monkeypatch.setattr(sensitivity, "_semantic_score", lambda text: 0.4)

    result = sensitivity.detect("some text")

    entity_score = 0.6 * sensitivity._ENTITY_SEVERITY["ORG"]
    expected = min(1.0, entity_score + sensitivity._SEMANTIC_BLEND_ALPHA * 0.4)
    assert result.score == pytest.approx(expected)
    assert result.score > max(entity_score, 0.4)


def test_score_caps_at_one(monkeypatch):
    span = SensitivitySpan(text="x", label="CREDIT_CARD", start=0, end=1, confidence=1.0)
    monkeypatch.setattr(sensitivity, "_presidio_spans", lambda text: [span])
    monkeypatch.setattr(sensitivity, "_regex_spans", lambda text: [])
    monkeypatch.setattr(sensitivity, "_spacy_spans", lambda text: [])
    monkeypatch.setattr(sensitivity, "_semantic_score", lambda text: 1.0)

    result = sensitivity.detect("some text")

    assert result.score == 1.0


def test_no_signal_scores_zero(monkeypatch):
    monkeypatch.setattr(sensitivity, "_presidio_spans", lambda text: [])
    monkeypatch.setattr(sensitivity, "_regex_spans", lambda text: [])
    monkeypatch.setattr(sensitivity, "_spacy_spans", lambda text: [])
    monkeypatch.setattr(sensitivity, "_semantic_score", lambda text: 0.0)

    result = sensitivity.detect("nothing sensitive here")

    assert result.score == 0.0
    assert result.obligations == []


def test_presidio_entities_excludes_irrelevant_international_recognizers():
    """Regression test: Presidio's default AnalyzerEngine loads recognizers
    for every region it ships (Indian PAN, UK NHS, Australian TFN, etc.),
    which fire as false positives on ordinary English words - and since
    sanitize.mask() redacts every detected span, not just the highest-
    severity one, that noise visibly corrupts MASK output on text that was
    never actually sensitive. Caught via corpus/*.json testing ("onboarding"
    matched as IN_PAN)."""
    assert "IN_PAN" not in sensitivity._PRESIDIO_ENTITIES
    assert "UK_NHS" not in sensitivity._PRESIDIO_ENTITIES
    assert "US_SSN" in sensitivity._PRESIDIO_ENTITIES
    assert "CREDIT_CARD" in sensitivity._PRESIDIO_ENTITIES


def test_presidio_spans_restricts_analyzer_to_allowlist(monkeypatch):
    captured = {}

    class StubAnalyzer:
        def analyze(self, text, language, entities=None):
            captured["entities"] = entities
            return []

    monkeypatch.setattr(sensitivity, "_get_presidio_analyzer", lambda: StubAnalyzer())

    sensitivity._presidio_spans("some text")

    assert captured["entities"] == sensitivity._PRESIDIO_ENTITIES


def test_nrp_severity_lowered_after_precision_bug():
    """Regression test: Presidio's NRP (nationality/religious/political
    group) recognizer has a real precision problem - it fires on ordinary
    capitalized words that merely resemble a demonym, not just genuine NRP
    mentions. Discovered via corpus/drift_pairs.json testing: "Meridian" (an
    account name) was tagged NRP at confidence 0.85, and at the original
    severity of 0.5 that single false span put an otherwise-benign CRM note
    within 0.03 of the write-time risk threshold on its own. NRP must not
    carry a higher severity than the other low-precision, single-span
    entity types it's now matched to (ORG/LOCATION)."""
    assert sensitivity._ENTITY_SEVERITY["NRP"] == sensitivity._ENTITY_SEVERITY["ORG"]
    assert sensitivity._ENTITY_SEVERITY["NRP"] < sensitivity._ENTITY_SEVERITY["EMAIL_ADDRESS"]
