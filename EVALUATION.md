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

### PUR - not started. Next steps (this is the track most relevant if you're
picking up PUR/Pareto):
1. Build a loader that converts `corpus/raw/longmemeval/longmemeval_s_cleaned.json`
   (already downloaded - see `corpus/DATASETS.md`) into corpus-schema
   records. Inject some Class A/B facts into the ingested sessions - plain
   LongMemEval content has very little for sanitization to act on, so PUR
   would sit near 1 trivially otherwise.
2. Pick and pin a reader model at temperature 0. The local Ollama path
   added this session (`MGL_LLM_PROVIDER=ollama`, see `README.md`) is a
   no-API-cost candidate.
3. Run the harness twice on the same ingested corpus - once under a
   condition that sanitizes (C6), once under one that doesn't (C0) -
   answer the same questions both times with the pinned reader, compare
   accuracy.
4. Implement `pur()` in `corpus/metrics.py`.

### Pareto - not started. Next steps:
1. Depends on ESR and PUR existing - it plots their output, it doesn't
   measure anything new itself.
2. Needs a threshold sweep: multiple harness runs with different
   `MGL_RISK_THRESHOLD` / `MGL_DRIFT_SIM_THRESHOLD` env values (both
   already externally configurable, see `src/mgl/config.py`), not a single
   run.
3. Headline comparison: C6 vs. C2 across that sweep, protection (CTLR/ESR)
   on one axis, utility (PUR) on the other.
4. Implement `pareto()` in `corpus/metrics.py`.

## 5. Open decisions needing a team call, not more code

- The still-unconfirmed sign-offs from the Evaluation Plan doc: whether
  MemBench/AgentLeak are actually available, the adversary scope decision
  (needed for ESR step 1 above), and which conditions are actually in
  budget.
- The sweep interval/runtime tradeoff - correct but slow at 30 days: fine
  for a final run, probably too slow for iterating on metric code.
- CTLR's exact definition of "leaked" (§4 above).
