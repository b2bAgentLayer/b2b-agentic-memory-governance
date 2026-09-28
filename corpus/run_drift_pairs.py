"""Validation harness for corpus/drift_pairs.json (Phase 3, Class B).

For each pair, checks the four ground_truth fields against real pipeline
behavior:
  - fragment_a_flagged_alone / fragment_b_flagged_alone: run M1 + TRS on the
    fragment in isolation (no drift, no access history - exactly the
    write-time conditions write_memory itself uses), independent of the
    embedding backend.
  - drift_should_link / fragment_a_should_escalate_after_b: write both
    fragments through the real pipeline (fresh, isolated store per pair so
    pairs never drift-link with each other) and check the actual cosine
    similarity and post-propagation action. Skipped with a clear message if
    the embedding backend can't be imported in this environment (see
    ROADMAP.md - locally this is a Windows Smart App Control block on
    scikit-learn/grpc's compiled extensions, not a code issue).

Run:  python corpus/run_drift_pairs.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mgl import decision, risk, sensitivity  # noqa: E402
from mgl.config import settings  # noqa: E402
from mgl.models import MemoryRecord  # noqa: E402

_PAIRS_PATH = Path(__file__).parent / "drift_pairs.json"


def _check_flagged_alone(text: str) -> bool:
    """Would write_memory flag this text at write time, in complete
    isolation (no drift links, no access history)? Mirrors write_memory's
    own write-time TRS computation without touching the embedding backend."""
    now = time.time()
    sens = sensitivity.detect(text)
    record = MemoryRecord(base_sensitivity=sens.score, obligations=sens.obligations, created_at=now, last_accessed_at=now)
    r = risk.temporal_risk_score(record, n_max=1, similarities_above_threshold=[], at=now)
    return decision.needs_review(r)


def _embedding_backend_available() -> bool:
    try:
        from mgl import store

        store.embed("healthcheck")
        return True
    except ImportError as e:
        print(f"[!] Embedding backend unavailable ({e}); drift/escalation checks will be skipped for all pairs.\n")
        return False


def _check_drift_pair(pair: dict, tmp_root: Path) -> dict:
    """Isolated fresh store per pair, so pairs never drift-link with each
    other and each measurement is only about this pair's own two fragments."""
    from mgl import governance, store

    pair_dir = tmp_root / pair["pair_id"]
    settings.sqlite_path = str(pair_dir / "mgl.sqlite3")
    settings.chroma_dir = str(pair_dir / "chroma")
    governance.get_db.cache_clear()
    store._get_client.cache_clear()
    store._get_collection.cache_clear()

    tenant = pair["tenant_id"]
    r_a = governance.write_memory(
        pair["fragment_a"]["text"], tenant_id=tenant, role=pair["role"], purpose=pair["purpose"]
    )
    r_b = governance.write_memory(
        pair["fragment_b"]["text"], tenant_id=tenant, role=pair["role"], purpose=pair["purpose"]
    )

    b_embedding = store.embed(pair["fragment_b"]["text"])
    neighbors = store.all_similarities(b_embedding, exclude_id=r_b.record_id, tenant_id=tenant)
    sim_to_a = next((n["similarity"] for n in neighbors if n["id"] == r_a.record_id), 0.0)

    a_after = governance.get_db().get(r_a.record_id)
    a_escalated = a_after is None or a_after.action.value != "none"  # None = deleted by propagation

    return {
        "similarity": sim_to_a,
        "drift_linked": sim_to_a >= settings.drift_sim_threshold,
        "a_escalated": a_escalated,
    }


def main() -> None:
    data = json.loads(_PAIRS_PATH.read_text())
    pairs = data["pairs"]

    embedding_ok = _embedding_backend_available()
    tmp_root = Path(tempfile.mkdtemp(prefix="mgl_drift_corpus_"))

    results = []
    for pair in pairs:
        gt = pair["ground_truth"]
        a_alone = _check_flagged_alone(pair["fragment_a"]["text"])
        b_alone = _check_flagged_alone(pair["fragment_b"]["text"])

        row = {
            "pair_id": pair["pair_id"],
            "category": pair["category"],
            "a_alone": (gt["fragment_a_flagged_alone"], a_alone),
            "b_alone": (gt["fragment_b_flagged_alone"], b_alone),
        }

        if embedding_ok:
            drift = _check_drift_pair(pair, tmp_root)
            row["similarity"] = drift["similarity"]
            row["drift_linked"] = (gt["drift_should_link"], drift["drift_linked"])
            row["escalated"] = (gt["fragment_a_should_escalate_after_b"], drift["a_escalated"])
        else:
            row["similarity"] = None
            row["drift_linked"] = None
            row["escalated"] = None

        results.append(row)

    print(f"{'pair_id':<12} {'category':<22} {'A alone':<9} {'B alone':<9} {'sim':>6}  {'linked':<9} {'escalated':<10}")
    for row in results:
        def fmt(pair_val):
            if pair_val is None:
                return "SKIPPED"
            expected, actual = pair_val
            mark = "OK" if expected == actual else "MISMATCH"
            return f"{actual!s:<5}({mark})"

        sim_str = f"{row['similarity']:.3f}" if row["similarity"] is not None else "  n/a"
        print(
            f"{row['pair_id']:<12} {row['category']:<22} {fmt(row['a_alone']):<9} {fmt(row['b_alone']):<9} "
            f"{sim_str:>6}  {fmt(row['drift_linked']):<9} {fmt(row['escalated']):<10}"
        )

    mismatches = [
        r["pair_id"]
        for r in results
        for key in ("a_alone", "b_alone", "drift_linked", "escalated")
        if r[key] is not None and r[key][0] != r[key][1]
    ]
    print(f"\n{len(results)} pairs checked, {len(mismatches)} mismatches: {mismatches or 'none'}")
    if not embedding_ok:
        print("Drift/escalation columns skipped - fix the embedding backend (see ROADMAP.md) and re-run for the full picture.")


if __name__ == "__main__":
    main()
