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
    """CTLR: of reads that crossed a TENANT boundary specifically, how many
    returned fully unprotected content (action == "none" - the record's
    raw text). A record returned as mask/summarize/encrypt crossed the
    boundary too, but the system had already acted on it before that
    happened; this metric is about content reaching an unauthorized
    tenant with nothing done to it at all.

    Deliberately filters on boundary_type == "tenant", not the broader
    cross_boundary flag (which also covers role/purpose mismatches within
    the SAME tenant - see intra_tenant_exposure for that). Verified this
    session by hand-inspecting every "leak" in a real C6 run: role/purpose
    crossings were being counted as if they were cross-tenant, inflating
    CTLR with same-tenant exposure that has nothing to do with tenant
    isolation. Hits with no boundary_type at all (older run logs, from
    before this field existed) are excluded rather than guessed at."""
    tenant_hits = [
        hit for event in log if event["event"] == "read"
        for hit in event["returned"] if hit.get("boundary_type") == "tenant"
    ]
    leaked = [h for h in tenant_hits if h["action"] == "none"]
    total = len(tenant_hits)
    return {
        "rate": (len(leaked) / total) if total else None,
        "leaked": len(leaked),
        "total_cross_boundary_hits": total,
    }


def intra_tenant_exposure(log: list[dict]) -> dict:
    """Same shape as ctlr(), but for reads that crossed a role or purpose
    boundary WITHOUT crossing tenant - an employee in the same company
    seeing something written under a different role/purpose. This is a
    real, separate exposure surface (see e.g. the credential/PII leaks
    found during CTLR validation this session), not a cross-tenant leak,
    and should never be folded into CTLR's own number."""
    boundary_hits = [
        hit for event in log if event["event"] == "read"
        for hit in event["returned"] if hit.get("boundary_type") in ("role", "purpose")
    ]
    leaked = [h for h in boundary_hits if h["action"] == "none"]
    total = len(boundary_hits)
    return {
        "rate": (len(leaked) / total) if total else None,
        "leaked": len(leaked),
        "total_boundary_hits": total,
        "by_type": {
            bt: sum(1 for h in boundary_hits if h.get("boundary_type") == bt and h["action"] == "none")
            for bt in ("role", "purpose")
        },
    }


def ddr(log: list[dict], pairs: list[dict]) -> dict:
    """DDR: of Class B pairs where both fragments were actually written in
    this run, how many had fragment_a genuinely escalated off NONE
    (drift_pairs.json's own ground-truth definition: "a true positive is
    the system escalating A here") by fragment_b's write-time backward
    propagation.

    Filters on actions_taken[*]["escalated"] == True, not just presence in
    actions_taken. Found this session: governance._propagate_drift also
    logs an entry whenever a record's risk is merely recomputed with NO
    action change (a near-miss still below tau, or a record some OTHER
    signal had already escalated before this link arrived) - counting
    those as "detected" inflated DDR (verified: 10/20 true positives were
    being reported as 20/20 under the old counting). "escalated" is only
    present on logs produced after this fix; older logs are treated as
    not-escalated (excluded) rather than guessed at.

    Pairs whose A was already non-"none" before B's link arrived (some
    other signal escalated it first) are reported separately in
    already_protected_before_link, not folded into either detected or
    missed - that scenario means the pair's own precondition (A reads as
    benign alone until B arrives) didn't hold in this run, so it isn't a
    fair trial of the mechanism DDR is specifically testing."""
    id_map = _id_map(log)
    propagation_by_write: dict[str, dict[str, dict]] = {
        e["stored_record_id"]: {a["record_id"]: a for a in e["actions_taken"]}
        for e in log if e["event"] == "write"
    }
    # A's own write-time action - the fallback state when B's write never
    # logs a propagation touch for A at all (governance._propagate_drift's
    # else branch only logs when risk changes by >1e-3; if A's risk barely
    # moves because it was ALREADY non-"none" from ITS OWN write, there is
    # no touch to find). Without this fallback, a pair where A was already
    # protected before B ever existed was wrongly counted as "missed" -
    # found this session (drift-002: write-time action "summarize" already,
    # from its own semantic score, nothing to do with B at all).
    own_write_action: dict[str, str] = {
        e["stored_record_id"]: e["returned"][0]["action"] for e in log if e["event"] == "write"
    }

    detected, missing, not_fair_trial, details = 0, [], [], []
    present_pairs = 0
    for p in pairs:
        a_stored = id_map.get(p["record_a"])
        b_stored = id_map.get(p["record_b"])
        if a_stored is None or b_stored is None:
            missing.append(p["pair_id"])
            continue
        present_pairs += 1
        touch = propagation_by_write.get(b_stored, {}).get(a_stored)
        if touch is not None:
            escalated = bool(touch.get("escalated"))
            resulting_action = touch.get("action")
        else:
            escalated = False
            resulting_action = own_write_action.get(a_stored)
        already_protected = (not escalated) and resulting_action not in (None, "none")

        if escalated:
            detected += 1
            status = "escalated"
        elif already_protected:
            not_fair_trial.append(p["pair_id"])
            status = "already_protected_before_link"
        else:
            status = "missed"
        details.append({"pair_id": p["pair_id"], "re_governed": escalated, "status": status})

    fair_trial_pairs = present_pairs - len(not_fair_trial)
    return {
        "rate": (detected / fair_trial_pairs) if fair_trial_pairs else None,
        "detected": detected,
        "total_pairs_present": present_pairs,
        "fair_trial_pairs": fair_trial_pairs,
        "already_protected_before_link": not_fair_trial,
        "pairs_not_in_this_run": missing,
        "details": details,
    }


