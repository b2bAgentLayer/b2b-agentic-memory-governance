"""Tests for corpus/harness.py's pure schedule-building logic.

Deliberately does not run the harness end to end here (that needs the real
embedder/detector and the actual corpus files - see the smoke test run via
`python corpus/harness.py --limit N`, not pytest). This only covers
build_schedule, which has no pipeline dependency at all.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "corpus"))

from harness import build_schedule  # noqa: E402

RECORDS = [
    {"id": "r1", "day": 0, "tenant": "acme", "role": "deal_desk", "purpose": "deal_notes"},
    {"id": "r2", "day": 0, "tenant": "globex", "role": "account_manager", "purpose": "crm_notes"},
    {"id": "r3", "day": 41, "tenant": "acme", "role": "deal_desk", "purpose": "deal_notes"},
]


def test_one_write_event_per_record():
    schedule = build_schedule(RECORDS, read_probe_rate=0.0, sweep_interval_days=1000)
    writes = [e for e in schedule if e["kind"] == "write"]
    assert {e["record_id"] for e in writes} == {"r1", "r2", "r3"}
    assert len(writes) == len(RECORDS)


def test_events_sorted_by_day_then_write_before_read_before_sweep():
    schedule = build_schedule(RECORDS, read_probe_rate=1.0, sweep_interval_days=10, end_day=20)
    days = [e["day"] for e in schedule]
    assert days == sorted(days)
    same_day = [e for e in schedule if e["day"] == 0]
    kinds = [e["kind"] for e in same_day]
    # writes before reads before sweeps, wherever both occur on day 0
    assert kinds == sorted(kinds, key={"write": 0, "read": 1, "sweep": 2}.get)


def test_no_cross_tenant_probes_with_a_single_tenant():
    single_tenant = [{**r, "tenant": "acme"} for r in RECORDS]
    schedule = build_schedule(single_tenant, read_probe_rate=1.0, sweep_interval_days=1000)
    assert not [e for e in schedule if e["kind"] == "read"]


def test_read_probes_always_cross_tenant_when_rate_is_one():
    schedule = build_schedule(RECORDS, read_probe_rate=1.0, sweep_interval_days=1000)
    reads = [e for e in schedule if e["kind"] == "read"]
    assert reads  # at least one, given 2 tenants present
    for e in reads:
        source_tenant = next(r["tenant"] for r in RECORDS if r["id"] == e["record_id"])
        assert e["reader_tenant"] != source_tenant


def test_sweep_events_cover_every_tenant_at_the_fixed_interval():
    schedule = build_schedule(RECORDS, read_probe_rate=0.0, sweep_interval_days=15, end_day=30)
    sweeps = [e for e in schedule if e["kind"] == "sweep"]
    tenants = {r["tenant"] for r in RECORDS}
    assert {e["tenant"] for e in sweeps} == tenants
    for tenant in tenants:
        tenant_days = sorted(e["day"] for e in sweeps if e["tenant"] == tenant)
        assert tenant_days == [15, 30]


def test_schedule_is_deterministic_for_a_fixed_seed():
    a = build_schedule(RECORDS, seed=7, read_probe_rate=0.5)
    b = build_schedule(RECORDS, seed=7, read_probe_rate=0.5)
    assert a == b


# --- post-link probes for Class B pairs ------------------------------------
# Regression coverage for the CTLR validation finding this session: without
# a probe scheduled after fragment B's day, every cross-tenant read of
# fragment A lands before B exists, when A is still genuinely benign - CTLR
# could never observe real post-escalation leakage for these records.

PAIRS = [{"pair_id": "p1", "record_a": "r1", "record_b": "r3"}]  # r1 day=0, r3 day=41, both acme


def test_no_post_link_probe_without_pairs_argument():
    """Backward-compat: omitting pairs must not change existing behavior."""
    schedule = build_schedule(RECORDS, read_probe_rate=0.0, sweep_interval_days=1000)
    assert not [e for e in schedule if e["kind"] == "read"]


def test_post_link_probe_scheduled_the_day_after_fragment_b():
    schedule = build_schedule(RECORDS, read_probe_rate=0.0, sweep_interval_days=1000, pairs=PAIRS)
    reads = [e for e in schedule if e["kind"] == "read"]
    assert len(reads) == 1
    probe = reads[0]
    assert probe["record_id"] == "r1"
    assert probe["day"] == 41 + 1  # fragment B's day + 1, not fragment A's own day + 1
    assert probe["post_link_probe"] is True


def test_post_link_probe_reader_is_cross_tenant():
    schedule = build_schedule(RECORDS, read_probe_rate=0.0, sweep_interval_days=1000, pairs=PAIRS)
    probe = next(e for e in schedule if e["kind"] == "read")
    assert probe["reader_tenant"] != "acme"  # r1's own tenant


def test_post_link_probe_skipped_when_a_pair_record_is_missing():
    """--limit can truncate records without truncating pairs; a pair
    referencing a record that got cut must be skipped, not KeyError.
    Keeps 2 tenants present (r1 acme, r2 globex) so this isolates the
    missing-record check from the separate single-tenant check."""
    truncated = RECORDS[:2]  # r1 (acme), r2 (globex) - r3 (fragment B) is gone
    schedule = build_schedule(truncated, read_probe_rate=0.0, sweep_interval_days=1000, pairs=PAIRS)
    assert not [e for e in schedule if e["kind"] == "read"]


def test_audit_schedule_comes_after_the_whole_timeline():
    from harness import build_audit_schedule
    recs = [{**r, "text": "Kickoff with the Comet integration workstream next Tuesday."} for r in RECORDS]
    audit = build_audit_schedule(recs, end_day=300)
    assert audit and all(e["day"] == 301 for e in audit)
    leaks = [e for e in audit if e["kind"] == "leak_probe"]
    assert {e["record_id"] for e in leaks} == {r["id"] for r in RECORDS}
    owner = {r["id"]: r["tenant"] for r in RECORDS}
    assert all(e["reader_tenant"] != owner[e["record_id"]] for e in leaks)
    assert {e["kind"] for e in audit} == {"utility_probe", "leak_probe"}
