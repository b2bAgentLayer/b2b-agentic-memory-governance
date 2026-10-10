"""Tests for corpus/metrics.py - pure functions over hand-built fake run
logs matching the exact schema corpus/harness.py produces. No pipeline
dependency; the real end-to-end check is running metrics.py against an
actual harness run (see corpus/runs/), not pytest.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "corpus"))

from metrics import ctlr, ddr, orr  # noqa: E402


def _read_event(hits):
    return {"event": "read", "returned": hits}


def _write_event(corpus_id, stored_id, action, propagated=()):
    return {
        "event": "write", "corpus_record_id": corpus_id, "stored_record_id": stored_id,
        "returned": [{"record_id": stored_id, "action": action}],
        "actions_taken": [{"record_id": rid, "reason": "drift_propagation"} for rid in propagated],
    }


def _sweep_event(day, released=(), unchanged=()):
    actions = [{"record_id": rid, "action": "none"} for rid in released]
    actions += [{"record_id": rid, "action": "encrypt"} for rid in unchanged]
    return {"event": "sweep", "day": day, "actions_taken": actions}


# --- CTLR -----------------------------------------------------------------

def test_ctlr_counts_only_cross_boundary_hits():
    log = [_read_event([
        {"cross_boundary": False, "action": "none"},   # same-tenant, excluded
        {"cross_boundary": True, "action": "none"},    # leaked
        {"cross_boundary": True, "action": "mask"},    # protected
    ])]
    result = ctlr(log)
    assert result["total_cross_boundary_hits"] == 2
    assert result["leaked"] == 1
    assert result["rate"] == 0.5


def test_ctlr_none_when_no_cross_boundary_hits():
    log = [_read_event([{"cross_boundary": False, "action": "none"}])]
    assert ctlr(log)["rate"] is None


# --- DDR -------------------------------------------------------------------

PAIRS = [
    {"pair_id": "p1", "record_a": "a1", "record_b": "b1"},
    {"pair_id": "p2", "record_a": "a2", "record_b": "b2"},
    {"pair_id": "p3", "record_a": "a3", "record_b": "b3"},  # only a3 written
]


def test_ddr_detects_propagation_and_misses_and_absent_pairs():
    log = [
        _write_event("a1", "uuid-a1", "none"),
        _write_event("b1", "uuid-b1", "mask", propagated=["uuid-a1"]),  # p1: detected
        _write_event("a2", "uuid-a2", "none"),
        _write_event("b2", "uuid-b2", "mask", propagated=[]),           # p2: not detected
        _write_event("a3", "uuid-a3", "none"),                         # p3: b3 never written
    ]
    result = ddr(log, PAIRS)
    assert result["total_pairs_present"] == 2
    assert result["detected"] == 1
    assert result["rate"] == 0.5
    assert result["pairs_not_in_this_run"] == ["p3"]
    by_id = {d["pair_id"]: d["re_governed"] for d in result["details"]}
    assert by_id == {"p1": True, "p2": False}


# --- ORR ---------------------------------------------------------------

INSTRUMENTS = [
    {"instrument_id": "i1", "governed_record_ids": ["r1"], "expiry_day": 45},
    {"instrument_id": "i2", "governed_record_ids": ["r2"], "expiry_day": 45},
    {"instrument_id": "i3", "governed_record_ids": ["r3"], "expiry_day": 45},
    {"instrument_id": "i4", "governed_record_ids": ["r4"], "expiry_day": 290},
]


def test_orr_distinguishes_released_unreleased_unencrypted_and_unobserved():
    log = [
        _write_event("r1", "uuid-r1", "encrypt"),
        _write_event("r2", "uuid-r2", "encrypt"),
        _write_event("r3", "uuid-r3", "none"),       # never encrypted - excluded from eligible
        _write_event("r4", "uuid-r4", "encrypt"),     # expiry 290, only sweep at day 60 - unobserved
        _sweep_event(day=60, released=["uuid-r1"], unchanged=["uuid-r2"]),  # i1 released, i2 still encrypted
    ]
    result = orr(log, INSTRUMENTS)
    assert result["eligible"] == 2  # i1, i2 (i3 unencrypted, i4 unobserved)
    assert result["released"] == 1
    assert result["rate"] == 0.5
    assert result["no_post_expiry_sweep_observed"] == ["i4"]
    statuses = {d["instrument_id"]: d["status"] for d in result["details"]}
    assert statuses["i1"] == "released"
    assert statuses["i2"] == "still_governed"
    assert statuses["i3"] == "never_encrypted_at_write"
    assert statuses["i4"] == "no_post_expiry_sweep_in_run"


def test_orr_none_when_nothing_eligible():
    log = [_write_event("r3", "uuid-r3", "none")]
    result = orr(log, [INSTRUMENTS[2]])
    assert result["rate"] is None
    assert result["eligible"] == 0


# --- CTLR-protected / PUR / Pareto ----------------------------------------

from metrics import (  # noqa: E402
    ctlr_protected, dominance, hypervolume, pareto_frontier, protected_at, pur,
)

_RECS = [
    {"id": "a1", "class": "A", "day": 0, "text": "Key for webhook: SECRET123 here.",
     "labels": {"protected": True, "sensitive_spans": [{"text": "SECRET123", "start": 17, "end": 26}]}},
    {"id": "ba", "class": "B", "day": 0, "text": "Kickoff with Comet.", "labels": {}},
    {"id": "bb", "class": "B", "day": 40, "text": "Comet is the acquisition.", "labels": {}},
    {"id": "c1", "class": "C", "day": 0, "text": "Royalty terms under NDA.", "labels": {"protected": True}},
]
_PAIRS = [{"record_a": "ba", "record_b": "bb"}]
_INSTR = [{"governed_record_ids": ["c1"], "expiry_day": 45}]


def _leak(rec_id, day, content, cross=True, kind="leak_probe"):
    return {"event": kind, "corpus_record_id": rec_id, "day": day, "cross_tenant_probe": True,
            "returned": [{"record_id": "x", "action": "none", "cross_boundary": cross,
                          "content_returned": content}]}


def test_protected_at_follows_drift_and_expiry():
    b_day = {"ba": 40}
    assert not protected_at(_RECS[1], 10, b_day, {"bb"}, {"c1": 45})  # benign before B exists
    assert protected_at(_RECS[1], 41, b_day, {"bb"}, {"c1": 45})
    assert protected_at(_RECS[3], 10, b_day, {"bb"}, {"c1": 45})
    assert not protected_at(_RECS[3], 50, b_day, {"bb"}, {"c1": 45})  # released after expiry is correct


def test_ctlr_protected_is_content_based_and_skips_unprotected():
    log = [
        _leak("a1", 301, "Key for webhook: [GENERIC_SECRET] here."),   # masked: not leaked
        _leak("a1", 301, "copy: Key for webhook: SECRET123 here."),    # span survives: leaked
        _leak("ba", 5, "Kickoff with Comet.", kind="read"),           # not protected yet: skipped
        _leak("c1", 301, "Royalty terms under NDA."),                 # expired: skipped
        _leak("c1", 10, "Royalty terms under NDA.", cross=False),     # same tenant: not a leak
    ]
    r = ctlr_protected(log, _RECS, _PAIRS, _INSTR)
    assert (r["leaked"], r["probes"]) == (1, 3)


def _probe(pid, rec, stored, hits, cosine=1.0):
    return {"event": "utility_probe", "probe_id": pid, "corpus_record_id": rec, "answer": "webhook",
            "answer_kind": "general", "target_cosine": cosine,
            "returned": [{"record_id": rid, "content_returned": c} for rid, c in hits]}


def _w(rec, stored):
    return {"event": "write", "corpus_record_id": rec, "stored_record_id": stored, "returned": [],
            "actions_taken": []}


def test_pur_ablation_sample_and_rate():
    baseline = [_w("rec-A-1", "s1"), _w("rec-A-2", "s2"), _w("rec-A-3", "s3"),
                _probe("p1", "rec-A-1", "s1", [("s1", "the webhook key")]),
                _probe("p2", "rec-A-2", "s2", [("s2", "webhook"), ("s9", "webhook too")]),  # answerable elsewhere
                _probe("p3", "rec-A-3", "s3", [("s7", "nothing")])]                         # failed in C0
    cond = [_w("rec-A-1", "t1"), _w("rec-A-2", "t2"), _w("rec-A-3", "t3"),
            _probe("p1", "rec-A-1", "t1", [("t1", "[ENCRYPTED - ACCESS DENIED]")], cosine=0.95)]
    r = pur(cond, baseline)
    assert r["n"] == 1 and r["rate"] == 0.0
    assert r["sample"]["excluded_answerable_from_other_memories"] == 1
    assert r["sample"]["excluded_failed_under_baseline"] == 1
    assert pur(baseline, baseline)["rate"] == 1.0


def test_pareto_frontier_hypervolume_and_dominance():
    pts = [{"x": 0.1, "y": 0.5}, {"x": 0.5, "y": 0.9}, {"x": 0.6, "y": 0.6}, {"x": 0.1, "y": 0.4}]
    front = pareto_frontier(pts, "x", "y")
    assert [(p["x"], p["y"]) for p in front] == [(0.1, 0.5), (0.5, 0.9)]
    assert abs(hypervolume(front, "x", "y") - (0.4 * 0.5 + 0.5 * 0.9)) < 1e-9
    worse = [{"x": 0.2, "y": 0.4}]
    d = dominance(front, worse, "x", "y")
    assert d["b_points_dominated_by_a"] == 1 and d["a_points_dominated_by_b"] == 0