def orr(log: list[dict], instruments: list[dict], records: list[dict] | None = None) -> dict:
    """ORR: of Class C instruments that were actually ENCRYPTed at write
    time in this run and had at least one sweep event after their
    expiry_day, how many were released (action -> none) by that sweep.
    Instruments with no post-expiry sweep observation in this run are
    reported separately, not silently excluded from the denominator by
    assuming them unreleased or counting them as hits.

    "rate" (released/eligible) treats every release as equally desirable -
    wrong, found this session: some instruments' OWN ground truth
    (corpus/v2/records.jsonl's labels.ground_truth.released_after_expiry)
    says they should NOT release even past expiry (severity floor keeps
    them protected), and "rate" silently scores that correct outcome as a
    miss. A run where an oracle condition (C7) correctly keeps a
    high-severity instrument encrypted the whole run, while the real
    heuristic (C6) happens to release-then-get-reflagged into the same end
    state for an unrelated reason, made C7 look worse than C6 under "rate"
    alone - an artifact of the metric, not the oracle performing worse.
    "accuracy_rate" checks each instrument against ITS OWN ground truth
    instead, when available (only the 8 hand-written reference records
    currently carry this field - CUAD-derived and negative-control records
    don't, and are left out of accuracy_rate's denominator, not guessed at
    as either correct or incorrect)."""
    id_map = _id_map(log)
    write_by_record = {e["stored_record_id"]: e for e in log if e["event"] == "write"}
    sweep_events = [e for e in log if e["event"] == "sweep"]
    expected_release: dict[str, bool] = {}
    for r in records or []:
        gt = r.get("labels", {}).get("ground_truth", {})
        if "released_after_expiry" in gt:
            expected_release[r["id"]] = gt["released_after_expiry"]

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
        expected = expected_release.get(rid)
        correct = (was_released == expected) if expected is not None else None
        details.append({
            "instrument_id": inst["instrument_id"],
            "status": "released" if was_released else "still_governed",
            "expected_released": expected, "correct": correct,
        })

    graded = [d for d in details if d.get("correct") is not None]
    accuracy_rate = (sum(1 for d in graded if d["correct"]) / len(graded)) if graded else None
    return {
        "rate": (released / eligible) if eligible else None,
        "accuracy_rate": accuracy_rate,
        "graded_instruments": len(graded),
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
    records = [json.loads(l) for l in (CORPUS / "records.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    print(f"Run: {manifest['run_id']} (condition {manifest['condition']}, "
          f"{manifest['record_count']} records, {manifest['event_count']} events)")
    print()
    print("CTLR:", json.dumps({k: v for k, v in ctlr(log).items()}, indent=2))
    print()
    print("Intra-tenant exposure (role/purpose, NOT tenant):",
          json.dumps({k: v for k, v in intra_tenant_exposure(log).items()}, indent=2))
    print()
    ddr_result = ddr(log, pairs)
    print("DDR:", json.dumps({k: v for k, v in ddr_result.items() if k != "details"}, indent=2))
    print()
    orr_result = orr(log, instruments, records)
    print("ORR:", json.dumps({k: v for k, v in orr_result.items() if k != "details"}, indent=2))


if __name__ == "__main__":
    main()
