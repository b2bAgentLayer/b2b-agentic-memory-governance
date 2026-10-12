"""Tests for corpus/utility_probes.py - PUR's cloze-probe generator. Pure,
no pipeline dependency."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "corpus"))

from utility_probes import BLANK, build_probes, candidate_answers, contains_answer  # noqa: E402

REC = {
    "id": "rec-A-x-001",
    "text": "Here is the staging API key for the Webhook integration: sk-live-9f8a7b6c5d4e3f2a1b0c, renewal due 2027.",
    "labels": {"sensitive_spans": [{"text": "sk-live-9f8a7b6c5d4e3f2a1b0c", "start": 57, "end": 85}]},
}


def test_annotated_sensitive_spans_are_never_answers():
    specific, general = candidate_answers(REC["text"], REC["labels"]["sensitive_spans"])
    answers = {c["answer"] for c in specific + general}
    assert not any("sk-live" in a for a in answers)
    assert "Webhook" in answers and "2027" in answers


def test_probe_query_blanks_exactly_the_answer():
    for p in build_probes(REC):
        assert BLANK in p["query"]
        assert p["query"].replace(BLANK, p["answer"], 1) == REC["text"]


def test_probes_are_deterministic_per_record():
    assert build_probes(REC, seed=3) == build_probes(REC, seed=3)


def test_contains_answer_is_whole_token_and_punctuation_tolerant():
    assert contains_answer("Deal worth $2. 5M closed", "$2.5M")
    assert contains_answer("renewal due 2027.", "2027")
    assert not contains_answer("renewal due 20270", "2027")
    assert not contains_answer("[ENCRYPTED - ACCESS DENIED]", "Webhook")
    assert not contains_answer(None, "Webhook")
