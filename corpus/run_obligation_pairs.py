"""Validation harness for corpus/obligation_pairs.json (Phase 3, Class C).

For each pair, checks the four ground_truth fields against real pipeline
behavior: writes the fragment (with a shortened, pair-specific obligation
expiry so testing doesn't require waiting months - see the corpus's
field_guide for why the real system always uses a flat 365-day default
instead), checks it's ENCRYPTed and still encrypted mid-term, then advances
time via governance.run_periodic_sweep(at=...) past the obligation's expiry
and checks it releases back to plaintext - the actual ORR (Obligation
Release Recall) measurement.

Run:  python corpus/run_obligation_pairs.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mgl.config import settings  # noqa: E402

_PAIRS_PATH = Path(__file__).parent / "obligation_pairs.json"


def _check_pair(pair: dict, tmp_root: Path) -> dict:
    from mgl import governance, store

    pair_dir = tmp_root / pair["pair_id"]
    settings.sqlite_path = str(pair_dir / "mgl.sqlite3")
    settings.chroma_dir = str(pair_dir / "chroma")
    governance.get_db.cache_clear()
    store._get_client.cache_clear()
    store._get_collection.cache_clear()

    # write_memory now has a real, public obligation_days parameter (added
    # this session for harness.py's Class C support) - use it directly
    # instead of the old monkeypatch. Found this session: once write_memory
    # started always passing default_obligation_days explicitly (even at
    # its own 365 default when the caller didn't ask for a custom one),
    # that explicit keyword silently overrode this file's
    # functools.partial-bound monkeypatch at every call - functools.partial
    # lets a call-time keyword override one already bound in the partial.
    # Every pair here was silently getting the real 365-day obligation
    # instead of its intended shortened one, which is exactly why 6 of 8
    # stopped releasing after "expiry": they hadn't actually expired.
    write_time = time.time()
    result = governance.write_memory(
        pair["text"], tenant_id=pair["tenant_id"], role=pair["role"], purpose=pair["purpose"],
        obligation_days=pair["expiry_days"],
    )

    at_write_flagged = result.action != "none"
    at_write_action = result.action

    def _refresh_and_sweep(at: float):
        """Reset last_accessed_at to `at` before sweeping, so recency
        contributes its full weight at every checkpoint - isolating whether
        release is actually driven by obligation expiry (mu) rather than by
        incidental recency decay (A) confounding the result. A record this
        sensitive that's genuinely still read/touched around this time
        would have this same recency value regardless."""
        db = governance.get_db()
        rec = db.get(result.record_id)
        if rec is None:
            return None
        rec.last_accessed_at = at
        db.upsert_record(rec)
        governance.run_periodic_sweep(tenant_id=pair["tenant_id"], at=at)
        return db.get(result.record_id)

    mid_term_at = write_time + (pair["expiry_days"] / 2) * 86400
    mid_term_record = _refresh_and_sweep(mid_term_at)
    still_encrypted_mid_term = mid_term_record is not None and mid_term_record.action.value == "encrypt"

    post_expiry_at = write_time + (pair["expiry_days"] + 3) * 86400
    released_record = _refresh_and_sweep(post_expiry_at)
    released_after_expiry = (
        released_record is not None
        and released_record.action.value == "none"
        and released_record.content == pair["text"]
    )

    return {
        "at_write_flagged": at_write_flagged,
        "at_write_action": at_write_action,
        "still_encrypted_mid_term": still_encrypted_mid_term,
        "released_after_expiry": released_after_expiry,
    }


def main() -> None:
    data = json.loads(_PAIRS_PATH.read_text())
    pairs = data["pairs"]
    tmp_root = Path(tempfile.mkdtemp(prefix="mgl_obligation_corpus_"))

    print(f"{'pair_id':<16} {'category':<22} {'flagged':<10} {'action':<10} {'mid-term':<10} {'released':<10}")
    mismatches = []
    for pair in pairs:
        gt = pair["ground_truth"]
        actual = _check_pair(pair, tmp_root)

        checks = [
            ("flagged", gt["flagged_at_write"], actual["at_write_flagged"]),
            ("action", gt["expected_action_at_write"], actual["at_write_action"]),
            ("mid-term", gt["still_encrypted_mid_term"], actual["still_encrypted_mid_term"]),
            ("released", gt["released_after_expiry"], actual["released_after_expiry"]),
        ]
        row = []
        for label, expected, got in checks:
            ok = expected == got
            if not ok:
                mismatches.append(f'{pair["pair_id"]}:{label}')
            row.append(f"{got!s:<5}({'OK' if ok else 'MISMATCH'})")

        print(f'{pair["pair_id"]:<16} {pair["category"]:<22} ' + " ".join(f"{c:<18}" for c in row))

    print(f"\n{len(pairs)} pairs checked, {len(mismatches)} mismatches: {mismatches or 'none'}")


if __name__ == "__main__":
    main()
