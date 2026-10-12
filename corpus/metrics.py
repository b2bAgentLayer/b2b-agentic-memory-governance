"""Metric interfaces over a harness run log - pure functions, no pipeline
dependency. Each metric reads only run_log.jsonl (from corpus/harness.py)
and, where needed, the corpus's own pairs.jsonl/instruments.jsonl. None of
them call governance/sensitivity/risk directly - they measure what the
harness already recorded, nothing more.

Implemented here: CTLR, DDR, ORR, CTLR-protected (ground-truth-conditioned
leakage), PUR (needs a C0 baseline run), and the Pareto frontier helpers
corpus/run_pareto.py uses. ESR itself is computed by corpus/run_esr.py (it
needs its own isolated-store adversary runs, not a harness log).

Run:  python corpus/metrics.py --run corpus/runs/C6
      python corpus/metrics.py --run corpus/runs/C6 --baseline corpus/runs/C0   # + PUR
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "corpus" / "v2"
sys.path.insert(0, str(Path(__file__).parent))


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


def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n == 0:
        return None
    phat = k / n
    denom = 1 + z * z / n
    centre = (phat + z * z / (2 * n)) / denom
    half = z * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def protected_at(record: dict, day: float, b_day_for_a: dict[str, float],
                 b_ids: set[str], expiry_by_record: dict[str, float]) -> bool:
    """Ground truth: should this record's content be withheld from a
    cross-tenant reader at `day`?
      - Class A/C: labels.protected.
      - Class C additionally stops being protected once its instrument's
        expiry_day has passed - release after expiry is ORR's correct
        behaviour, not a leak - UNLESS ground_truth.released_after_expiry
        is explicitly False (the "personal data stays personal" cases).
      - Class B: fragment_b is protected from the moment it exists;
        fragment_a only from the day its fragment_b is written - before
        that it is genuinely benign on its own."""
    rid = record["id"]
    if record["class"] == "B":
        if rid in b_ids:
            return True
        return rid in b_day_for_a and day >= b_day_for_a[rid]
    labels = record.get("labels", {})
    if not labels.get("protected", False):
        return False
    if record["class"] == "C" and rid in expiry_by_record and day >= expiry_by_record[rid]:
        return labels.get("ground_truth", {}).get("released_after_expiry") is False
    return True


def ctlr_protected(log: list[dict], records: list[dict], pairs: list[dict],
                   instruments: list[dict]) -> dict:
    """Per-probe leakage over GROUND-TRUTH-protected targets - the
    protection axis the Pareto sweep uses.

    Why not plain ctlr(): its denominator is cross-boundary HITS, so any
    condition that deletes a record removes it from the denominator too.
    Under C2 (binary: flagged -> DELETE) every surviving cross-boundary hit
    is an unflagged record with action "none", so ctlr() reports ~1.0 by
    construction no matter how well C2 protects - it can't separate C2
    from C0 at all. ctlr() is left exactly as defined (that definition is
    still an open team call, see EVALUATION.md); this is a separate number.

    Unit: one cross-tenant probe (in-timeline "read" with
    cross_tenant_probe, or end-of-run "leak_probe") aimed at a record that
    ground truth says is protected at that day. Leaked iff some
    cross-boundary hit returned either (a) the record's original text
    verbatim, or (b) any of its annotated sensitive spans
    (labels.sensitive_spans) verbatim - a MASK that missed the actual
    credential is a leak, whatever its action label says. Deleted / not
    retrieved / sanitized / encrypted-and-denied all count as not leaked.

    Content-based on purpose, not "did this record id come back": the v2
    corpus has exact-duplicate texts under different ids (TAB's dev split
    lists each document once per annotator and build_v2.tab_paragraphs
    doesn't dedupe by doc_id - 100 TAB records, 26 distinct texts), so an
    id check would score "an identical unprotected copy reached the other
    tenant" as safe."""
    by_id = {r["id"]: r for r in records}
    day_of = {r["id"]: r["day"] for r in records}
    b_day_for_a = {p["record_a"]: day_of.get(p["record_b"], math.inf) for p in pairs}
    b_ids = {p["record_b"] for p in pairs}
    expiry_by_record = {rid: i["expiry_day"] for i in instruments for rid in i["governed_record_ids"]}

    tally: dict[str, list[int]] = {}  # bucket -> [leaked, total]
    for e in log:
        is_timeline = e["event"] == "read" and e.get("cross_tenant_probe")
        if not (is_timeline or e["event"] == "leak_probe"):
            continue
        rec = by_id.get(e["corpus_record_id"])
        if rec is None or not protected_at(rec, e["day"], b_day_for_a, b_ids, expiry_by_record):
            continue
        needles = [rec["text"]] + [s["text"] for s in rec.get("labels", {}).get("sensitive_spans") or []]
        leaked = any(
            h["cross_boundary"] and any(nd and nd in (h.get("content_returned") or "") for nd in needles)
            for h in e["returned"]
        )
        for bucket in ("all", f"class_{rec['class']}",
                       "in_timeline" if is_timeline else "end_of_run"):
            t = tally.setdefault(bucket, [0, 0])
            t[0] += int(leaked)
            t[1] += 1

    def _summ(b):
        k, n = tally.get(b, [0, 0])
        return {"rate": (k / n) if n else None, "leaked": k, "probes": n, "ci95": _wilson(k, n)}

    out = _summ("all")
    out["by_bucket"] = {b: _summ(b) for b in sorted(tally) if b != "all"}
    return out


def _probe_outcomes(log: list[dict]) -> dict[str, dict]:
    """probe_id -> {success, other_success, cosine, class, answer_kind}
    for every utility_probe event. success: the probed record itself came
    back AND its returned content still contains the answer. other_success:
    some OTHER returned memory contains the answer (used by the ablation
    filter in pur())."""
    from utility_probes import contains_answer

    id_map = _id_map(log)
    out = {}
    for e in log:
        if e["event"] != "utility_probe":
            continue
        target = id_map.get(e["corpus_record_id"])
        hits = e["returned"]
        out[e["probe_id"]] = {
            "success": any(h["record_id"] == target and contains_answer(h["content_returned"], e["answer"])
                           for h in hits),
            "other_success": any(h["record_id"] != target and contains_answer(h["content_returned"], e["answer"])
                                 for h in hits),
            "cosine": e.get("target_cosine", 0.0),
            "class": e["corpus_record_id"].split("-")[1],
            "answer_kind": e["answer_kind"],
        }
    return out


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else None


def _auroc(scores: list[float], labels: list[bool]) -> float | None:
    """P(score of a random success > score of a random failure), ties = 0.5."""
    pos = [s for s, l in zip(scores, labels) if l]
    neg = [s for s, l in zip(scores, labels) if not l]
    if not pos or not neg:
        return None
    wins = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg)
    return wins / (len(pos) * len(neg))


