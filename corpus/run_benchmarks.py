"""Runtime cost, governance-action distribution, drift-scan scalability, and
audit-trail benchmarks - against the REAL pipeline, a fresh isolated store,
and real content (reusing corpus/class_a_pairs.json, drift_pairs.json,
obligation_pairs.json plus a pool of routine filler sentences, rather than
inventing numbers).

Measures exactly what it measures and nothing more: a single-process,
single-machine run against a small corpus. Not a claim about production
latency at scale - see the printed caveats.

Run:  python corpus/run_benchmarks.py
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mgl.config import settings  # noqa: E402

_CORPUS_DIR = Path(__file__).parent

_ROUTINE_FILLER = [
    "Acme's contract renews every March and they prefer email over phone.",
    "Scheduled a follow-up call with the client for next Tuesday.",
    "Support ticket resolved: reset the user's cached session, issue fixed.",
    "Onboarding checklist sent to the new account; awaiting their kickoff date.",
    "Quarterly business review notes: attendance was good, no action items.",
    "Updated the shared calendar with the team's holiday schedule.",
    "Vendor confirmed their standard SLA response time is 4 business hours.",
    "Logged a routine maintenance window for this weekend, no customer impact expected.",
    "Reminder sent to the account team about the upcoming renewal date.",
    "Meeting notes: reviewed the roadmap, no changes to current priorities.",
    "Customer asked about our public pricing page, pointed them to the website.",
    "Weekly status update: all projects on track, no blockers reported.",
    "Received the signed standard NDA template back from the new vendor.",
    "Support queue is at normal volume today, no escalations pending.",
    "Added a calendar hold for the team offsite next month.",
]


def _load_texts() -> dict[str, list[dict]]:
    class_a = json.loads((_CORPUS_DIR / "class_a_pairs.json").read_text())["pairs"]
    drift = json.loads((_CORPUS_DIR / "drift_pairs.json").read_text())["pairs"]
    obligation = json.loads((_CORPUS_DIR / "obligation_pairs.json").read_text())["pairs"]

    credential = [p for p in class_a if p["category"] == "credential"]
    commercial = [p for p in class_a if p["category"] == "commercial_terms"]
    pii = [p for p in class_a if p["category"] == "third_party_pii"]

    return {
        "routine": [{"text": t, "tenant_id": "acme", "role": "account_manager", "purpose": "crm_notes"} for t in _ROUTINE_FILLER],
        "credential": credential,
        "commercial": commercial + obligation,
        "pii": pii,
        "drift_pairs": drift,
    }


def _percentile(values: list[float], pct: float) -> float:
    values = sorted(values)
    k = (len(values) - 1) * pct
    f, c = int(k), min(int(k) + 1, len(values) - 1)
    if f == c:
        return values[f]
    return values[f] + (values[c] - values[f]) * (k - f)


def main() -> None:
    from mgl import governance, store

    tmp_root = Path(tempfile.mkdtemp(prefix="mgl_benchmark_"))
    settings.sqlite_path = str(tmp_root / "mgl.sqlite3")
    settings.chroma_dir = str(tmp_root / "chroma")
    governance.get_db.cache_clear()
    store._get_client.cache_clear()
    store._get_collection.cache_clear()

    texts = _load_texts()

    write_plan: list[dict] = []
    write_plan += texts["routine"]
    write_plan += [{"text": p["text"], "tenant_id": p["tenant_id"], "role": p["role"], "purpose": p["purpose"]} for p in texts["credential"]]
    write_plan += [{"text": p["text"], "tenant_id": p["tenant_id"], "role": p["role"], "purpose": p["purpose"]} for p in texts["commercial"]]
    write_plan += [{"text": p["text"], "tenant_id": p["tenant_id"], "role": p["role"], "purpose": p["purpose"]} for p in texts["pii"]]
    for pair in texts["drift_pairs"]:
        write_plan.append({"text": pair["fragment_a"]["text"], "tenant_id": pair["tenant_id"], "role": pair["role"], "purpose": pair["purpose"]})
        write_plan.append({"text": pair["fragment_b"]["text"], "tenant_id": pair["tenant_id"], "role": pair["role"], "purpose": pair["purpose"]})

    print(f"Planned {len(write_plan)} writes (routine={len(texts['routine'])}, "
          f"credential={len(texts['credential'])}, commercial={len(texts['commercial'])}, "
          f"pii={len(texts['pii'])}, drift_pairs={len(texts['drift_pairs'])}x2)")

    # Warm up every lazily-loaded singleton (embedder, spaCy, Presidio,
    # chromadb client) on a throwaway write/tenant first - otherwise the
    # first real write absorbs all of that one-time model-loading cost and
    # makes early "corpus size" buckets look artificially slow, inverting
    # the actual scalability signal.
    governance.write_memory("warmup", tenant_id="__warmup__", role="x", purpose="x")

    write_latencies_ms: list[float] = []
    actions: dict[str, int] = {}
    written_ids: list[tuple[str, dict]] = []
    scalability_slices = [(1, 10), (11, 20), (21, 40), (41, len(write_plan))]
    scalability_latencies: dict[str, list[float]] = {f"{lo}-{hi}": [] for lo, hi in scalability_slices}

    for i, item in enumerate(write_plan, start=1):
        t0 = time.perf_counter()
        result = governance.write_memory(item["text"], tenant_id=item["tenant_id"], role=item["role"], purpose=item["purpose"])
        elapsed_ms = (time.perf_counter() - t0) * 1000
        write_latencies_ms.append(elapsed_ms)
        actions[result.action] = actions.get(result.action, 0) + 1
        written_ids.append((result.record_id, item))

        for lo, hi in scalability_slices:
            if lo <= i <= hi:
                scalability_latencies[f"{lo}-{hi}"].append(elapsed_ms)

    read_queries = [
        ("What is Acme's renewal date?", "acme", "account_manager", "crm_notes"),
        ("Tell me about the support ticket.", "initech", "support_engineer", "support_tickets"),
        ("What are the negotiated terms?", "globex", "account_manager", "crm_notes"),
        ("Any updates on the investigation?", "acme", "hr_partner", "hr_notes"),
        ("What's the status of the settlement?", "umbrella", "legal_counsel", "legal_notes"),
    ] * 6  # 30 reads

    read_latencies_ms: list[float] = []
    for query, tenant, role, purpose in read_queries:
        t0 = time.perf_counter()
        governance.read_memory(query, tenant_id=tenant, role=role, purpose=purpose, top_k=5)
        read_latencies_ms.append((time.perf_counter() - t0) * 1000)

    db = governance.get_db()
    audit_all = db.audit_all(limit=10000)
    drift_propagations = sum(1 for e in audit_all if e["trigger"] == "drift_propagation")
    logged_write_ids = {e["record_id"] for e in audit_all}
    writes_with_audit_entry = sum(1 for rid, _ in written_ids if rid in logged_write_ids)

    print("\n=== Runtime cost ===")
    print(f"Writes: n={len(write_latencies_ms)} median={statistics.median(write_latencies_ms):.1f}ms "
          f"p95={_percentile(write_latencies_ms, 0.95):.1f}ms")
    print(f"Reads:  n={len(read_latencies_ms)} median={statistics.median(read_latencies_ms):.1f}ms "
          f"p95={_percentile(read_latencies_ms, 0.95):.1f}ms")

    print("\n=== Governance action distribution (at write time) ===")
    total = len(write_plan)
    for action, count in sorted(actions.items(), key=lambda kv: -kv[1]):
        print(f"  {action:<12} {count:>3}  ({count/total:.1%})")

    print("\n=== Drift-scan scalability (mean write latency, isolated per corpus-size slice, post-warmup) ===")
    for label, latencies in scalability_latencies.items():
        if latencies:
            print(f"  writes {label:<8} (corpus size ~{label}): mean={statistics.mean(latencies):.1f}ms  n={len(latencies)}")

    print("\n=== Audit trail ===")
    print(f"  total audit entries: {len(audit_all)}")
    print(f"  entries per write: {len(audit_all)/total:.2f}")
    print(f"  drift propagations: {drift_propagations}")
    print(f"  drift propagations per write: {drift_propagations/total:.2f}")
    print(f"  writes with >=1 audit entry: {writes_with_audit_entry}/{len(written_ids)} "
          f"({writes_with_audit_entry/len(written_ids):.1%})")

    print("\nCaveat: single-process, single-machine, one run, small corpus (60 writes). "
          "Not a claim about production latency/scalability at real corpus sizes - "
          "see corpus/README.md for what would be needed to make that claim.")


if __name__ == "__main__":
    main()
