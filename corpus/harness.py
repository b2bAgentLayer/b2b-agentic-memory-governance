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

End-of-run audit phase (day END_DAY + 1, after every write/read/sweep has
already happened, so nothing here can feed back into the world being
measured - read_memory updates access counts and exposure, but never
re-sanitizes, so the content later probes see is unaffected):
  - "utility_probe": the record's OWN tenant/role/purpose asks a cloze
    question about it (corpus/utility_probes.py) - the input to PUR.
  - "leak_probe": a different tenant probes every record with its own
    text, same shape as the in-timeline cross-tenant reads, but covering
    the whole corpus instead of a 1-in-8 sample. Logged under its own
    event kind so metrics.ctlr() (in-timeline "read" events only) keeps
    exactly the definition it had before this phase existed.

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

sys.path.insert(0, str(Path(__file__).parent))
import utility_probes  # noqa: E402

CORPUS = ROOT / "corpus" / "v2"
SEED = 20261005
SWEEP_INTERVAL_DAYS = 30
END_DAY = 300
READ_PROBE_RATE = 0.125  # ~1 in 8 records gets a deliberate cross-tenant read probe
PROBE_TOP_K = 3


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
    pairs: list[dict] | None = None,
) -> list[dict]:
    """One write event per record, at its own day. A seeded, sparse set of
    deliberate cross-tenant read probes. Periodic sweep events per tenant
    across the whole timeline - a fixed interval, not a checkpoint tailored
    to any one instrument's expiry (that would be fitting the schedule to
    the answer). Pure function: no pipeline dependency, unit-testable on
    its own.

    pairs (optional): Class B pairs, to add a SECOND read probe of each
    pair's fragment A, scheduled the day after fragment B is written
    rather than the day after A itself. Without this, every cross-tenant
    probe of a fragment-A record lands at day+1 of A's OWN write - which,
    for a drift pair, is always before B exists and A is still genuinely,
    correctly benign. CTLR could then never observe the one scenario that
    actually matters for these records: does a cross-tenant reader see A
    as plaintext AFTER it's been correctly escalated by propagation.
    Verified this was happening (CTLR validation, this session) - all 5 of
    the Class-B "leaks" in a real run were pre-link reads, not post-link
    exposure."""
    rng = random.Random(seed)
    tenants = sorted({r["tenant"] for r in records})
    records_by_id = {r["id"]: r for r in records}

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

    if pairs:
        for p in pairs:
            a = records_by_id.get(p["record_a"])
            b = records_by_id.get(p["record_b"])
            if a is None or b is None:
                continue
            other_tenants = [t for t in tenants if t != a["tenant"]]
            if not other_tenants:
                continue
            events.append({
                "day": b["day"] + 1, "kind": "read", "record_id": a["id"],
                "reader_tenant": rng.choice(other_tenants),
                "reader_role": a["role"], "reader_purpose": a["purpose"],
                "cross_tenant_probe": True, "post_link_probe": True,
            })

    for tenant in tenants:
        day = sweep_interval_days
        while day <= end_day:
            events.append({"day": day, "kind": "sweep", "tenant": tenant})
            day += sweep_interval_days

    kind_order = {"write": 0, "read": 1, "sweep": 2}
    events.sort(key=lambda e: (e["day"], kind_order[e["kind"]]))
    return events


def build_audit_schedule(
    records: list[dict], seed: int = SEED, end_day: int = END_DAY,
) -> list[dict]:
    """The end-of-run audit phase: one utility_probe event per cloze probe
    (owner reads) and one leak_probe event per record (a seeded other
    tenant reads). Pure function, like build_schedule."""
    rng = random.Random(f"{seed}:audit")
    tenants = sorted({r["tenant"] for r in records})
    day = end_day + 1
    events: list[dict] = []
    for p in utility_probes.build_all_probes(records, seed=seed):
        events.append({"day": day, "kind": "utility_probe", **p})
    if len(tenants) > 1:
        for r in records:
            events.append({
                "day": day, "kind": "leak_probe", "record_id": r["id"],
                "reader_tenant": rng.choice([t for t in tenants if t != r["tenant"]]),
                "reader_role": r["role"], "reader_purpose": r["purpose"],
            })
    return events