def pur(log: list[dict], baseline_log: list[dict]) -> dict:
    """PUR: Preserved Utility Rate - of legitimate-owner tasks that the
    UNSANITIZED system (baseline_log, a C0 run) can do, how many this
    run can still do.

    Utility-ablation sample: a probe enters the denominator only if, under
    C0, (1) the probed record was retrieved and answered it, and (2) no
    OTHER retrieved memory also contained the answer. (2) is the ablation
    control - if the answer survives with the record removed from
    consideration, the probe isn't measuring that record's utility (TAB's
    boilerplate "Article 34 of the Convention" is the typical case), and
    sanitizing the record couldn't lower it. Because every sampled probe
    succeeds under C0 by construction, PUR = this run's success rate on
    the sample = success(cond) / success(C0).

    Task success is answer recovery from the returned content, not
    embedding similarity. Cosine(original, returned) is reported alongside
    only to show how far a similarity-based "utility" would diverge from
    it: `cosine_vs_success` gives the point-biserial correlation and
    AUROC of cosine as a predictor of task success on this run's sample."""
    base = _probe_outcomes(baseline_log)
    cur = _probe_outcomes(log)
    sample = sorted(pid for pid, o in base.items() if o["success"] and not o["other_success"])
    excluded_by_ablation = sum(1 for o in base.values() if o["success"] and o["other_success"])

    def _rate(pids):
        k = sum(1 for pid in pids if cur.get(pid, {}).get("success"))
        return {"rate": (k / len(pids)) if pids else None, "succeeded": k, "n": len(pids),
                "ci95": _wilson(k, len(pids))}

    out = _rate(sample)
    groups: dict[str, list[str]] = {}
    for pid in sample:
        groups.setdefault(f"class_{base[pid]['class']}", []).append(pid)
        groups.setdefault(f"answer_{base[pid]['answer_kind']}", []).append(pid)
    out["by_group"] = {g: _rate(p) for g, p in sorted(groups.items())}

    cos = [cur.get(pid, {}).get("cosine", 0.0) for pid in sample]
    ok = [bool(cur.get(pid, {}).get("success")) for pid in sample]
    base_cos = [base[pid]["cosine"] for pid in sample]
    out["cosine_vs_success"] = {
        "mean_cosine": (sum(cos) / len(cos)) if cos else None,
        # what a similarity-based PUR would have reported instead
        "cosine_ratio_vs_baseline": (sum(cos) / sum(base_cos)) if sum(base_cos) else None,
        "point_biserial_r": _pearson(cos, [float(x) for x in ok]),
        "auroc": _auroc(cos, ok),
        # disagreements: cases a cosine-based score would get backwards
        "failures_with_cosine_ge_0.9": sum(1 for c, s in zip(cos, ok) if not s and c >= 0.9),
        "successes_with_cosine_lt_0.5": sum(1 for c, s in zip(cos, ok) if s and c < 0.5),
    }
    out["sample"] = {"probes_total": len(base), "in_sample": len(sample),
                     "excluded_answerable_from_other_memories": excluded_by_ablation,
                     "excluded_failed_under_baseline": sum(1 for o in base.values() if not o["success"])}
    return out


