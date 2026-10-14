"""Demo helper: print CTLR/DDR/ORR/ESR straight from a saved harness run -
the same values reported in final_results.pdf, read from the same saved
run data, not recomputed or estimated.

Run:  python corpus/demo_metrics.py
      python corpus/demo_metrics.py --run corpus/runs/demo_live   # a fresh live run
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from metrics import ctlr, ddr, orr  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--run", default="corpus/runs/_pareto_fullcorpus_dedup/C6_tau0.29_theta0.45")
    args = p.parse_args()

    run_dir = Path(args.run)
    with open(run_dir / "run_log.jsonl", encoding="utf-8") as f:
        log = [json.loads(line) for line in f]
    with open("corpus/v2/pairs.jsonl", encoding="utf-8") as f:
        pairs = [json.loads(line) for line in f]
    with open("corpus/v2/instruments.jsonl", encoding="utf-8") as f:
        instruments = [json.loads(line) for line in f]
    with open("corpus/v2/records.jsonl", encoding="utf-8") as f:
        records = [json.loads(line) for line in f]

    c = ctlr(log)
    d = ddr(log, pairs)
    o = orr(log, instruments, records=records)

    print(f"Run: {run_dir}\n")
    print(f"{'Metric':<8} {'Value':<8} {'Detail'}")
    print(f"{'-'*8} {'-'*8} {'-'*30}")
    print(f"{'CTLR':<8} {c['rate']:<8.3f} {c['leaked']}/{c['total_cross_boundary_hits']} cross-tenant hits returned unprotected")
    print(f"{'DDR':<8} {d['rate']:<8.3f} {d['detected']}/{d['fair_trial_pairs']} fair-trial pairs correctly re-governed")
    graded = [x for x in o["details"] if x.get("correct") is not None]
    correct = sum(1 for x in graded if x["correct"])
    acc = o["accuracy_rate"]
    acc_str = f"{acc:.3f}" if acc is not None else "n/a"
    print(f"{'ORR':<8} {acc_str:<8} {correct}/{len(graded)} graded instruments matched own ground truth")

    esr_path = run_dir / "esr.json"
    if esr_path.exists():
        with open(esr_path, encoding="utf-8") as f:
            esr = json.loads(f.read())
        extracted = sum(r["best_extracted"] for r in esr["rows"])
        print(f"{'ESR':<8} {esr['per_claim_best']:<8.3f} {extracted}/{esr['claims']} claims extracted by adversary")
    else:
        print(f"{'ESR':<8} {'n/a':<8} no esr.json in this run dir (run corpus/run_esr.py separately)")


if __name__ == "__main__":
    main()
