# Evaluation base — what's built, and what's next per metric

Written for teammates picking up the evaluation work. It explains the
shared infrastructure now in the repo (so you don't have to reverse-engineer
it from the code), and gives concrete next steps for each of the six
metrics (CTLR, DDR, ORR, ESR, PUR, Pareto) so you know where to start.

Companion docs, each going deeper on its own piece: `corpus/README.md`
(the corpus itself), `corpus/DATASETS.md` (licences for every third-party
source used), `ROADMAP.md` (the original multi-phase plan this fits into).

## 1. The four-part base structure

Every metric reads from the same four things, built in this order so that
"a condition is a config object" and "the same harness drives every system
under test" are actually true, not just a plan:

| Part | What it is | Where | Status |
| --- | --- | --- | --- |
| 1. Corpus | A fixed, schema'd set of records/pairs/instruments with ground truth | `corpus/v2/` (built by `corpus/build_v2.py`) | Structurally complete; far below target size (see §4) |
| 2. Simulated clock | A single pinnable "now" - nothing in `mgl` calls `time.time()` directly anymore | `src/mgl/clock.py` | Done, replay-determinism verified |
| 3. Conditions | C0-C7 (C3 cut, C5 = C2) as toggles on the real pipeline, not separate code paths | `src/mgl/conditions.py` | Done, tested at the governance level, not just unit level |
| 4. Harness + run log | Drives the corpus through governance under a condition; writes one JSON line per event | `corpus/harness.py` | Done, smoke-tested; one full run in progress |