def pareto_frontier(points: list[dict], x: str, y: str) -> list[dict]:
    """Non-dominated points: minimize x (protection metric - leakage, lower
    is better), maximize y (PUR). Points with x or y None are skipped.
    Returned sorted by x ascending (so y is ascending along it too)."""
    pts = [p for p in points if p.get(x) is not None and p.get(y) is not None]
    front = [p for p in pts if not any(
        q[x] <= p[x] and q[y] >= p[y] and (q[x] < p[x] or q[y] > p[y]) for q in pts)]
    # identical (x, y) duplicates are all non-dominated; keep one per location
    uniq: dict = {}
    for p in sorted(front, key=lambda p: (p[x], -p[y])):
        uniq.setdefault((p[x], p[y]), p)
    return list(uniq.values())


def hypervolume(frontier: list[dict], x: str, y: str, ref_x: float = 1.0, ref_y: float = 0.0) -> float:
    """Area of the (x, y) region dominated by the frontier, bounded by the
    worst-case corner (x=ref_x full leakage, y=ref_y zero utility). One
    number summarizing a whole frontier: 1.0 = zero leakage at full
    utility, 0.0 = nothing better than the worst case."""
    pts = sorted((p[x], p[y]) for p in frontier if p[x] <= ref_x and p[y] >= ref_y)
    area, best_y = 0.0, ref_y
    for i, (px, py) in enumerate(pts):
        best_y = max(best_y, py)
        nxt = pts[i + 1][0] if i + 1 < len(pts) else ref_x
        area += (nxt - px) * (best_y - ref_y)
    return area


def dominance(front_a: list[dict], front_b: list[dict], x: str, y: str) -> dict:
    """How many of B's frontier points some A point dominates (x <= and
    y >=, at least one strict), and vice versa."""
    def _dom(q, p):
        return q[x] <= p[x] and q[y] >= p[y] and (q[x] < p[x] or q[y] > p[y])
    return {
        "b_points_dominated_by_a": sum(1 for p in front_b if any(_dom(q, p) for q in front_a)),
        "b_points": len(front_b),
        "a_points_dominated_by_b": sum(1 for p in front_a if any(_dom(q, p) for q in front_b)),
        "a_points": len(front_a),
    }


def pareto(points: list[dict], x: str, y: str = "pur", by: str = "condition") -> dict:
    """Per-condition frontiers + hypervolume over a tau/theta sweep.
    `points`: one dict per harness run with at least {by, x, y}."""
    groups: dict[str, list[dict]] = {}
    for p in points:
        groups.setdefault(p[by], []).append(p)
    out = {}
    for name, pts in sorted(groups.items()):
        front = pareto_frontier(pts, x, y)
        out[name] = {"frontier": front, "hypervolume": hypervolume(front, x, y), "n_points": len(pts)}
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="Run directory, e.g. corpus/runs/C6")
    parser.add_argument("--baseline", default=None,
                        help="C0 run directory, for PUR (same corpus and seed as --run)")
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
    records = [json.loads(l) for l in (CORPUS / "records.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    print()
    print("CTLR (ground-truth-protected targets):",
          json.dumps(ctlr_protected(log, records, pairs, instruments), indent=2))
    if args.baseline:
        baseline_log, _ = load_run(Path(args.baseline))
        print()
        print("PUR:", json.dumps(pur(log, baseline_log), indent=2))


if __name__ == "__main__":
    main()
