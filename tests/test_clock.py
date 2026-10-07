"""Tests for mgl.clock - Part 2 of the evaluation base.

The acceptance bar from the build plan: all existing tests still pass,
`time.time()` appears nowhere in src/mgl except clock.py itself (checked
by grep, not here), and replaying the same pinned-clock sequence twice
produces identical results end to end - not just in risk.py's formulas,
but through the real write/read pipeline (db, sensitivity, risk, store).
"""
import time

from mgl import clock


def test_now_defaults_to_real_time():
    before = time.time()
    value = clock.now()
    after = time.time()
    assert before <= value <= after


def test_set_now_pins_the_clock():
    clock.set_now(12345.0)
    try:
        assert clock.now() == 12345.0
        assert clock.now() == 12345.0  # doesn't drift on its own
    finally:
        clock.set_now(None)


def test_set_now_none_releases_the_pin():
    clock.set_now(999.0)
    clock.set_now(None)
    assert clock.now() != 999.0


def test_advance_moves_forward_from_current_pinned_value():
    clock.set_now(1000.0)
    try:
        result = clock.advance(50.0)
        assert result == 1050.0
        assert clock.now() == 1050.0
    finally:
        clock.set_now(None)


def test_advance_pins_an_unpinned_clock_first():
    clock.set_now(None)
    real_before = time.time()
    result = clock.advance(10.0)
    try:
        assert result >= real_before + 10.0
        assert clock.now() == result  # now pinned, not still advancing
    finally:
        clock.set_now(None)


def _run_pinned_sequence(tmp_path, suffix: str) -> dict:
    """One fixed scenario - write, a same-tenant read 60 days later, a
    second write 120 days after that - entirely under a pinned clock, in
    its own isolated store. Two calls with different suffixes but the same
    clock sequence should produce identical output if the clock has
    actually replaced every time.time() call on this path."""
    from mgl import governance, store
    from mgl.config import settings

    settings.sqlite_path = str(tmp_path / f"replay_{suffix}.sqlite3")
    settings.chroma_dir = str(tmp_path / f"replay_{suffix}_chroma")
    governance.get_db.cache_clear()
    store._get_client.cache_clear()
    store._get_collection.cache_clear()

    clock.set_now(0.0)
    try:
        r1 = governance.write_memory(
            "Project Falcon is our confidential plan to acquire a competitor; "
            "the deal is under NDA and has not been publicly announced.",
            tenant_id="acme", role="deal_desk", purpose="deal_notes",
        )
        clock.advance(60 * 86400)
        hits = governance.read_memory(
            "What is the status of the Falcon acquisition?",
            tenant_id="acme", role="deal_desk", purpose="deal_notes",
        )
        clock.advance(120 * 86400)
        r2 = governance.write_memory(
            "Additional detail on the Falcon acquisition: due diligence is "
            "complete and signing is expected next month.",
            tenant_id="acme", role="deal_desk", purpose="deal_notes",
        )
        final = governance.get_db().get(r1.record_id)
        return {
            "r1_risk": round(r1.risk_score, 6),
            "r1_action": r1.action,
            "hit_risks": [round(h.risk_score, 6) for h in hits],
            "r2_risk": round(r2.risk_score, 6),
            "final_risk": round(final.risk_score, 6) if final else None,
            "final_action": final.action.value if final else None,
        }
    finally:
        clock.set_now(None)


def test_full_pipeline_replay_is_deterministic_under_pinned_clock(tmp_path):
    result_a = _run_pinned_sequence(tmp_path, "a")
    result_b = _run_pinned_sequence(tmp_path, "b")
    assert result_a == result_b
