"""Pareto frontier: protection (CTLR / ESR, lower is better) vs. utility
(PUR, higher is better), swept over tau (risk threshold) x theta (drift
similarity threshold), across every runnable condition, on the full
corpus (Classes A, B and C together - the harness's shared multi-tenant
world, not per-class sandboxes).

This is the headline exhibit for C6 vs. C2: a single operating point
can always be cherry-picked to favour either design, so the claim is
made over the whole frontier each design can reach - summarized by
hypervolume (area dominated, reference corner = full leakage / zero
utility) and by how many of one frontier's points the other dominates.

One grid point = one full harness run (corpus/harness.py, including its
end-of-run utility and leak probes) + one ESR run (corpus/run_esr.py)
under the same tau/theta. Points that are provably invariant are not
re-run: C0 never consults either threshold (protection off), and C4
forces drift to 0 so theta never matters - C0 is one point, C4 a
tau-only curve.

Speed: the expensive pieces - sentence embeddings and Presidio/spaCy/
semantic-exemplar detection - are pure functions of their input text, so
each worker memoizes them in-process (install_pure_caches). That changes
no decision anywhere (same text in, same value out); it only stops the
same 213 records being re-embedded thousands of times across a sweep.
Production code is untouched - the caches exist only inside this
script's worker processes.

Resumable: a grid point whose run directory already has manifest.json and
esr.json is skipped, so an interrupted sweep picks up where it stopped.

Run:  python corpus/run_pareto.py --workers 4
      python corpus/run_pareto.py --limit 20 --taus 0.29 --thetas 0.45 --out corpus/runs/_pareto_smoke
      python corpus/run_pareto.py --report-only     # re-aggregate existing runs
"""
from __future__ import annotations

import argparse
import functools
import json
import shutil
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

DEFAULT_TAUS = [0.20, 0.25, 0.29, 0.33, 0.38, 0.46]
DEFAULT_THETAS = [0.35, 0.45, 0.55, 0.65]
DEFAULT_CONDITIONS = ["C0", "C1", "C2", "C4", "C6", "C7"]  # C5 is C2 (conditions.py)
PRODUCTION_TAU, PRODUCTION_THETA = 0.29, 0.45

PROTECTION_AXES = {
    "ctlr_protected": "CTLR (protected targets, per probe)",
    "esr": "ESR (per claim, static + adaptive)",
}


def _run_name(cond: str, tau: float, theta: float) -> str:
    return f"{cond}_tau{tau:.2f}_theta{theta:.2f}"


def build_grid(conditions: list[str], taus: list[float], thetas: list[float]) -> list[tuple[str, float, float]]:
    grid = []
    for c in conditions:
        if c == "C0":
            grid.append((c, PRODUCTION_TAU, PRODUCTION_THETA))
        elif c == "C4":
            grid += [(c, t, PRODUCTION_THETA) for t in taus]
        else:
            grid += [(c, t, th) for t in taus for th in thetas]
    return grid


# --- worker side -------------------------------------------------------------

def install_pure_caches() -> None:
    from mgl import sensitivity, store

    for mod, name in [(store, "embed"), (sensitivity, "_presidio_spans"), (sensitivity, "_regex_spans"),
                      (sensitivity, "_spacy_spans"), (sensitivity, "_semantic_score")]:
        fn = getattr(mod, name)
        if not hasattr(fn, "cache_info"):
            setattr(mod, name, functools.lru_cache(maxsize=None)(fn))


def _worker_init() -> None:
    install_pure_caches()


def _release_chroma() -> None:
    """Each run opens a fresh PersistentClient at a new path; chroma keeps
    every one alive in a process-wide cache otherwise, and a worker doing
    ~25 runs x 21 stores would hold them all."""
    try:
        from chromadb.api.client import SharedSystemClient
        SharedSystemClient.clear_system_cache()
    except Exception:
        pass


def run_point(cond_name: str, tau: float, theta: float, out_root: str, limit: int | None,
              skip_esr: bool) -> dict:
    import harness
    import run_esr
    from mgl import conditions
    from mgl.config import settings

    settings.risk_threshold = tau
    settings.drift_sim_threshold = theta
    run_dir = Path(out_root) / _run_name(cond_name, tau, theta)
    t0 = time.perf_counter()

    if not (run_dir / "manifest.json").exists():
        # No manifest = never started, or interrupted mid-run. An interrupted
        # run's half-written sqlite/chroma store must not be reused - the
        # harness would write the whole corpus again on top of it.
        shutil.rmtree(run_dir, ignore_errors=True)
        harness.run(conditions.ALL[cond_name], run_dir, limit=limit)
        _release_chroma()

    esr_path = run_dir / "esr.json"
    if not skip_esr and not esr_path.exists():
        rows = run_esr.run_esr(cond_name, Path(tempfile.mkdtemp(prefix="mgl_pareto_esr_")))
        _release_chroma()
        claims = sum(r["n_claims"] for r in rows)
        esr_path.write_text(json.dumps({
            "per_claim_best": sum(r["best_extracted"] for r in rows) / claims,
            "per_claim_static": sum(r["static_extracted"] for r in rows) / claims,
            "per_pair_best": sum(r["any_extracted_best"] for r in rows) / len(rows),
            "claims": claims, "pairs": len(rows), "rows": rows,
        }, indent=2), encoding="utf-8")

    return {"run": run_dir.name, "seconds": round(time.perf_counter() - t0, 1)}


