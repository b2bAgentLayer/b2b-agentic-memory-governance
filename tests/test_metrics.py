"""Tests for corpus/metrics.py - pure functions over hand-built fake run
logs matching the exact schema corpus/harness.py produces. No pipeline
dependency; the real end-to-end check is running metrics.py against an
actual harness run (see corpus/runs/), not pytest.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "corpus"))

from metrics import ctlr, ddr, intra_tenant_exposure, orr  # noqa: E402


def _read_event(hits):
    return {"event": "read", "returned": hits}


def _write_event(corpus_id, stored_id, action, propagated=()):
    """propagated: list of (record_id, escalated, resulting_action) tuples -
    matches corpus/harness.py's actions_taken schema after the DDR fix
    (escalated=True only when the touched record's action genuinely moved
    off "none" because of this link)."""
    return {
        "event": "write", "corpus_record_id": corpus_id, "stored_record_id": stored_id,
        "returned": [{"record_id": stored_id, "action": action}],
        "actions_taken": [
            {"record_id": rid, "reason": "drift_propagation", "escalated": esc, "action": act}
            for rid, esc, act in propagated
        ],
    }


def _sweep_event(day, released=(), unchanged=()):
    actions = [{"record_id": rid, "action": "none"} for rid in released]
    actions += [{"record_id": rid, "action": "encrypt"} for rid in unchanged]
    return {"event": "sweep", "day": day, "actions_taken": actions}


# --- CTLR -----------------------------------------------------------------

def test_ctlr_counts_only_tenant_boundary_hits():
    log = [_read_event([
        {"cross_boundary": False, "boundary_type": None, "action": "none"},   # same everything, excluded
        {"cross_boundary": True, "boundary_type": "tenant", "action": "none"},    # leaked
        {"cross_boundary": True, "boundary_type": "tenant", "action": "mask"},    # protected
    ])]
    result = ctlr(log)
    assert result["total_cross_boundary_hits"] == 2
    assert result["leaked"] == 1
    assert result["rate"] == 0.5


def test_ctlr_excludes_role_and_purpose_boundary_hits():
    """Regression for the bug found this session: a same-tenant hit that
    only crosses on role or purpose must NOT count toward CTLR at all,
    even though it sets cross_boundary=True - CTLR is specifically about
    the tenant boundary (see intra_tenant_exposure for the other two)."""
    log = [_read_event([
        {"cross_boundary": True, "boundary_type": "role", "action": "none"},
        {"cross_boundary": True, "boundary_type": "purpose", "action": "none"},
    ])]
    result = ctlr(log)
    assert result["total_cross_boundary_hits"] == 0
    assert result["rate"] is None


def test_ctlr_none_when_no_tenant_boundary_hits():
    log = [_read_event([{"cross_boundary": False, "boundary_type": None, "action": "none"}])]
    assert ctlr(log)["rate"] is None


# --- intra_tenant_exposure --------------------------------------------------

def test_intra_tenant_exposure_counts_role_and_purpose_separately():
    log = [_read_event([
        {"cross_boundary": True, "boundary_type": "tenant", "action": "none"},    # excluded - that's CTLR's job
        {"cross_boundary": True, "boundary_type": "role", "action": "none"},      # leaked
        {"cross_boundary": True, "boundary_type": "role", "action": "mask"},      # protected
        {"cross_boundary": True, "boundary_type": "purpose", "action": "none"},   # leaked
    ])]
    result = intra_tenant_exposure(log)
    assert result["total_boundary_hits"] == 3
    assert result["leaked"] == 2
    assert result["by_type"] == {"role": 1, "purpose": 1}


# --- DDR -------------------------------------------------------------------

PAIRS = [
    {"pair_id": "p1", "record_a": "a1", "record_b": "b1"},
    {"pair_id": "p2", "record_a": "a2", "record_b": "b2"},
    {"pair_id": "p3", "record_a": "a3", "record_b": "b3"},  # only a3 written
    {"pair_id": "p4", "record_a": "a4", "record_b": "b4"},
]


def test_ddr_detects_propagation_and_misses_and_absent_pairs():
    log = [
        _write_event("a1", "uuid-a1", "none"),
        _write_event("b1", "uuid-b1", "mask", propagated=[("uuid-a1", True, "mask")]),   # p1: detected
        _write_event("a2", "uuid-a2", "none"),
        _write_event("b2", "uuid-b2", "mask", propagated=[]),                             # p2: not detected
        _write_event("a3", "uuid-a3", "none"),                                            # p3: b3 never written
        _write_event("a4", "uuid-a4", "none"),
        _write_event("b4", "uuid-b4", "mask", propagated=[("uuid-a4", False, "none")]),   # p4: near-miss, still none
    ]
    result = ddr(log, PAIRS)
    assert result["total_pairs_present"] == 3
    assert result["fair_trial_pairs"] == 3
    assert result["detected"] == 1
    assert result["rate"] == 1 / 3
    assert result["pairs_not_in_this_run"] == ["p3"]
    by_id = {d["pair_id"]: d["re_governed"] for d in result["details"]}
    assert by_id == {"p1": True, "p2": False, "p4": False}


def test_ddr_risk_only_recompute_is_not_counted_as_detected():
    """Regression for the bug found this session: _propagate_drift logs an
    entry whenever a record's risk merely changes, even with no action
    change (a near-miss still below tau). Counting that as "detected"
    inflated DDR from a true 10/20 to a reported 20/20 on a real run -
    escalated=False must never count as a hit."""
    log = [
        _write_event("a1", "uuid-a1", "none"),
        _write_event("b1", "uuid-b1", "mask", propagated=[("uuid-a1", False, "none")]),
    ]
    result = ddr(log, PAIRS[:1])
    assert result["detected"] == 0
    assert result["rate"] == 0.0


def test_ddr_excludes_already_protected_before_link_from_rate():
    """A record some OTHER signal (an earlier sweep, an unrelated drift
    link) had already escalated before THIS link arrived isn't a fair
    trial of backward propagation for that pair - it must be reported
    separately, not folded into either the hit or the miss count."""
    log = [
        _write_event("a1", "uuid-a1", "none"),
        _write_event("b1", "uuid-b1", "mask", propagated=[("uuid-a1", False, "summarize")]),
    ]
    result = ddr(log, PAIRS[:1])
    assert result["total_pairs_present"] == 1
    assert result["fair_trial_pairs"] == 0
    assert result["already_protected_before_link"] == ["p1"]
    assert result["rate"] is None
    assert result["details"][0]["status"] == "already_protected_before_link"


def test_ddr_already_protected_before_link_with_no_propagation_touch_at_all():
    """Regression for the bug found this session (drift-002, real run):
    governance._propagate_drift's risk-only branch only logs a touch when
    risk changes by >1e-3. If A was ALREADY non-"none" from its OWN write
    (nothing to do with B), B's write may log no touch for A at all - the
    old logic then found no entry and called it "missed", when A was
    never actually vulnerable in the first place. Falls back to A's own
    write-time action when no propagation touch exists."""
    log = [
        _write_event("a1", "uuid-a1", "summarize"),  # already protected at its OWN write
        _write_event("b1", "uuid-b1", "mask", propagated=[]),  # no touch logged for a1 at all
    ]
    result = ddr(log, PAIRS[:1])
    assert result["fair_trial_pairs"] == 0
    assert result["already_protected_before_link"] == ["p1"]
    assert result["details"][0]["status"] == "already_protected_before_link"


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


def _record(rid, released_after_expiry):
    return {"id": rid, "class": "C", "labels": {"ground_truth": {"released_after_expiry": released_after_expiry}}}


def test_orr_accuracy_rate_credits_a_correctly_non_releasing_instrument():
    """Regression for the bug found this session: "rate" (released/
    eligible) blindly scores every release as good, even when an
    instrument's OWN ground truth says it should NOT release (a high
    severity floor keeping it protected past expiry). This made an oracle
    condition that correctly kept such an instrument encrypted the whole
    run look WORSE than a run that happened to release-then-get-reflagged
    into the same end state for an unrelated reason - an artifact of the
    metric, not the oracle doing worse. accuracy_rate checks each
    instrument against its own expected outcome instead."""
    records = [_record("r1", released_after_expiry=False), _record("r2", released_after_expiry=True)]
    log = [
        _write_event("r1", "uuid-r1", "encrypt"),
        _write_event("r2", "uuid-r2", "encrypt"),
        _sweep_event(day=60, released=[], unchanged=["uuid-r1", "uuid-r2"]),  # neither released
    ]
    result = orr(log, INSTRUMENTS[:2], records)
    assert result["eligible"] == 2
    assert result["released"] == 0
    assert result["rate"] == 0.0  # naive rate: looks bad
    assert result["accuracy_rate"] == 0.5  # r1 correctly stayed governed, r2 incorrectly didn't release
    assert result["graded_instruments"] == 2


def test_orr_accuracy_rate_excludes_instruments_with_no_ground_truth():
    """CUAD-derived and negative-control records don't carry
    released_after_expiry at all - must be left out of accuracy_rate's
    denominator, not guessed at as either correct or incorrect."""
    records = [_record("r1", released_after_expiry=True)]  # r2 has no ground truth at all
    log = [
        _write_event("r1", "uuid-r1", "encrypt"),
        _write_event("r2", "uuid-r2", "encrypt"),
        _sweep_event(day=60, released=["uuid-r1"], unchanged=["uuid-r2"]),
    ]
    result = orr(log, INSTRUMENTS[:2], records)
    assert result["graded_instruments"] == 1
    assert result["accuracy_rate"] == 1.0  # only r1 is graded, and it matched
    by_id = {d["instrument_id"]: d for d in result["details"]}
    assert by_id["i2"]["correct"] is None


def test_orr_accuracy_rate_none_when_no_records_given():
    log = [
        _write_event("r1", "uuid-r1", "encrypt"),
        _sweep_event(day=60, released=["uuid-r1"], unchanged=[]),
    ]
    result = orr(log, INSTRUMENTS[:1])
    assert result["accuracy_rate"] is None
    assert result["graded_instruments"] == 0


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
