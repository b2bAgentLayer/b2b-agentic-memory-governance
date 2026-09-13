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
