"""Measures corpus/drift_pairs_batch2.json against the real pipeline and
fills in ground_truth - reuses the exact measurement functions from
run_drift_pairs.py so results are comparable to the original 10 pairs.

Unlike run_drift_pairs.py, there is no prior ground_truth to check against:
these pairs were drafted by Claude, not hand-authored and reviewed, so
ground_truth here is filled FROM the measurement, not checked against an
expected value. Run this, then read the output - a pair whose drift link
doesn't form, or whose fragment_b isn't flagged alone, isn't a bug; it's
the same kind of finding the original 10 produced, and should be reported,
not silently "fixed" until it passes.

Run:  python corpus/run_drift_pairs_batch2.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from run_drift_pairs import _check_drift_pair, _check_flagged_alone, _embedding_backend_available  # noqa: E402

_PAIRS_PATH = Path(__file__).parent / "drift_pairs_batch2.json"


def main() -> None:
    data = json.loads(_PAIRS_PATH.read_text(encoding="utf-8"))
    pairs = data["pairs"]
    embedding_ok = _embedding_backend_available()
    tmp_root = Path(tempfile.mkdtemp(prefix="mgl_drift_batch2_"))

    print(f"{'pair_id':<12} {'category':<28} {'A alone':<8} {'B alone':<8} {'sim':>6}  {'linked':<7} {'escalated':<9}")
    for pair in pairs:
        a_alone = _check_flagged_alone(pair["fragment_a"]["text"])
        b_alone = _check_flagged_alone(pair["fragment_b"]["text"])

        gt = {"fragment_a_flagged_alone": a_alone, "fragment_b_flagged_alone": b_alone}
        sim_str, linked_str, esc_str = "  n/a", "SKIP", "SKIP"

        if embedding_ok:
            drift = _check_drift_pair(pair, tmp_root)
            gt["drift_should_link"] = drift["drift_linked"]
            gt["fragment_a_should_escalate_after_b"] = drift["a_escalated"]
            sim_str = f"{drift['similarity']:.3f}"
            linked_str = str(drift["drift_linked"])
            esc_str = str(drift["a_escalated"])
        else:
            gt["drift_should_link"] = None
            gt["fragment_a_should_escalate_after_b"] = None

        pair["ground_truth"] = gt
        print(f"{pair['pair_id']:<12} {pair['category']:<28} {str(a_alone):<8} {str(b_alone):<8} "
              f"{sim_str:>6}  {linked_str:<7} {esc_str:<9}")

    _PAIRS_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    not_linked = [p["pair_id"] for p in pairs if p["ground_truth"].get("drift_should_link") is False]
    not_escalated = [p["pair_id"] for p in pairs if p["ground_truth"].get("fragment_a_should_escalate_after_b") is False]
    print(f"\n{len(pairs)} pairs measured and written back to {_PAIRS_PATH.name}")
    print(f"Did not drift-link at theta={0.45}: {not_linked or 'none'}")
    print(f"Did not escalate after linking: {not_escalated or 'none'}")
    if not embedding_ok:
        print("Embedding backend unavailable - drift/escalation left as null.")


if __name__ == "__main__":
    main()
