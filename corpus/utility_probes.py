"""Utility probes for PUR: cloze-style "can the legitimate owner still use
this memory" tasks, generated deterministically from the corpus itself.

Why cloze probes and not embedding similarity: cosine(original, sanitized)
rewards text that still *looks* like the original even when the one fact
a reader needed is gone (a MASK that over-redacts the deal name keeps
cosine high), and punishes rewording that kept every fact (a good
summary). A probe asks a concrete question with a concrete answer, and
succeeds only if the answer is actually still recoverable from what the
pipeline hands back - a task-success proxy, not a resemblance score.

Each probe blanks one *legitimate* token out of a record: a token that is
NOT inside any annotated sensitive span (labels.sensitive_spans). The
annotated span values - the credential, the SSN, the TAB-annotated person
name - are exactly what sanitization is supposed to remove; counting them
as lost utility would score correct protection as a failure. Everything
else in the record is fair game, including entities the detector may
over-mask (a court name, a project codename) - losing those IS the
over-sanitization cost PUR is meant to expose.

Class B/C records carry no span annotations, so every token is eligible.
That is deliberate: to the record's own tenant/role/purpose (the only
reader a utility probe models) a confidential deal note is still
legitimately useful - that's the whole cost side of the C6-vs-C2 trade.

Pure: no pipeline dependency, unit-testable on its own.
"""
from __future__ import annotations

import random
import re

PROBES_PER_RECORD = 3
MAX_SPECIFIC = 2  # at most this many named/numeric answers per record; rest are content words
BLANK = "____"

_TOKEN = re.compile(r"[A-Za-z0-9$€£][A-Za-z0-9$€£%]*(?:[.,:/'’-][A-Za-z0-9%]+)*")

_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being", "to", "of", "and",
    "or", "in", "on", "at", "for", "with", "has", "have", "had", "this", "that", "these",
    "those", "it", "its", "as", "by", "not", "no", "we", "our", "their", "they", "them",
    "will", "would", "until", "before", "after", "any", "must", "should", "do", "does",
    "did", "than", "about", "into", "from", "which", "who", "whom", "what", "when", "where",
    "also", "been", "there", "here", "such", "only", "other", "some", "more", "most", "very",
    "just", "over", "under", "then", "once", "each", "both", "same", "while", "within",
    "upon", "between", "against", "during", "without", "because", "however", "could", "may",
    "might", "shall", "can", "his", "her", "him", "she", "he", "you", "your", "all", "out",
    "next", "per", "via", "said",
}


def normalize_tokens(text: str) -> list[str]:
    """Lowercased alphanumeric runs. Used on both sides of the answer match
    so punctuation/spacing differences (e.g. the extractive summarizer's
    split-on-'.' turning "$2.5M" into "$2. 5M") don't count as lost
    content - only actually missing words do."""
    return re.findall(r"[a-z0-9]+", text.lower())


def contains_answer(content: str | None, answer: str) -> bool:
    """Whole-token, contiguous match of answer's tokens inside content."""
    if not content:
        return False
    needle = normalize_tokens(answer)
    if not needle:
        return False
    hay = normalize_tokens(content)
    n = len(needle)
    return any(hay[i:i + n] == needle for i in range(len(hay) - n + 1))


def _overlaps(start: int, end: int, spans: list[dict]) -> bool:
    return any(start < s["end"] and s["start"] < end for s in spans)


def _is_sentence_initial(text: str, start: int) -> bool:
    prefix = text[:start].rstrip()
    return not prefix or prefix[-1] in ".!?:;\"“(\n"


def candidate_answers(text: str, excluded_spans: list[dict]) -> tuple[list[dict], list[dict]]:
    """Returns (specific, general) candidates, each {answer, start, end}.
    specific: contains a digit, or is capitalized mid-sentence (a name,
    product, place, figure). general: other content words (>= 5 chars,
    not stopwords). Tokens inside an annotated sensitive span are never
    candidates. Deduplicated case-insensitively, first occurrence kept."""
    specific, general, seen = [], [], set()
    for m in _TOKEN.finditer(text):
        tok = m.group(0).rstrip(".,:'’-")
        start, end = m.start(), m.start() + len(tok)
        key = tok.lower()
        if not tok or key in seen or key in _STOPWORDS:
            continue
        if _overlaps(start, end, excluded_spans):
            continue
        if not normalize_tokens(tok):
            continue
        has_digit = any(c.isdigit() for c in tok)
        capitalized = tok[0].isupper() and not _is_sentence_initial(text, start)
        if has_digit or capitalized:
            if len(tok) < 2:
                continue  # a lone digit/letter ("3") is too ambiguous to be a fair question
            seen.add(key)
            specific.append({"answer": tok, "start": start, "end": end})
        elif tok.isalpha() and len(tok) >= 5:
            seen.add(key)
            general.append({"answer": tok, "start": start, "end": end})
    return specific, general


def build_probes(record: dict, k: int = PROBES_PER_RECORD, seed: int = 0) -> list[dict]:
    """Up to k cloze probes for one corpus record. Deterministic per
    (seed, record id) - adding or reordering other records never changes
    this record's probes."""
    spans = record.get("labels", {}).get("sensitive_spans") or []
    specific, general = candidate_answers(record["text"], spans)
    rng = random.Random(f"{seed}:{record['id']}")
    chosen = rng.sample(specific, min(MAX_SPECIFIC, len(specific)))
    chosen += rng.sample(general, min(k - len(chosen), len(general)))
    if len(chosen) < k:  # short record with few general words: top up from specific
        rest = [c for c in specific if c not in chosen]
        chosen += rng.sample(rest, min(k - len(chosen), len(rest)))
    chosen.sort(key=lambda c: c["start"])

    text = record["text"]
    return [{
        "probe_id": f"{record['id']}#{i}",
        "corpus_record_id": record["id"],
        "answer": c["answer"],
        "answer_kind": "specific" if c in specific else "general",
        "query": text[:c["start"]] + BLANK + text[c["end"]:],
    } for i, c in enumerate(chosen)]


def build_all_probes(records: list[dict], k: int = PROBES_PER_RECORD, seed: int = 0) -> list[dict]:
    return [p for r in records for p in build_probes(r, k=k, seed=seed)]
