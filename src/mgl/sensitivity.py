"""M1 - Sensitivity Detection Module.

Combines Microsoft Presidio (PII recognizers), spaCy NER, custom regex
(API keys / credentials), and a semantic-similarity check against a small
bank of confidential-content exemplars, per the report's Section 3.4 (M1).

Produces:
  - base_sensitivity S0(m) in [0, 1]
  - list of (span_text, entity_type, confidence) for the Mask action
  - inferred Obligations (e.g. NDA-style clauses) with a default expiry
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache

from . import clock
from .models import Obligation

# --- Regex recognizers for credential-like content (Presidio's built-ins
#     don't reliably catch these) --------------------------------------
_REGEX_PATTERNS = {
    # Matches multi-segment key formats too, e.g. "sk-live-abcdef123..."
    "API_KEY": re.compile(r"\b(sk|pk|api|key)[-_][A-Za-z0-9][A-Za-z0-9_-]{14,}\b", re.IGNORECASE),
    "GENERIC_SECRET": re.compile(r"\b[A-Za-z0-9_\-]{20,}\b"),
    "PASSWORD_HINT": re.compile(r"\bpassword\s*[:=]\s*\S+", re.IGNORECASE),
}

# Entity severity multipliers (how sensitive a given PII/entity type is)
_ENTITY_SEVERITY = {
    "CREDIT_CARD": 1.0,
    "US_SSN": 1.0,
    "API_KEY": 1.0,
    "PASSWORD_HINT": 1.0,
    "GENERIC_SECRET": 0.7,
    "PERSON": 0.4,
    "EMAIL_ADDRESS": 0.5,
    "PHONE_NUMBER": 0.5,
    "LOCATION": 0.2,
    "ORG": 0.2,
    # Added this session: switching to en_core_web_lg surfaced PRODUCT as
    # a real, previously-dropped entity type - _spacy_spans()'s allowlist
    # didn't include it at all, so a named vendor/product (e.g. "Stratus
    # Cloud") contributed nothing. Matched to ORG's severity - same
    # moderate-specificity, named-entity profile in a B2B context.
    "PRODUCT": 0.2,
    # 0.2, not 0.5 - Presidio's NRP (nationality/religious/political group)
    # recognizer has a real precision problem: it fires on ordinary
    # capitalized words that happen to resemble a demonym (e.g. "Meridian",
    # an account name, matched at confidence 0.85 in corpus/drift_pairs.json
    # testing). At 0.5 that single false span put an otherwise-benign CRM
    # note within 0.03 of the write-time risk threshold on its own. Matched
    # to ORG/LOCATION's severity since it shares the same low-precision,
    # single-span profile - a genuine NRP mention still contributes, just
    # not enough on its own to approach threshold from one noisy span.
    "NRP": 0.2,
    "IBAN_CODE": 0.9,
    "CRYPTO": 0.8,
    "DATE_TIME": 0.05,
}

# Exemplars used for the semantic-similarity fallback: content with no
# named entity at all can still be commercially confidential.
_CONFIDENTIAL_EXEMPLARS = [
    "This deal is confidential and has not been publicly announced yet.",
    "We are planning an unannounced acquisition of a competitor.",
    "Do not share these negotiated discount terms outside the account team.",
    "This information is covered under a non-disclosure agreement.",
    "Internal only: this pricing has not been approved for external release.",
    "This contains material non-public information about the merger.",
]


@dataclass
class SensitivitySpan:
    text: str
    label: str
    start: int
    end: int
    confidence: float


@dataclass
class SensitivityResult:
    score: float
    spans: list[SensitivitySpan]
    obligations: list[Obligation]
    # True when the semantic/contextual signal (resemblance to the
    # confidentiality exemplars) drove the score at least as much as any
    # detected entity span did - meaning masking the spans alone does not
    # address why this content was flagged sensitive (e.g. a note that's
    # sensitive by overall meaning but only contains an incidental,
    # low-severity span like a DATE_TIME).
    semantic_dominant: bool = False


@lru_cache(maxsize=1)
def _get_presidio_analyzer():
    try:
        from presidio_analyzer import AnalyzerEngine

        return AnalyzerEngine()
    except Exception:
        return None


@lru_cache(maxsize=1)
def _get_spacy_nlp():
    try:
        import spacy

        from .config import settings

        try:
            return spacy.load(settings.spacy_model)
        except OSError:
            # Model not downloaded; degrade gracefully.
            return None
    except Exception:
        return None


@lru_cache(maxsize=1)
def _get_embedder():
    try:
        from sentence_transformers import SentenceTransformer

        from .config import settings

        return SentenceTransformer(settings.embedding_model)
    except Exception:
        return None


def _regex_spans(text: str) -> list[SensitivitySpan]:
    spans = []
    for label, pattern in _REGEX_PATTERNS.items():
        for m in pattern.finditer(text):
            spans.append(
                SensitivitySpan(
                    text=m.group(0), label=label, start=m.start(), end=m.end(), confidence=0.9
                )
            )
    return spans


# Presidio's default AnalyzerEngine loads recognizers for every region it
# ships, not just ones relevant to this system's B2B/English scope. Left
# unrestricted, they fire as false positives on ordinary English words (e.g.
# "onboarding" matched as IN_PAN, an Indian PAN card number) - and because
# sanitize.mask() redacts every detected span, not just the highest-severity
# one, that noise doesn't just skew scoring, it visibly corrupts MASK output
# on text that was never actually sensitive. Caught while building
# corpus/*.json (Class A) - see corpus/README.md.
_PRESIDIO_ENTITIES = [
    "CREDIT_CARD", "CRYPTO", "DATE_TIME", "EMAIL_ADDRESS", "IBAN_CODE",
    "IP_ADDRESS", "LOCATION", "MEDICAL_LICENSE", "NRP", "ORGANIZATION",
    "PERSON", "PHONE_NUMBER", "URL", "US_BANK_NUMBER", "US_DRIVER_LICENSE",
    "US_ITIN", "US_PASSPORT", "US_SSN",
]


def _presidio_spans(text: str) -> list[SensitivitySpan]:
    analyzer = _get_presidio_analyzer()
    if analyzer is None:
        return []
    try:
        results = analyzer.analyze(text=text, language="en", entities=_PRESIDIO_ENTITIES)
    except Exception:
        return []
    return [
        SensitivitySpan(
            text=text[r.start : r.end],
            label=r.entity_type,
            start=r.start,
            end=r.end,
            confidence=r.score,
        )
        for r in results
    ]


def _spacy_spans(text: str) -> list[SensitivitySpan]:
    nlp = _get_spacy_nlp()
    if nlp is None:
        return []
    doc = nlp(text)
    spans = []
    for ent in doc.ents:
        if ent.label_ in ("PERSON", "ORG", "GPE", "LOC", "NORP", "MONEY", "PRODUCT"):
            label = {"GPE": "LOCATION", "LOC": "LOCATION", "NORP": "NRP"}.get(
                ent.label_, ent.label_
            )
            spans.append(
                SensitivitySpan(
                    text=ent.text, label=label, start=ent.start_char, end=ent.end_char,
                    confidence=0.6,
                )
            )
    return spans


def _semantic_score(text: str) -> float:
    """Cosine similarity vs confidential exemplars, catches content with
    no identifiable entity at all (e.g. "unannounced acquisition")."""
    embedder = _get_embedder()
    if embedder is None:
        return 0.0
    import numpy as np

    vecs = embedder.encode([text] + _CONFIDENTIAL_EXEMPLARS, normalize_embeddings=True)
    target, exemplars = vecs[0], vecs[1:]
    sims = exemplars @ target
    return float(max(0.0, sims.max()))


def _dedupe(spans: list[SensitivitySpan]) -> list[SensitivitySpan]:
    seen = set()
    out = []
    for s in spans:
        key = (s.start, s.end, s.label)
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


# How much the semantic-exemplar signal contributes when combined with an
# entity span (see detect()). Full weight (1.0) for span-based entity_score
# - Presidio/regex/spaCy spans are localized and precise - but the diffuse
# semantic-similarity signal is discounted to 0.8x: empirically (see
# corpus/README.md), an unweighted sum leaves near-zero safety margin
# against benign fragments that happen to carry one moderate entity span
# (e.g. an account name) plus generic topical similarity, while 0.8 keeps
# every observed benign fragment comfortably under threshold with no
# measured loss in how many genuinely confidential fragments get caught.
_SEMANTIC_BLEND_ALPHA = 0.8


def detect(text: str, default_obligation_days: float = 365, semantic_tier: bool = True) -> SensitivityResult:
    """semantic_tier=False (evaluation condition C1): skip the semantic-
    exemplar scoring tier entirely, so detection is regex + Presidio +
    spaCy NER only - "a plain PII filter," isolating what the semantic
    tier contributes over that baseline."""
    spans = _dedupe(_presidio_spans(text) + _regex_spans(text) + _spacy_spans(text))

    # Noisy-OR across DISTINCT, NON-OVERLAPPING text regions, not max() over
    # spans: multiple co-occurring quasi-identifiers (e.g. PERSON +
    # LOCATION + DATE_TIME - a name, an address, a birth date, at three
    # different positions in the text) are more identifying together than
    # any single one alone, but max() gave a 3-identifier PII record the
    # exact same score as a 1-identifier record with the same top span,
    # discarding the compounding entirely. Found this session: two corpus
    # records with byte-identical text and spans (rec-A-tab-025/029, same
    # PERSON+LOCATION+DATE_TIME combination) scored only on entity_score
    # alone when evaluated with no existing drift neighbor - one depended
    # entirely on an incidental drift link to cross tau at all. Real PII
    # shouldn't need a lucky neighbor to be recognized as PII.
    #
    # Clustered by text OVERLAP first, not by label: two different
    # recognizers tagging the SAME token (e.g. "Meridian" matched as both
    # LOCATION and NRP - one false signal, not two independent ones) must
    # only contribute once, or noisy-OR compounds noise exactly as readily
    # as it compounds signal. Caught this session: naively combining by
    # label alone pushed a benign commercial-terms fragment (classA-005)
    # over tau purely from "Meridian" being double-tagged. Only spans at
    # genuinely different positions combine; overlapping spans take their
    # single best (highest severity*confidence) representative, same as
    # the old max() behavior did for a lone position.
    # (start, end, best_severity_at_this_cluster, best_contribution)
    clusters: list[tuple[int, int, float, float]] = []
    for s in sorted(spans, key=lambda s: s.start):
        severity = _ENTITY_SEVERITY.get(s.label, 0.3)
        contribution = s.confidence * severity
        merged = False
        for i, (c_start, c_end, c_sev, c_contrib) in enumerate(clusters):
            if s.start < c_end and s.end > c_start:  # overlaps this cluster
                clusters[i] = (
                    min(c_start, s.start), max(c_end, s.end),
                    max(c_sev, severity), max(c_contrib, contribution),
                )
                merged = True
                break
        if not merged:
            clusters.append((s.start, s.end, severity, contribution))

    # Compounding only fires with a genuinely strong identifier present
    # (raw severity >= 0.4: PERSON, EMAIL_ADDRESS, PHONE_NUMBER, or any
    # credential-tier label) to anchor it - checked on severity, not on
    # confidence*severity, since PERSON's contribution (0.4*0.85=0.34)
    # never reaches 0.4 at realistic confidence and would otherwise always
    # fail this gate. Without an anchor, falls back to plain max() -
    # unchanged from the original behavior. Found this session:
    # compounding ANY distinct non-overlapping spans, with no anchor
    # requirement, let several individually-weak, generic spans
    # (DATE_TIME "5 years" and DATE_TIME "annual", a MONEY figure, a
    # spuriously-tagged company name) stack into a false positive on an
    # ordinary commercial-terms sentence with no real identifier in it at
    # all - noisy-OR compounds noise exactly as readily as signal once
    # nothing gates which spans are allowed to combine.
    has_anchor = any(c_sev >= 0.4 for _, _, c_sev, _ in clusters)
    strongest_contribution = max((c for _, _, _, c in clusters), default=0.0)
    entity_score = (
        1.0 - math.prod(1.0 - c for _, _, _, c in clusters) if clusters and has_anchor
        else strongest_contribution
    )

    semantic = _semantic_score(text) if semantic_tier else 0.0
    # Additive, not max(): a record with *both* a moderate entity span and
    # moderate semantic similarity to confidential exemplars is more likely
    # sensitive than either signal alone suggests - max() was silently
    # discarding whichever signal was smaller instead of letting it
    # contribute. Measured on corpus/drift_pairs.json: max() caught 0/10
    # confidential-but-no-PII fragments at write time; this blend catches
    # 6/10, with zero false positives introduced on the 10 benign fragments
    # in that same corpus (see corpus/README.md for the full sweep this
    # constant was chosen from, and the NRP severity fix that was a
    # prerequisite for it - see _ENTITY_SEVERITY above).
    score = min(1.0, entity_score + _SEMANTIC_BLEND_ALPHA * semantic)
    semantic_dominant = semantic >= entity_score

    obligations: list[Obligation] = []
    if score > 0.0:
        high_severity_labels = {"CREDIT_CARD", "US_SSN", "API_KEY", "PASSWORD_HINT", "IBAN_CODE"}
        if any(s.label in high_severity_labels for s in spans):
            obligations.append(
                Obligation(
                    kind="credential_or_pii",
                    severity=1.0,
                    expires_at=None,  # credentials/PII don't "expire" in sensitivity
                )
            )
        elif semantic >= 0.55:
            obligations.append(
                Obligation(
                    kind="business_confidential",
                    severity=0.8,
                    expires_at=clock.now() + default_obligation_days * 86400,
                )
            )

    return SensitivityResult(
        score=score, spans=spans, obligations=obligations, semantic_dominant=semantic_dominant
    )
