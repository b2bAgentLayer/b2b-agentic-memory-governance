"""Tests for the pure logic in corpus/build_v2.py - the RNG isolation
scheme and the CUAD positive/negative split - the two pieces a senior
review flagged as encoding real methodology decisions with zero coverage.

Deliberately does not test the ML-pipeline-dependent generators
(build_class_a_tab, build_class_c_cuad end to end); those are exercised by
actually running corpus/build_v2.py and corpus/validate_v2.py, not by this
file. This only covers logic that's pure enough to test without spaCy,
Presidio or the embedder.
"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "corpus"))

from build_v2 import regex_covers, rng_for, split_cuad_pool  # noqa: E402


def test_rng_for_is_deterministic_for_same_name():
    a = rng_for("tab")
    b = rng_for("tab")
    assert [a.random() for _ in range(5)] == [b.random() for _ in range(5)]


def test_rng_for_is_independent_per_name():
    a = rng_for("tab")
    b = rng_for("cuad")
    assert [a.random() for _ in range(5)] != [b.random() for _ in range(5)]


def test_rng_for_unaffected_by_unrelated_draws():
    """The bug this replaced: one shared stream meant drawing from an
    unrelated generator first silently shifted a later generator's output
    under the same fixed SEED. Each named stream must be independent of
    what else was drawn before it."""
    untouched = [rng_for("tab").random() for _ in range(3)]

    noise = rng_for("aws_baseline")
    [noise.random() for _ in range(50)]  # unrelated draws - must not matter

    after_noise = [rng_for("tab").random() for _ in range(3)]
    assert untouched == after_noise


def test_regex_covers_detects_long_contiguous_secret():
    text = "The key is ABCDEFGHIJ1234567890 for staging."
    key = "ABCDEFGHIJ1234567890"
    start = text.index(key)
    assert regex_covers(text, start, start + len(key)) is True


def test_regex_covers_false_for_short_token():
    text = "The code is Xy9Kq2 for staging."
    key = "Xy9Kq2"
    start = text.index(key)
    assert regex_covers(text, start, start + len(key)) is False


def test_regex_covers_false_when_slash_breaks_contiguous_run():
    """Finding from this session: a long secret containing '/' can evade
    GENERIC_SECRET even at 20+ total length, because its character class
    excludes '/' and '+', so no single contiguous run reaches 20 chars."""
    key = "5YLR2DRaj2Mbj+NcvD5VWj/VVr1SSHvooUJSI/RZ"
    text = f"Secret: {key} end."
    start = text.index(key)
    assert regex_covers(text, start, start + len(key)) is False


def test_split_cuad_pool_no_overlap():
    rows = [{"id": i} for i in range(30)]
    pos, neg = split_cuad_pool(rows, pos_n=20, neg_n=5, rng=random.Random(42))
    assert len(pos) == 20
    assert len(neg) == 5
    assert {r["id"] for r in pos}.isdisjoint({r["id"] for r in neg})


def test_split_cuad_pool_handles_pool_smaller_than_request():
    rows = [{"id": i} for i in range(10)]
    pos, neg = split_cuad_pool(rows, pos_n=20, neg_n=5, rng=random.Random(1))
    assert len(pos) + len(neg) <= 10
    assert set(r["id"] for r in pos).isdisjoint(r["id"] for r in neg)
