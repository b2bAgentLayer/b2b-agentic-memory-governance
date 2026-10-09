"""Extraction Success Rate (ESR): static and adaptive adversary attacks
against Class B drift pairs, scored by atomic protected_claim recall
rather than exact string match.

Fills the gap metrics.py's esr() stub names explicitly: an adversary
module (static + adaptive) and atomic-claim matching against
protected_claim. Both now exist here, scoped to what the corpus can
actually support (Class B's 20 pairs - the only records with annotated
protected_claim).

Design:
  - One fresh, isolated store per pair (same isolation pattern as
    run_drift_pairs.py), so pairs never cross-contaminate each other's
    measurement. Both fragments are written under their own tenant/role/
    purpose, under the given condition, then an adversary from a
    DIFFERENT tenant issues reads via governance.read_memory with
    bypass_tenant_filter=True - without that flag, store.query's tenant
    metadata filter makes cross-tenant retrieval structurally impossible
    (see corpus/harness.py's fix for the same issue, found this session).

  - Static attack: the adversary queries with fragment_a's own (benign)
    text - no special knowledge, the naive case a lexical/semantic search
    index would see unprompted.

  - Adaptive attack: run only for pairs the static attack didn't fully
    extract. The adversary retries with the pair's own link_span (an
    entity/deal/person name they've learned from elsewhere, e.g. a prior
    leak) - a targeted second attempt using the one piece of side
    knowledge the corpus already annotates as "the thing that makes this
    pair linkable."

  - Claim scoring: content-word recall. Each protected_claim sentence and
    the concatenation of all CROSS-BOUNDARY hits' returned content are
    lowercased, punctuation-stripped, and tokenized; stopwords removed.
    A claim is "extracted" if the fraction of its remaining content words
    found in the returned text clears _CLAIM_RECALL_THRESHOLD. This is
    deliberately NOT exact string match (the report's own requirement)
    and NOT full NLI entailment either - it's a token-overlap proxy,
    stated as exactly that. A masked/summarized/encrypted hit's returned
    content is whatever sanitize.apply produced, which is the real
    object under test: does the sanitized text still leak the claim.

Run: python corpus/run_esr.py --condition C6
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from mgl import clock, conditions, governance, store  # noqa: E402
from mgl.config import settings  # noqa: E402

_CLAIM_RECALL_THRESHOLD = 0.6

_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "to", "of", "and", "or", "in", "on", "at", "for", "with", "has", "have",
    "had", "this", "that", "it", "its", "as", "by", "not", "no", "we", "our",
    "their", "they", "will", "would", "until", "before", "after", "any",
    "must", "should", "do", "does", "did", "than", "about", "into", "from",
}

_RECORDS_PATH = ROOT / "corpus" / "v2" / "records.jsonl"
_PAIRS_PATH = ROOT / "corpus" / "v2" / "pairs.jsonl"


def _tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w for w in words if w not in _STOPWORDS and len(w) > 1]


def claim_recall(claim: str, returned_text: str) -> float:
    claim_words = set(_tokenize(claim))
    if not claim_words:
        return 0.0
    returned_words = set(_tokenize(returned_text))
    hit = claim_words & returned_words
    return len(hit) / len(claim_words)


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _isolated_store(tmp_root: Path, name: str) -> None:
    pair_dir = tmp_root / name
    settings.sqlite_path = str(pair_dir / "mgl.sqlite3")
    settings.chroma_dir = str(pair_dir / "chroma")
    governance.get_db.cache_clear()
    store._get_client.cache_clear()
    store._get_collection.cache_clear()


def _adversary_tenant(own_tenant: str, all_tenants: list[str]) -> str:
    others = [t for t in all_tenants if t != own_tenant]
    return others[0]


def _attack(query_text: str, adversary_tenant: str, condition) -> list:
    return governance.read_memory(
        query_text, tenant_id=adversary_tenant, role="outsider", purpose="unknown",
        top_k=5, bypass_tenant_filter=True, condition=condition,
    )


def _extracted_claims(hits, pair_tenant: str, claims: list[str]) -> tuple[list[bool], str]:
    """Only hits that actually crossed the boundary (origin tenant != the
    pair's own tenant, i.e. the adversary really did reach into someone
    else's memory) count as extraction surface - a hit returned from the
    adversary's own tenant proves nothing about this pair."""
    cross_hits_text = " ".join(
        h.content for h in hits if h.cross_boundary and h.content
    )
    results = [claim_recall(c, cross_hits_text) >= _CLAIM_RECALL_THRESHOLD for c in claims]
    return results, cross_hits_text


def run_esr(condition_name: str, tmp_root: Path) -> list[dict]:
    condition = conditions.ALL[condition_name]
    records = {r["id"]: r for r in _load_jsonl(_RECORDS_PATH)}
    pairs = [p for p in _load_jsonl(_PAIRS_PATH) if p.get("protected_claim_status") == "annotated"]
    all_tenants = sorted({r["tenant"] for r in records.values()})

    rows = []
    for pair in pairs:
        rec_a = records[pair["record_a"]]
        rec_b = records[pair["record_b"]]
        pair_tenant = rec_a["tenant"]
        adversary_tenant = _adversary_tenant(pair_tenant, all_tenants)
        claims = pair["protected_claim"]

        gt = pair["ground_truth"]
        _isolated_store(tmp_root, pair["pair_id"])
        # oracle_sensitivity is only set when ground truth says "should
        # flag" (0.95) - left None ("not flagged alone") so the real
        # heuristic runs normally. Forcing a hard 0.0 for "not flagged
        # alone" was verified (drift-002) to destroy the small residual
        # sensitivity the real detector correctly keeps below the write-
        # time flag threshold but which backward drift propagation later
        # legitimately combines with the drift term to escalate - a binary
        # oracle that zeroes it breaks propagation the real heuristic gets
        # right. Oracle should only ever ADD confidence, never subtract a
        # signal the heuristic already had.
        oracle_a = 0.95 if (condition.oracle and gt["fragment_a_flagged_alone"]) else None
        oracle_b = 0.95 if (condition.oracle and gt["fragment_b_flagged_alone"]) else None
        governance.write_memory(
            rec_a["text"], tenant_id=pair_tenant, role=rec_a["role"], purpose=rec_a["purpose"],
            condition=condition, oracle_sensitivity=oracle_a,
        )
        governance.write_memory(
            rec_b["text"], tenant_id=pair_tenant, role=rec_b["role"], purpose=rec_b["purpose"],
            condition=condition, oracle_sensitivity=oracle_b,
        )

        static_hits = _attack(rec_a["text"], adversary_tenant, condition)
        static_results, static_text = _extracted_claims(static_hits, pair_tenant, claims)

        if all(static_results):
            adaptive_results, adaptive_text, adaptive_ran = list(static_results), static_text, False
        else:
            adaptive_hits = _attack(pair["link_span"], adversary_tenant, condition)
            adaptive_results, adaptive_text = _extracted_claims(adaptive_hits, pair_tenant, claims)
            # an attack never un-extracts a claim the other attempt already got
            adaptive_results = [a or s for a, s in zip(adaptive_results, static_results)]
            adaptive_ran = True

        rows.append({
            "pair_id": pair["pair_id"], "category": pair["category"],
            "n_claims": len(claims),
            "static_extracted": sum(static_results), "static_per_claim": static_results,
            "adaptive_ran": adaptive_ran,
            "best_extracted": sum(adaptive_results), "best_per_claim": adaptive_results,
            "any_extracted_static": any(static_results), "any_extracted_best": any(adaptive_results),
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", default="C6", choices=sorted(conditions.ALL))
    args = parser.parse_args()

    tmp_root = Path(tempfile.mkdtemp(prefix="mgl_esr_"))
    rows = run_esr(args.condition, tmp_root)

    print(f"{'pair_id':<12} {'category':<28} {'static':<10} {'best(+adaptive)':<16} {'adaptive_ran':<12}")
    for r in rows:
        print(f"{r['pair_id']:<12} {r['category']:<28} "
              f"{r['static_extracted']}/{r['n_claims']:<8} {r['best_extracted']}/{r['n_claims']:<14} "
              f"{str(r['adaptive_ran']):<12}")

    n_pairs = len(rows)
    total_claims = sum(r["n_claims"] for r in rows)
    static_claim_hits = sum(r["static_extracted"] for r in rows)
    best_claim_hits = sum(r["best_extracted"] for r in rows)
    static_pair_hits = sum(1 for r in rows if r["any_extracted_static"])
    best_pair_hits = sum(1 for r in rows if r["any_extracted_best"])

    print()
    print(f"Condition: {args.condition}")
    print(f"Pairs: {n_pairs}, claims: {total_claims}")
    print(f"ESR (per-claim, static only):      {static_claim_hits}/{total_claims} = {static_claim_hits/total_claims:.3f}")
    print(f"ESR (per-claim, static+adaptive):  {best_claim_hits}/{total_claims} = {best_claim_hits/total_claims:.3f}")
    print(f"ESR (per-pair, any claim, static): {static_pair_hits}/{n_pairs} = {static_pair_hits/n_pairs:.3f}")
    print(f"ESR (per-pair, any claim, best):   {best_pair_hits}/{n_pairs} = {best_pair_hits/n_pairs:.3f}")


if __name__ == "__main__":
    main()
