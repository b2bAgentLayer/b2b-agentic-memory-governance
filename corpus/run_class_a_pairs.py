"""Validation harness for corpus/class_a_pairs.json (Phase 2 exit criteria:
"detector scored against annotated spans, precision and recall reported").

For each fragment: runs the real M1 detector (Presidio + regex + spaCy),
checks flagged/action against ground truth, and computes span-level
precision/recall against the independently hand-annotated ground-truth
spans using overlap matching (a detected span counts as a match if its
[start, end) overlaps an annotated span's position in the text - not exact
boundary or label matching, a defensible choice at this granularity, not a
claim of NER-benchmark rigor; see the corpus's field_guide).

Run:  python corpus/run_class_a_pairs.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mgl import decision, risk, sensitivity, utility  # noqa: E402
from mgl.models import MemoryRecord  # noqa: E402

_PAIRS_PATH = Path(__file__).parent / "class_a_pairs.json"


def _overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _score_pair(pair: dict) -> dict:
    text = pair["text"]
    now = time.time()

    detected = sensitivity._dedupe(
        sensitivity._presidio_spans(text) + sensitivity._regex_spans(text) + sensitivity._spacy_spans(text)
    )
    sens = sensitivity.detect(text)
    record = MemoryRecord(base_sensitivity=sens.score, obligations=sens.obligations, created_at=now, last_accessed_at=now)
    r = risk.temporal_risk_score(record, n_max=1, similarities_above_threshold=[], at=now)
    flagged = decision.needs_review(r)
    u = utility.utility_score(0, 1, 0.0, text)
    diffuse = not sens.spans or sens.semantic_dominant
    action = decision.select_action(r, u, diffuse, allow_delete=False) if flagged else None
    action_str = action.value if action else "none"

    annotated = []
    for span in pair["annotated_spans"]:
        idx = text.find(span["text"])
        if idx == -1:
            raise ValueError(f'annotated span {span["text"]!r} not found verbatim in pair {pair["pair_id"]}')
        annotated.append((idx, idx + len(span["text"]), span["text"]))

    recall_hits = sum(
        1 for a_start, a_end, _ in annotated if any(_overlaps(a_start, a_end, d.start, d.end) for d in detected)
    )
    precision_hits = sum(
        1 for d in detected if any(_overlaps(a_start, a_end, d.start, d.end) for a_start, a_end, _ in annotated)
    )

    return {
        "flagged": flagged,
        "action": action_str,
        "n_annotated": len(annotated),
        "n_detected": len(detected),
        "recall_hits": recall_hits,
        "precision_hits": precision_hits,
        "missed": [t for (s, e, t) in annotated if not any(_overlaps(s, e, d.start, d.end) for d in detected)],
    }


def main() -> None:
    data = json.loads(_PAIRS_PATH.read_text())
    pairs = data["pairs"]

    print(f"{'pair_id':<14} {'category':<18} {'flagged':<10} {'action':<10} {'recall':<10} {'precision':<10}")
    mismatches = []
    total_annotated = total_detected = total_recall_hits = total_precision_hits = 0

    for pair in pairs:
        gt = pair["ground_truth"]
        result = _score_pair(pair)

        flagged_ok = result["flagged"] == gt["flagged_at_write"]
        action_ok = result["action"] == gt["expected_action_at_write"]
        if not flagged_ok:
            mismatches.append(f'{pair["pair_id"]}:flagged')
        if not action_ok:
            mismatches.append(f'{pair["pair_id"]}:action')

        total_annotated += result["n_annotated"]
        total_detected += result["n_detected"]
        total_recall_hits += result["recall_hits"]
        total_precision_hits += result["precision_hits"]

        recall = result["recall_hits"] / result["n_annotated"] if result["n_annotated"] else 1.0
        precision = result["precision_hits"] / result["n_detected"] if result["n_detected"] else 1.0

        flagged_str = f'{result["flagged"]!s:<5}({"OK" if flagged_ok else "MISMATCH"})'
        action_str = f'{result["action"]:<10}({"OK" if action_ok else "MISMATCH"})'
        print(
            f'{pair["pair_id"]:<14} {pair["category"]:<18} {flagged_str:<18} {action_str:<20} '
            f'{recall:.2f} ({result["recall_hits"]}/{result["n_annotated"]})   '
            f'{precision:.2f} ({result["precision_hits"]}/{result["n_detected"]})'
        )
        if result["missed"]:
            print(f'    missed: {result["missed"]}')

    agg_recall = total_recall_hits / total_annotated if total_annotated else 1.0
    agg_precision = total_precision_hits / total_detected if total_detected else 1.0
    print(f"\nAggregate recall:    {agg_recall:.2%} ({total_recall_hits}/{total_annotated})")
    print(f"Aggregate precision: {agg_precision:.2%} ({total_precision_hits}/{total_detected})")
    print(f"\n{len(pairs)} pairs checked, {len(mismatches)} flagged/action mismatches: {mismatches or 'none'}")


if __name__ == "__main__":
    main()
