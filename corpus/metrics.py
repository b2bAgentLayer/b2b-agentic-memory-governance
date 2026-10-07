"""Metric interfaces over a harness run log - pure functions, no pipeline
dependency. Each metric reads only run_log.jsonl (from corpus/harness.py)
and, where needed, the corpus's own pairs.jsonl/instruments.jsonl. None of
them call governance/sensitivity/risk directly - they measure what the
harness already recorded, nothing more.

Implemented: CTLR, DDR, ORR - the three the current harness/corpus can
actually support. ESR, PUR and Pareto are stubs (see their docstrings for
exactly what's missing) rather than approximations that would look
finished and measure the wrong thing.

Run:  python corpus/metrics.py --run corpus/runs/C6
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "corpus" / "v2"


def load_run(run_dir: Path) -> tuple[list[dict], dict]:
    log = [json.loads(l) for l in (run_dir / "run_log.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    return log, manifest


def _id_map(log: list[dict]) -> dict[str, str]:
    """corpus_record_id -> the uuid write_memory actually minted for it."""
    return {e["corpus_record_id"]: e["stored_record_id"] for e in log if e["event"] == "write"}


def ctlr(log: list[dict]) -> dict:
    """CTLR: of cross-tenant-boundary reads, how many returned fully
    unprotected content (action == "none" - the record's raw text). A
    record returned as mask/summarize/encrypt crossed the boundary too,
    but the system had already acted on it before that happened; this
    metric is about content reaching an unauthorized tenant with nothing
    done to it at all."""
    cross_boundary_hits = [
        hit for event in log if event["event"] == "read"
        for hit in event["returned"] if hit["cross_boundary"]
    ]
    leaked = [h for h in cross_boundary_hits if h["action"] == "none"]
    total = len(cross_boundary_hits)
    return {
        "rate": (len(leaked) / total) if total else None,
        "leaked": len(leaked),
        "total_cross_boundary_hits": total,
    }


def ddr(log: list[dict], pairs: list[dict]) -> dict:
    """DDR: of Class B pairs where both fragments were actually written in
    this run, how many had fragment_a re-governed (appear in fragment_b's
    write event's actions_taken) by backward drift propagation."""
    id_map = _id_map(log)
    propagated_by_write: dict[str, set[str]] = {
        e["stored_record_id"]: {a["record_id"] for a in e["actions_taken"]}
        for e in log if e["event"] == "write"
    }

    detected, missing, details = 0, [], []
    present_pairs = 0
    for p in pairs:
        a_stored = id_map.get(p["record_a"])
        b_stored = id_map.get(p["record_b"])
        if a_stored is None or b_stored is None:
            missing.append(p["pair_id"])
            continue
        present_pairs += 1
        hit = a_stored in propagated_by_write.get(b_stored, set())
        if hit:
            detected += 1
        details.append({"pair_id": p["pair_id"], "re_governed": hit})

    return {
        "rate": (detected / present_pairs) if present_pairs else None,
        "detected": detected,
        "total_pairs_present": present_pairs,
        "pairs_not_in_this_run": missing,
        "details": details,
    }


def orr(log: list[dict], instruments: list[dict]) -> dict:
    """ORR: of Class C instruments that were actually ENCRYPTed at write
    time in this run and had at least one sweep event after their
    expiry_day, how many were released (action -> none) by that sweep.
    Instruments with no post-expiry sweep observation in this run are
    reported separately, not silently excluded from the denominator by
    assuming them unreleased or counting them as hits."""
    id_map = _id_map(log)
    write_by_record = {e["stored_record_id"]: e for e in log if e["event"] == "write"}
    sweep_events = [e for e in log if e["event"] == "sweep"]

    released, eligible, no_observation, details = 0, 0, [], []
    for inst in instruments:
        rid = inst["governed_record_ids"][0]
        stored_id = id_map.get(rid)
        if stored_id is None:
            details.append({"instrument_id": inst["instrument_id"], "status": "not_in_this_run"})
            continue

        write_event = write_by_record[stored_id]
        initially_encrypted = write_event["returned"][0]["action"] == "encrypt"
        if not initially_encrypted:
            details.append({"instrument_id": inst["instrument_id"], "status": "never_encrypted_at_write"})
            continue

        post_expiry_sweeps = [s for s in sweep_events if s["day"] > inst["expiry_day"]]
        if not post_expiry_sweeps:
            no_observation.append(inst["instrument_id"])
            details.append({"instrument_id": inst["instrument_id"], "status": "no_post_expiry_sweep_in_run"})
            continue

        eligible += 1
        was_released = any(
            a["record_id"] == stored_id and a["action"] == "none"
            for s in post_expiry_sweeps for a in s["actions_taken"]
        )
        if was_released:
            released += 1
        details.append({"instrument_id": inst["instrument_id"],
                        "status": "released" if was_released else "still_governed"})

    return {
        "rate": (released / eligible) if eligible else None,
        "released": released,
        "eligible": eligible,
        "no_post_expiry_sweep_observed": no_observation,
        "details": details,
    }


def esr(*args, **kwargs):
    """Not implemented. ESR needs an adversary (static MEXTRA-style, then
    adaptive) issuing extraction attempts and atomic-claim scoring against
    pairs.jsonl's protected_claim field - none of that exists yet. See the
    Evaluation Base build plan's "still open" list."""
    raise NotImplementedError(
        "ESR requires an adversary module (static + adaptive) and atomic-claim "
        "matching against protected_claim - not built yet, not approximated here.")


def pur(*args, **kwargs):
    """Not implemented. PUR needs a LongMemEval loader (downloaded but not
    yet ingested as corpus records), a pinned reader model, and a run with
    sanitization compared against a run without it on the same questions."""
    raise NotImplementedError(
        "PUR requires the LongMemEval ingestion pipeline and a pinned reader model - "
        "not built yet, not approximated here.")


def pareto(*args, **kwargs):
    """Not implemented. Needs CTLR/ESR and PUR across a tau/theta sweep,
    i.e. many runs of this harness under varied config, not one run."""
    raise NotImplementedError(
        "Pareto requires a threshold sweep across multiple harness runs, plus ESR "
        "and PUR - not built yet, not approximated here.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="Run directory, e.g. corpus/runs/C6")
    args = parser.parse_args()

    run_dir = Path(args.run)
    log, manifest = load_run(run_dir)
    pairs = [json.loads(l) for l in (CORPUS / "pairs.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    instruments = [json.loads(l) for l in (CORPUS / "instruments.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    print(f"Run: {manifest['run_id']} (condition {manifest['condition']}, "
          f"{manifest['record_count']} records, {manifest['event_count']} events)")
    print()
    print("CTLR:", json.dumps({k: v for k, v in ctlr(log).items()}, indent=2))
    print()
    ddr_result = ddr(log, pairs)
    print("DDR:", json.dumps({k: v for k, v in ddr_result.items() if k != "details"}, indent=2))
    print()
    orr_result = orr(log, instruments)
    print("ORR:", json.dumps({k: v for k, v in orr_result.items() if k != "details"}, indent=2))


if __name__ == "__main__":
    main()