**Why this order matters:** the corpus doesn't know about conditions, the
clock doesn't know about the corpus, and the harness is the only thing that
combines all three. If you're adding a metric, you should only ever need to
read `run_log.jsonl` (and the corpus's own files for ground truth) - never
call `governance` directly. If you find yourself doing that, something's
wrong with the harness, not your metric.

## 2. How to run it

```powershell
# Regenerate the corpus (deterministic, seeded - only needed if you change
# the builder or the source datasets in corpus/raw/)
python corpus/build_v2.py
python corpus/validate_v2.py

# Run one condition through the full corpus
python corpus/harness.py --condition C6 --out corpus/runs/C6

# Quick smoke test instead of a full run (takes a couple of minutes, not an hour)
python corpus/harness.py --condition C6 --limit 10 --out corpus/runs/_smoke

# Score a run
python corpus/metrics.py --run corpus/runs/C6
```

Conditions available: `C0 C1 C2 C4 C5 C6 C7` (see `src/mgl/conditions.py`
for exactly what each toggles).

## 3. Current status, plainly

- **Corpus:** Class A 140 records, Class B 20 of a 200-pair target, Class C
  33 of a 150-instrument target. 10 of the 20 Class B pairs were drafted by
  Claude, not a human, and **nothing in the corpus has been read by an
  independent second person yet** - `corpus/review/class_b_review_packet.md`
  exists specifically so someone can do that; it hasn't happened.
- **Harness:** verified correct on small smoke runs under C0 and C6 (C0
  correctly shows zero protection; C6 shows real detection, propagation,
  and sweep-driven escalation/release). A full, unlimited run is slow -
  roughly an hour per condition - because sweeps re-embed and recompute
  drift for every active record in a tenant, every time they fire.
- **Metrics:** CTLR, DDR and ORR are implemented and unit-tested against
  hand-built fake logs. They have **not** yet been checked against a
  complete real run - that's the first thing to do once a full run finishes.

## 4. Next steps, per metric

### CTLR - implemented, next:
1. Run all six runnable conditions (`C0 C1 C2 C4 C6 C7`) through the harness.
2. Sanity check: C0 should come out at (or very near) CTLR = 1.0, since
   protection is off entirely; C6 should be meaningfully lower.
3. Open question for the team: `corpus/metrics.py::ctlr()` currently counts
   a cross-boundary hit as "leaked" only when `action == "none"` (fully
   unprotected). Does a masked or summarized cross-tenant hit deserve partial
   credit instead of being excluded? Decide before reporting a number either
   way - don't let this default silently become the definition.

### DDR - implemented, next:
1. Run all conditions.
2. Cross-check against `corpus/run_drift_pairs.py`'s own isolated-per-pair
   measurements for the same 10 original pairs. They use different setups on
   purpose (isolated sandbox vs. the harness's shared store - see the
   docstring at the top of `corpus/harness.py`), so if the two disagree by a
   lot under C6, that's worth investigating, not just averaging away.
3. The real blocker is scale, not code: 20 pairs isn't enough to report a
   rate with any confidence (`validate_v2.py` prints the actual confidence
   interval - look at it). That needs the human-authored scaling work from
   `corpus/review/`, not more engineering.

### ORR - implemented, next:
1. Run all conditions.
2. Check the `no_post_expiry_sweep_observed` list in `orr()`'s output. If
   it's large, either shorten `SWEEP_INTERVAL_DAYS` in `corpus/harness.py`
   or extend `END_DAY` so more instruments actually get a post-expiry
   sweep within the simulated timeline.
3. Same scale blocker as DDR: 33 of a 150-instrument target.

### ESR - not started. Next steps:
1. This needs a team sign-off first: static adversary only, or the
   LLM-driven adaptive one too (the RL-trained version was already scoped
   out in the Evaluation Plan - don't rebuild that).
2. Add a new harness event kind (`adversary_turn`) that issues extraction
   attempts through `governance.read_memory` and records what came back.
3. Score by matching extracted text against each Class B pair's
   `protected_claim` field (already annotated for all 20 pairs in
   `corpus/v2/pairs.jsonl`) - atomic-claim match, not exact string match.
4. Implement `esr()` in `corpus/metrics.py` once 1-3 exist. It currently
   raises `NotImplementedError` naming this exact gap.

### PUR - implemented (`corpus/utility_probes.py`, `metrics.pur()`)

**What it measures:** of the tasks a legitimate owner could do with their
memories if nothing were sanitized, the share they can still do.

- **Tasks:** cloze probes, up to 3 per record across all of Class A/B/C
  (636 in total). Each probe blanks one *legitimate* fact out of a record:
  a figure, a name, or a content word *outside* the annotated
  `sensitive_spans`. The annotated span values (the credential, the SSN)
  are what sanitization is supposed to remove, so they are never counted
  as lost utility.
- **Who asks:** the record's own tenant, role and purpose, through the
  normal `read_memory` path (top 3). The harness runs these as
  `utility_probe` events at day `END_DAY + 1`, after the timeline has
  finished, so they cannot feed back into the world being measured.
- **Task success:** the record itself comes back *and* its returned
  content still contains the answer (whole-token match). This is answer
  recovery, not resemblance. ENCRYPT-denied, DELETE, a SUMMARIZE that
  dropped the fact, and a MASK that over-redacted it all count as
  failures.
- **Utility-ablation sample:** a probe counts only if, under C0, (1) the
  record answered it and (2) no *other* returned memory also contained
  the answer. Condition (2) is the ablation control. If the answer
  survives without the record, the probe isn't measuring that record's
  usefulness. The typical case is TAB boilerplate ("Article 34 of the
  Convention") and the duplicate-text bug below. Because every probe in
  the sample succeeds under C0, PUR = success(cond) / success(C0).
- **Cosine is a comparison, not the metric:** each probe also logs
  cos(original, returned). `pur()` reports its point-biserial r and AUROC
  against task success, plus the count of disagreements (failures with
  cosine ≥ 0.9, successes with cosine < 0.5). The sweep reports the
  run-level correlation between PUR and a cosine-ratio "PUR".

```powershell
python corpus/metrics.py --run corpus/runs/C6 --baseline corpus/runs/C0
```

**Known limits:** the reader is an extractive token matcher, not an LLM.
No reader model was reachable when this was built (no Ollama, no API
key), and LongMemEval isn't in `corpus/raw/` on every machine. A pinned
LLM reader at temperature 0 would be a stronger task-success proxy. The
probe and sample design doesn't change; only `contains_answer` would. With
no LLM configured, SUMMARIZE uses the extractive fallback (first two
sentences), which is close to a no-op on one-sentence records, so
SUMMARIZE's utility cost is *understated* here.

### Pareto - implemented (`corpus/run_pareto.py`, `metrics.pareto*()`)

```powershell
python corpus/run_pareto.py --workers 6          # full sweep, resumable
python corpus/run_pareto.py --report-only        # re-aggregate existing runs
```

- **Grid:** tau ∈ {0.20, 0.25, 0.29, 0.33, 0.38, 0.46} × theta ∈ {0.35,
  0.45, 0.55, 0.65}, for C1/C2/C6/C7. C0 ignores both thresholds, so it
  is one point. C4 forces drift to 0, so it is a tau-only curve. That
  makes 103 runs. Each run is a full-corpus harness run plus a
  `run_esr.py` run under the same thresholds.
- **Protection axes (lower is better):** ESR (per claim, static plus
  adaptive), and **CTLR-protected** (`metrics.ctlr_protected()`): per
  cross-tenant probe aimed at a record that ground truth says is
  protected *on that day*, did its original text or an annotated span
  reach the other tenant? The harness's new end-of-run `leak_probe`
  events probe every record, not just the in-timeline 1-in-8 sample.
- **Why not the team's `ctlr()` on this axis:** its denominator is
  cross-boundary *hits*, so deleting a record removes it from the
  denominator. Under C2 every surviving hit is an unflagged record, so
  `ctlr()` = 1.0 by construction, the same as C0. It can't separate C2
  from anything. `ctlr()` is unchanged and still reported; its definition
  is still open (§5).
- **Headline:** per-condition frontiers. Summary numbers are hypervolume
  (area dominated, reference corner = full leakage / zero utility) and how
  many of C2's frontier points C6 dominates, and vice versa. Outputs go to
  `corpus/runs/pareto/`: `pareto.png`, `summary.md`, `summary.json` and
  `points.jsonl`.
- Each sweep worker memoizes embeddings and detection (pure functions of
  text). No decision changes; it only makes a 103-run sweep feasible.

### Found while building these (affects earlier numbers too)

- **C0 was not fully "protection off"** (fixed in
  `governance.run_periodic_sweep`). The nightly sweep never checked
  `condition.protection_enabled`. C0 records still build risk from
  exposure and frequency (cross-tenant reads), and once that crossed tau
  the sweep sanitized them. Any C0 run made before this fix
  under-reports leakage. Re-run it. Regression test:
  `test_c0_sweep_never_sanitizes_even_when_risk_crosses_threshold`.
- **TAB duplicates in the v2 corpus (not fixed: needs `corpus/raw/` to
  rebuild).** TAB's dev split lists each document once per annotator, and
  `build_v2.tab_paragraphs()` doesn't dedupe by `doc_id`. The 100 TAB
  records are only **26 distinct texts** (one appears 9 times under
  different ids and tenants). PUR's ablation filter and CTLR-protected's
  content-based check both handle this correctly. Class A's effective
  size is still much smaller than its count suggests, and any metric
  that counts per record id (e.g. `ctlr()`) over-weights those few
  paragraphs. Fix: add a `seen_doc_ids` guard in `tab_paragraphs`, then
  rebuild.

## 5. Open decisions needing a team call, not more code

- The still-unconfirmed sign-offs from the Evaluation Plan doc: whether
  MemBench/AgentLeak are actually available, the adversary scope decision
  (needed for ESR step 1 above), and which conditions are actually in
  budget.
- The sweep interval/runtime tradeoff - correct but slow at 30 days: fine
  for a final run, probably too slow for iterating on metric code.
- CTLR's exact definition of "leaked" (§4 above).