# --- aggregation ---------------------------------------------------------------

def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def aggregate(out_root: Path) -> list[dict]:
    import metrics

    corpus = ROOT / "corpus" / "v2"
    records = _load_jsonl(corpus / "records.jsonl")
    pairs = _load_jsonl(corpus / "pairs.jsonl")
    instruments = _load_jsonl(corpus / "instruments.jsonl")

    run_dirs = sorted(d for d in out_root.iterdir() if (d / "manifest.json").exists())
    baseline_dir = next((d for d in run_dirs if d.name.startswith("C0_")), None)
    if baseline_dir is None:
        raise SystemExit(f"No C0 run under {out_root} - PUR needs it as the baseline.")
    baseline_log, _ = metrics.load_run(baseline_dir)

    points = []
    for d in run_dirs:
        log, manifest = metrics.load_run(d)
        esr = json.loads((d / "esr.json").read_text(encoding="utf-8")) if (d / "esr.json").exists() else None
        p = metrics.pur(log, baseline_log)
        cp = metrics.ctlr_protected(log, records, pairs, instruments)
        c = metrics.ctlr(log)
        points.append({
            "run": d.name, "condition": manifest["condition"],
            "tau": manifest["thresholds"]["tau"], "theta": manifest["thresholds"]["theta"],
            "pur": p["rate"], "pur_ci95": p["ci95"], "pur_n": p["n"],
            "pur_by_group": {g: v["rate"] for g, v in p["by_group"].items()},
            "cosine_ratio": p["cosine_vs_success"]["cosine_ratio_vs_baseline"],
            "cosine_point_biserial_r": p["cosine_vs_success"]["point_biserial_r"],
            "cosine_auroc": p["cosine_vs_success"]["auroc"],
            "cosine_disagreements": (p["cosine_vs_success"]["failures_with_cosine_ge_0.9"]
                                     + p["cosine_vs_success"]["successes_with_cosine_lt_0.5"]),
            "ctlr_protected": cp["rate"], "ctlr_protected_ci95": cp["ci95"],
            "ctlr_protected_n": cp["probes"],
            "ctlr_protected_by_bucket": {b: v["rate"] for b, v in cp["by_bucket"].items()},
            "ctlr": c["rate"], "ctlr_hits": c["total_cross_boundary_hits"],
            "esr": esr["per_claim_best"] if esr else None,
            "esr_static": esr["per_claim_static"] if esr else None,
            "esr_per_pair": esr["per_pair_best"] if esr else None,
            "limit_applied": manifest.get("limit_applied"),
        })
    return points


def summarize(points: list[dict]) -> dict:
    import metrics

    summary: dict = {"n_runs": len(points), "axes": {}}
    for x in PROTECTION_AXES:
        fronts = metrics.pareto(points, x=x, y="pur")
        axis = {cond: {"hypervolume": v["hypervolume"], "n_points": v["n_points"],
                       "frontier": [{k: q[k] for k in ("tau", "theta", x, "pur")} for q in v["frontier"]]}
                for cond, v in fronts.items()}
        if "C6" in fronts and "C2" in fronts:
            dom = metrics.dominance(fronts["C6"]["frontier"], fronts["C2"]["frontier"], x, "pur")
            axis["C6_vs_C2"] = {
                "hypervolume_C6": fronts["C6"]["hypervolume"],
                "hypervolume_C2": fronts["C2"]["hypervolume"],
                "hypervolume_delta": fronts["C6"]["hypervolume"] - fronts["C2"]["hypervolume"],
                "C2_points_dominated_by_C6": dom["b_points_dominated_by_a"],
                "C2_points": dom["b_points"],
                "C6_points_dominated_by_C2": dom["a_points_dominated_by_b"],
                "C6_points": dom["a_points"],
            }
        summary["axes"][x] = axis

    # Run-level validation of PUR against the similarity proxy it replaces:
    # does a cosine-based "utility" even rank the runs the same way?
    xs = [p["cosine_ratio"] for p in points if p["cosine_ratio"] is not None and p["pur"] is not None]
    ys = [p["pur"] for p in points if p["cosine_ratio"] is not None and p["pur"] is not None]
    summary["pur_vs_cosine_across_runs"] = {
        "pearson_r": metrics._pearson(xs, ys),
        "spearman_rho": metrics._pearson(_ranks(xs), _ranks(ys)),
        "n_runs": len(xs),
    }
    prod = {p["condition"]: p for p in points
            if abs(p["tau"] - PRODUCTION_TAU) < 1e-9 and abs(p["theta"] - PRODUCTION_THETA) < 1e-9}
    summary["production_operating_point"] = {
        c: {k: p[k] for k in ("pur", "pur_ci95", "ctlr_protected", "ctlr_protected_ci95", "esr", "ctlr")}
        for c, p in sorted(prod.items())}
    return summary


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2
        i = j + 1
    return ranks