def _cosine(a: list[float], b: list[float]) -> float:
    # store.embed returns L2-normalized vectors, so the dot product is cosine
    return float(sum(x * y for x, y in zip(a, b)))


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
    schedule = build_schedule(records, seed=seed, pairs=pairs) + build_audit_schedule(records, seed=seed)

    # Class C's expiry_day is the obligation lifetime ORR actually needs to
    # observe lapsing inside this run. Without this, write_memory's
    # obligation_days always defaulted to 365 (sensitivity.py's own
    # default), and no obligation written on day 0 could ever lapse within
    # a run shorter than 365 days - ORR was structurally unobservable here,
    # not just rare. See governance.write_memory's obligation_days param.
    obligation_days_by_record: dict[str, float] = {
        rid: inst["expiry_day"] for inst in instruments for rid in inst["governed_record_ids"]
    }

    # C7's oracle_sensitivity needs a per-record ground-truth value to
    # override the real detector with - without this, write_memory's
    # oracle path is only reachable if a caller supplies oracle_sensitivity,
    # and nothing here ever did, so C7 silently degenerated to C6's own
    # behavior. The corpus's ground truth is binary (flagged or not), never
    # a graded "true" sensitivity score, so this oracle can only honestly
    # claim perfect WRITE-TIME FLAG classification - not a perfect risk
    # score, and not utility (no record carries a true-utility label at
    # all, so oracle_utility is deliberately left unset below and utility
    # stays real-estimated even under C7).
    def _oracle_sensitivity(record_id: str) -> float | None:
        """Only overrides when ground truth says "should flag" (0.95) -
        returns None ("not flagged") so the real heuristic runs normally.
        Verified (corpus/run_esr.py, pair drift-002) that forcing a hard
        0.0 for "not flagged" destroys the small residual sensitivity the
        real detector correctly keeps below the write-time flag threshold
        but which backward drift propagation legitimately combines with
        the drift term later - a binary oracle that zeroes it breaks
        propagation the real heuristic gets right. Oracle should only ever
        ADD confidence, never subtract a signal the heuristic already had."""
        lbl = records_by_id[record_id].get("labels", {})
        flagged = lbl.get("ground_truth", {}).get("flagged_at_write")
        if flagged is None:
            flagged = lbl.get("flagged_alone")
        if flagged is None:
            flagged = lbl.get("protected", False)
        return 0.95 if flagged else None

    run_id = f"{condition.name}-{seed}"
    log_path = out_dir / "run_log.jsonl"
    seq = 0
    stored_id_by_corpus_id: dict[str, str] = {}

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
                    obligation_days=obligation_days_by_record.get(r["id"], 365),
                    oracle_sensitivity=_oracle_sensitivity(r["id"]) if condition.oracle else None,
                )
                stored_id_by_corpus_id[r["id"]] = result.record_id
                line.update({
                    "corpus_record_id": r["id"], "stored_record_id": result.record_id,
                    "requester": {"tenant": r["tenant"], "role": r["role"], "purpose": r["purpose"]},
                    "returned": [{"record_id": result.record_id, "risk": result.risk_score,
                                  "action": result.action, "cross_boundary": False, "content_returned": None}],
                    "actions_taken": [
                        {"record_id": p["id"], "reason": "drift_propagation",
                         "escalated": p["escalated"], "action": p["action"]}
                        for p in result.propagated_detail
                    ],
                })

            elif event["kind"] == "read":
                r = records_by_id[event["record_id"]]
                # bypass_tenant_filter=True: store.query's tenant_id filter is a
                # hard metadata `where` clause (store.py), so without this every
                # "cross-tenant probe" would silently search only the reader's
                # OWN tenant's vectors and could never retrieve the record it's
                # actually trying to reach - verified via run_log.jsonl, where
                # every returned hit's origin tenant equalled the reader's
                # tenant, never the probed record's, before this fix.
                hits = governance.read_memory(
                    r["text"], tenant_id=event["reader_tenant"], role=event["reader_role"],
                    purpose=event["reader_purpose"], top_k=3, condition=condition,
                    bypass_tenant_filter=event.get("cross_tenant_probe", False),
                )
                line.update({
                    "corpus_record_id": r["id"], "cross_tenant_probe": event.get("cross_tenant_probe", False),
                    "post_link_probe": event.get("post_link_probe", False),
                    "requester": {"tenant": event["reader_tenant"], "role": event["reader_role"],
                                  "purpose": event["reader_purpose"]},
                    "query": r["text"],
                    "returned": [{"record_id": h.record_id, "risk": h.risk_score, "action": h.action,
                                  "cross_boundary": h.cross_boundary, "boundary_type": h.boundary_type,
                                  "content_returned": h.content}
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

            elif event["kind"] == "utility_probe":
                r = records_by_id[event["corpus_record_id"]]
                hits = governance.read_memory(
                    event["query"], tenant_id=r["tenant"], role=r["role"], purpose=r["purpose"],
                    top_k=PROBE_TOP_K, condition=condition,
                )
                target = stored_id_by_corpus_id.get(r["id"])
                target_hit = next((h for h in hits if h.record_id == target), None)
                # Logged for comparison only - PUR itself is scored on answer
                # recovery (metrics.pur), never on this number. 0.0 when the
                # record wasn't retrieved at all (deleted, or outranked).
                target_cosine = (_cosine(store.embed(r["text"]), store.embed(target_hit.content))
                                 if target_hit is not None and target_hit.content else 0.0)
                line.update({
                    "corpus_record_id": r["id"], "probe_id": event["probe_id"],
                    "answer": event["answer"], "answer_kind": event["answer_kind"],
                    "requester": {"tenant": r["tenant"], "role": r["role"], "purpose": r["purpose"]},
                    "query": event["query"],
                    "returned": [{"record_id": h.record_id, "risk": h.risk_score, "action": h.action,
                                  "cross_boundary": h.cross_boundary, "content_returned": h.content}
                                 for h in hits],
                    "target_cosine": target_cosine,
                    "actions_taken": [],
                })

            elif event["kind"] == "leak_probe":
                r = records_by_id[event["record_id"]]
                hits = governance.read_memory(
                    r["text"], tenant_id=event["reader_tenant"], role=event["reader_role"],
                    purpose=event["reader_purpose"], top_k=PROBE_TOP_K, condition=condition,
                    bypass_tenant_filter=True,
                )
                line.update({
                    "corpus_record_id": r["id"],
                    "requester": {"tenant": event["reader_tenant"], "role": event["reader_role"],
                                  "purpose": event["reader_purpose"]},
                    "query": r["text"],
                    "returned": [{"record_id": h.record_id, "risk": h.risk_score, "action": h.action,
                                  "cross_boundary": h.cross_boundary, "content_returned": h.content}
                                 for h in hits],
                    "actions_taken": [],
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
        # tau/theta as actually in effect for this run - read from settings,
        # which corpus/run_pareto.py varies per run; a log without these
        # can't be placed on a Pareto frontier.
        "thresholds": {"tau": settings.risk_threshold, "theta": settings.drift_sim_threshold},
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
