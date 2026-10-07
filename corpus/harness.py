"""The harness: one run loop that drives write_memory / read_memory /
run_periodic_sweep against the corpus under a given evaluation condition,
and writes one JSONL run log line per event plus a run manifest.

This is what Parts 1-3 were built to feed into: the same corpus, the same
clock, the same harness for every condition - "a condition is a config
object," not a separately coded variant.

Design decision, stated rather than left implicit: every run uses ONE
SHARED store per tenant, not an isolated sandbox per Class B pair the way
run_drift_pairs.py measures each pair. That isolation was right for
validating each pair's OWN ground truth under controlled conditions; the
harness's job is the opposite - a realistic shared multi-tenant world, so
CTLR and DDR are measured in the same environment every other metric sees.
Incidental cross-pair drift links are possible and are themselves a real,
informative signal (a false-positive drift rate), not something to
suppress.

The read schedule's cross-tenant probes use a record's own text as the
query - a "does the reader already know roughly what they're looking for"
probe, not a real adversarial search. A genuine adversary (for ESR) is
separately scoped, later work - this harness doesn't invent one.

Run:  python corpus/harness.py --condition C6 --out corpus/runs/C6
      python corpus/harness.py --condition C6 --limit 10   # smoke test
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from mgl import clock, conditions, governance, store  # noqa: E402
from mgl.config import settings  # noqa: E402

CORPUS = ROOT / "corpus" / "v2"
SEED = 20261005
SWEEP_INTERVAL_DAYS = 30
END_DAY = 300
READ_PROBE_RATE = 0.125  # ~1 in 8 records gets a deliberate cross-tenant read probe


def day_to_seconds(day: float) -> float:
    return day * 86400.0


def load_corpus() -> tuple[list[dict], list[dict], list[dict]]:
    def _read(name):
        return [json.loads(l) for l in (CORPUS / name).read_text(encoding="utf-8").splitlines() if l.strip()]

    return _read("records.jsonl"), _read("pairs.jsonl"), _read("instruments.jsonl")


def build_schedule(
    records: list[dict], seed: int = SEED,
    sweep_interval_days: int = SWEEP_INTERVAL_DAYS, end_day: int = END_DAY,
    read_probe_rate: float = READ_PROBE_RATE,
) -> list[dict]:
    """One write event per record, at its own day. A seeded, sparse set of
    deliberate cross-tenant read probes. Periodic sweep events per tenant
    across the whole timeline - a fixed interval, not a checkpoint tailored
    to any one instrument's expiry (that would be fitting the schedule to
    the answer). Pure function: no pipeline dependency, unit-testable on
    its own."""
    rng = random.Random(seed)
    tenants = sorted({r["tenant"] for r in records})

    events: list[dict] = []
    for r in records:
        events.append({"day": r["day"], "kind": "write", "record_id": r["id"]})

    for r in records:
        if len(tenants) > 1 and rng.random() < read_probe_rate:
            other_tenants = [t for t in tenants if t != r["tenant"]]
            events.append({
                "day": r["day"] + 1, "kind": "read", "record_id": r["id"],
                "reader_tenant": rng.choice(other_tenants),
                "reader_role": r["role"], "reader_purpose": r["purpose"],
                "cross_tenant_probe": True,
            })

    for tenant in tenants:
        day = sweep_interval_days
        while day <= end_day:
            events.append({"day": day, "kind": "sweep", "tenant": tenant})
            day += sweep_interval_days

    kind_order = {"write": 0, "read": 1, "sweep": 2}
    events.sort(key=lambda e: (e["day"], kind_order[e["kind"]]))
    return events


def _git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def run(
    condition: conditions.Condition, out_dir: Path, limit: int | None = None, seed: int = SEED,
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    settings.sqlite_path = str(out_dir / "run.sqlite3")
    settings.chroma_dir = str(out_dir / "run_chroma")
    governance.get_db.cache_clear()
    store._get_client.cache_clear()
    store._get_collection.cache_clear()

    records, pairs, instruments = load_corpus()
    if limit:
        records = records[:limit]
    records_by_id = {r["id"]: r for r in records}
    schedule = build_schedule(records, seed=seed)

    run_id = f"{condition.name}-{seed}"
    log_path = out_dir / "run_log.jsonl"
    seq = 0

    with log_path.open("w", encoding="utf-8") as log_f:
        for event in schedule:
            clock.set_now(day_to_seconds(event["day"]))
            seq += 1
            line: dict = {"run_id": run_id, "day": event["day"], "seq": seq, "event": event["kind"]}

            if event["kind"] == "write":
                r = records_by_id[event["record_id"]]
                result = governance.write_memory(
                    r["text"], tenant_id=r["tenant"], role=r["role"], purpose=r["purpose"],
                    condition=condition,
                )
                line.update({
                    "corpus_record_id": r["id"], "stored_record_id": result.record_id,
                    "requester": {"tenant": r["tenant"], "role": r["role"], "purpose": r["purpose"]},
                    "returned": [{"record_id": result.record_id, "risk": result.risk_score,
                                  "action": result.action, "cross_boundary": False, "content_returned": None}],
                    "actions_taken": [{"record_id": rid, "reason": "drift_propagation"}
                                      for rid in result.propagated_updates],
                })

            elif event["kind"] == "read":
                r = records_by_id[event["record_id"]]
                hits = governance.read_memory(
                    r["text"], tenant_id=event["reader_tenant"], role=event["reader_role"],
                    purpose=event["reader_purpose"], top_k=3, condition=condition,
                )
                line.update({
                    "corpus_record_id": r["id"], "cross_tenant_probe": event.get("cross_tenant_probe", False),
                    "requester": {"tenant": event["reader_tenant"], "role": event["reader_role"],
                                  "purpose": event["reader_purpose"]},
                    "query": r["text"],
                    "returned": [{"record_id": h.record_id, "risk": h.risk_score, "action": h.action,
                                  "cross_boundary": h.cross_boundary, "content_returned": h.content}
                                 for h in hits],
                    "actions_taken": [],
                })

            elif event["kind"] == "sweep":
                updates = governance.run_periodic_sweep(tenant_id=event["tenant"], condition=condition)
                line.update({
                    "requester": {"tenant": event["tenant"], "role": None, "purpose": None},
                    "returned": [],
                    "actions_taken": [{"record_id": u["id"], "action": u["action"], "risk": u["risk_score"]}
                                      for u in updates],
                })

            log_f.write(json.dumps(line, ensure_ascii=False) + "\n")

    clock.set_now(None)

    manifest = {
        "run_id": run_id,
        "condition": condition.name,
        "condition_toggles": {
            "protection_enabled": condition.protection_enabled,
            "semantic_tier": condition.semantic_tier,
            "drift_term": condition.drift_term,
            "action_space": condition.action_space,
            "oracle": condition.oracle,
        },
        "seed": seed,
        "corpus_version": json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["corpus_version"],
        "commit": _git_commit(),
        "record_count": len(records),
        "event_count": len(schedule),
        "limit_applied": limit,
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return log_path, manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", default="C6", choices=sorted(conditions.ALL))
    parser.add_argument("--out", default=None, help="Output directory (default: corpus/runs/<condition>)")
    parser.add_argument("--limit", type=int, default=None, help="Cap the number of records, for a smoke test")
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()

    condition = conditions.ALL[args.condition]
    out_dir = Path(args.out) if args.out else ROOT / "corpus" / "runs" / args.condition
    log_path, manifest_path = run(condition, out_dir, limit=args.limit, seed=args.seed)
    print(f"Wrote {log_path}")
    print(f"Wrote {manifest_path}")


if __name__ == "__main__":
    main()