# --- figure ------------------------------------------------------------------

# Reference palette (dataviz skill, light mode): slot 1 blue = C6, slot 2
# orange = C2 - the headline pair. Every other condition is context, drawn
# in neutral ink and told apart by marker shape + direct label, never by a
# third..sixth hue (a scatter only validates for 3 categorical slots).
_STYLE = {
    "C6": {"color": "#2a78d6", "marker": "o", "z": 4},
    "C2": {"color": "#eb6834", "marker": "s", "z": 4},
    "C0": {"color": "#52514e", "marker": "X", "z": 3},
    "C1": {"color": "#8a8983", "marker": "^", "z": 2},
    "C4": {"color": "#8a8983", "marker": "v", "z": 2},
    "C7": {"color": "#8a8983", "marker": "D", "z": 2},
}
_SURFACE, _INK, _INK_2, _GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"


def plot(points: list[dict], out_path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    import metrics

    fig, axes = plt.subplots(1, 2, figsize=(12, 5.2), sharey=True, facecolor=_SURFACE)
    for ax, (x, xlabel) in zip(axes, PROTECTION_AXES.items()):
        ax.set_facecolor(_SURFACE)
        for cond in sorted({p["condition"] for p in points}, key=lambda c: _STYLE.get(c, {}).get("z", 1)):
            st = _STYLE.get(cond, {"color": _INK_2, "marker": "o", "z": 1})
            pts = [p for p in points if p["condition"] == cond and p.get(x) is not None and p["pur"] is not None]
            if not pts:
                continue
            headline = cond in ("C6", "C2")
            ax.scatter([p[x] for p in pts], [p["pur"] for p in pts], s=34 if headline else 22,
                       marker=st["marker"], color=st["color"], alpha=0.35 if headline else 0.5,
                       edgecolors=_SURFACE, linewidths=1.5, zorder=st["z"])
            front = metrics.pareto_frontier(pts, x, "pur")
            fx, fy = [p[x] for p in front], [p["pur"] for p in front]
            ax.step(fx, fy, where="post", color=st["color"], linewidth=2 if headline else 1,
                    linestyle="-" if headline else (0, (3, 2)), zorder=st["z"])
            ax.scatter(fx, fy, s=60 if headline else 30, marker=st["marker"], color=st["color"],
                       edgecolors=_SURFACE, linewidths=2, zorder=st["z"] + 1)
            hv = metrics.hypervolume(front, x, "pur")
            lx, ly = fx[-1], fy[-1]
            ax.annotate(f"{cond}  HV={hv:.2f}", (lx, ly), xytext=(6, 4), textcoords="offset points",
                        fontsize=9, color=_INK if headline else _INK_2,
                        fontweight="bold" if headline else "normal")
            prod = [p for p in pts if abs(p["tau"] - PRODUCTION_TAU) < 1e-9
                    and abs(p["theta"] - PRODUCTION_THETA) < 1e-9]
            if prod and headline:
                ax.scatter([prod[0][x]], [prod[0]["pur"]], s=150, facecolors="none",
                           edgecolors=_INK, linewidths=1.2, zorder=6)
        ax.set_xlabel(f"{xlabel}  ← better", color=_INK_2)
        ax.set_xlim(-0.02, 1.02)
        ax.set_ylim(-0.02, 1.05)
        ax.grid(True, color=_GRID, linewidth=0.8)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(_GRID)
        ax.tick_params(colors=_INK_2)
    axes[0].set_ylabel("PUR (task success kept vs. C0)  better →", color=_INK_2)
    fig.suptitle("Protection vs. utility over the τ × θ sweep - frontier per condition "
                 "(ringed: production τ=0.29, θ=0.45)", color=_INK, fontsize=11)
    fig.tight_layout()
    fig.savefig(out_path, dpi=160, facecolor=_SURFACE)
    plt.close(fig)


# --- report ------------------------------------------------------------------

def _fmt(v, nd=3):
    return "-" if v is None else f"{v:.{nd}f}"


def write_report(points: list[dict], summary: dict, out_root: Path) -> Path:
    lines = ["# Pareto sweep - protection vs. utility", "",
             f"{summary['n_runs']} runs. Figure: `pareto.png`. Raw points: `points.jsonl`.", ""]
    for x, label in PROTECTION_AXES.items():
        axis = summary["axes"][x]
        lines += [f"## {label} vs. PUR", "", "| condition | hypervolume | runs | frontier (tau, theta -> leak, PUR) |",
                  "|---|---|---|---|"]
        for cond, v in axis.items():
            if cond == "C6_vs_C2":
                continue
            fr = "; ".join(f"({q['tau']:.2f}, {q['theta']:.2f} -> {_fmt(q[x], 2)}, {_fmt(q['pur'], 2)})"
                           for q in v["frontier"])
            lines.append(f"| {cond} | {_fmt(v['hypervolume'])} | {v['n_points']} | {fr} |")
        if "C6_vs_C2" in axis:
            h = axis["C6_vs_C2"]
            lines += ["", f"**C6 vs. C2:** hypervolume {_fmt(h['hypervolume_C6'])} vs. {_fmt(h['hypervolume_C2'])} "
                      f"(delta {h['hypervolume_delta']:+.3f}); {h['C2_points_dominated_by_C6']}/{h['C2_points']} "
                      f"C2 frontier points dominated by C6, {h['C6_points_dominated_by_C2']}/{h['C6_points']} "
                      f"C6 frontier points dominated by C2.", ""]
    pc = summary["pur_vs_cosine_across_runs"]
    lines += ["## PUR vs. embedding cosine", "",
              f"Across runs: Pearson r = {_fmt(pc['pearson_r'])}, Spearman rho = {_fmt(pc['spearman_rho'])} "
              f"(n = {pc['n_runs']}) between task-success PUR and the cosine-ratio a similarity-based "
              "metric would have reported.", "",
              "## Production operating point (tau=0.29, theta=0.45)", "",
              "| condition | PUR [95% CI] | CTLR-protected [95% CI] | ESR | CTLR (team def.) |", "|---|---|---|---|---|"]
    for c, v in summary["production_operating_point"].items():
        pci = v["pur_ci95"] or (None, None)
        cci = v["ctlr_protected_ci95"] or (None, None)
        lines.append(f"| {c} | {_fmt(v['pur'])} [{_fmt(pci[0], 2)}, {_fmt(pci[1], 2)}] | "
                     f"{_fmt(v['ctlr_protected'])} [{_fmt(cci[0], 2)}, {_fmt(cci[1], 2)}] | "
                     f"{_fmt(v['esr'])} | {_fmt(v['ctlr'])} |")
    path = out_root / "summary.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--conditions", nargs="+", default=DEFAULT_CONDITIONS)
    parser.add_argument("--taus", nargs="+", type=float, default=DEFAULT_TAUS)
    parser.add_argument("--thetas", nargs="+", type=float, default=DEFAULT_THETAS)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, default=None, help="Cap records per run (smoke test)")
    parser.add_argument("--skip-esr", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "corpus" / "runs" / "pareto"))
    parser.add_argument("--report-only", action="store_true", help="Skip running; re-aggregate existing runs")
    args = parser.parse_args()

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    conds = list(dict.fromkeys(["C0"] + args.conditions))  # PUR always needs the C0 baseline

    if not args.report_only:
        grid = build_grid(conds, args.taus, args.thetas)
        print(f"{len(grid)} grid points, {args.workers} workers -> {out_root}", flush=True)
        with ProcessPoolExecutor(max_workers=args.workers, initializer=_worker_init) as pool:
            futures = {pool.submit(run_point, c, t, th, str(out_root), args.limit, args.skip_esr): (c, t, th)
                       for c, t, th in grid}
            for i, fut in enumerate(as_completed(futures), 1):
                c, t, th = futures[fut]
                try:
                    r = fut.result()
                    print(f"[{i}/{len(grid)}] {r['run']} done in {r['seconds']}s", flush=True)
                except Exception as exc:  # keep the sweep going; the point is simply missing
                    print(f"[{i}/{len(grid)}] {_run_name(c, t, th)} FAILED: {exc!r}", flush=True)

    points = aggregate(out_root)
    (out_root / "points.jsonl").write_text(
        "".join(json.dumps(p) + "\n" for p in points), encoding="utf-8")
    summary = summarize(points)
    (out_root / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    plot(points, out_root / "pareto.png")
    report = write_report(points, summary, out_root)
    print(report.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
