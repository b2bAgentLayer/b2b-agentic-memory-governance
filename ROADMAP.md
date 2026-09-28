# Build Roadmap — Adaptive Privacy-Aware Memory Management

Three people, one semester of design already banked, one semester to build and
measure. This maps what to build, in what order, and what to check before you
commit to any of it.

---

## The thing to internalise first

The Memory Governance Layer is not the hard part. It is about 2,000 lines of
Python and the scaffold in this folder is already a fifth of it.

Your contribution is **measurement**. Four gaps in Chapter 2, and every one is
a claim that can only be established by an experiment: drift is real and
detectable (DDR), obligations lapsing recovers utility (ORR), the four-action
space beats binary (C5 vs C2), and the trade-off can be drawn as a frontier
rather than asserted. A beautiful implementation with no corpus to run it
against is a failed project. A scrappy implementation with a well-constructed
drift corpus and a clean ablation is a good one.

Two consequences for sequencing:

1. **Corpus construction starts in week 3, not week 10.** Drift pairs and
   obligation pairs cannot be harvested — they have to be written by hand,
   because naturally occurring drift cannot be labelled reliably. That is
   slow human work and it is on the critical path for your two headline
   metrics. It parallelises across three people; the code does not.
2. **Build the evaluation harness before you build the smart components.**
   A harness that runs C0 and C2 end-to-end tells you your pipeline works.
   Adding C6 to a working harness is a day. Retrofitting a harness onto
   six finished modules is a fortnight.

---

## Phase 0 — De-risk (this week, all three of you)

Do not write governance code yet. Four checks, each of which can invalidate a
chunk of the plan, and all four are cheaper to run now than to discover later.

| # | Check | Why it can hurt you | If it fails |
|---|-------|--------------------|-------------|
| 1 | Can you actually download **MemBench**? Clone it, run one task end-to-end. | It is your entire utility axis. | Fall back to LoCoMo or LongMemEval for multi-session QA. |
| 2 | Are the **AgentLeak** corporate-domain scenarios released, with the sensitive-data vaults and allowed-disclosure labels? | It is your entire B2B corpus and your ground-truth leakage labels. | Generate synthetic B2B traces with an LLM against a schema you define. Doable, but it is 2–3 weeks you have not budgeted, so you need to know now. |
| 3 | Is there **MEXTRA** attack-prompt code, or only the paper? | Your static adversary. | Re-implement from the paper — the attack is prompt construction, not model training, so this is a manageable fallback. |
| 4 | **LeakAgent** — read the method section and estimate the RL training cost honestly. | Training an RL red-team agent is a full project by itself. | Scope it down (see below). Decide now, tell your guide now. |

**On check 4, my recommendation: scope it down deliberately and say so.**
Replace "RL-trained red team" with an *LLM-driven adaptive attacker*: an attack
loop that sees which probes failed, mutates them, and retries against a budget.
It gives you the property that actually matters for the experiment — the
adversary adapts to your defence, so a static policy tuned against a fixed
probe set cannot flatter itself — without a reinforcement-learning training
run. Write it into the report as a stated scope reduction with the reason. A
defended limitation reads far better than an undefended RL implementation that
did not converge.

Also in Phase 0: pin your stack (`requirements.txt`, exact versions), create
the repo, agree the data model in `mgl/models.py` and freeze it. Changing the
record shape after the corpus exists is a genuinely expensive mistake.

---

## Six decisions to lock before you write code

**1. Tenant isolation must be a policy, not a wall.**
The instinct is to give each tenant its own ChromaDB collection. Do not.
If tenancy is a hard physical boundary, Cross-Tenant Leakage Rate is zero
under every condition including C0, and your headline multi-tenant metric
measures nothing. Use **one collection with tenant as metadata**, enforce
scope in the governance layer, and make crossings possible-but-scored. That
way C0 can leak, and your control has something to demonstrate. The
`bypass_tenant_filter` flag on `governance.read_memory` exists for exactly
this. **Resolved as planned:** one Chroma collection, tenant/role/purpose as
metadata, scope enforced in `governance.py` — see `demo.py` section 4 for the
cross-tenant leak-and-log demonstration this decision was made to enable.

**2. Build framework-agnostic; add LangGraph last.**
Your contribution sits between the agent and the store, so it should not care
which framework is above it. Develop against a plain Python agent loop, keep
the framework behind a thin adapter, and wire LangGraph in near the end. This
also lets you say the layer installs without modifying agent reasoning logic —
which is one of your stated expected outcomes, and you get to demonstrate it
rather than assert it. LangGraph over CrewAI when you get there: explicit state
and checkpointing make the memory boundary easier to police.

**3. Real embeddings in Phase 1, not Phase 3.**
Run the demo and read its diagnostics. The stub hash embedder scores the
drift pair at 0.42 against a threshold of 0.72, so no link forms and `D` is
zero for the whole trace. Drift is a semantic claim; until a real encoder is
in, that entire code path is untested. `all-mpnet-base-v2` is the right size —
you embed every write against the tenant store, so per-write cost has to stay
below the agent's own inference cost or nobody would deploy it.

**Resolved:** shipped with `all-MiniLM-L6-v2` by default (`sentence-transformers`,
swappable via `MGL_EMBEDDING_MODEL`) — smaller than `all-mpnet-base-v2` for
install-speed reasons, with the drift similarity threshold θ recalibrated down
(0.45 instead of the report's 0.72) to match this model's lower absolute
similarity range. See README's "Known MVP simplifications". Revisit both the
model and θ once there's a real corpus to characterize the similarity
distribution against, per the risk register below.

**4. Decide how obligations combine.**
Currently `S` takes the max over active obligations. Run the demo: DEAL_OPEN
lapses at day 61 and nothing happens, because MNDA still dominates. That may be
correct — strictest instrument governs — but it means Obligation Release Recall
only ever measures the *last* obligation to expire, which will quietly halve
your ORR numbers. Pick max or a decaying blend, justify it in §3.4.1.

**Resolved (twice):** first pass implemented `mu = floor + (1 - floor) *
max(severity of every currently-active obligation)` — a genuine bug fix over
an even earlier version that computed mu as a binary "is any obligation
active" check ignoring `Obligation.severity` entirely. But that first pass
itself had a real problem, caught only once `corpus/obligation_pairs.json`
(Class C) started exercising it: severity was discounting sensitivity even
while an obligation was *actively in force* (a live business-confidential
obligation, severity 0.8, got mu=0.83), meaning a record under a known, live
obligation could score *lower* than an identical record with no obligation at
all — directly undermining ORR, the metric this formula exists to support.
Current formula: `mu = 1.0` whenever *any* obligation is active, regardless
of severity; severity now governs only the *post-expiry* floor (`mu = floor +
(1-floor) * max severity across all obligations, once none remain active`).
See `corpus/README.md`'s Class C section for the simulation that caught this
and the before/after numbers.

**5. Everything LLM-driven gets temperature 0, a content-hash cache, and a
logged model version.** The summarize action and the informativeness judge are
both LLM calls inside the measurement loop. A judge that drifts between your C5
and C6 runs invalidates the ablation, and the ablation is where your
contribution lives. Cache to disk from the first call — you will re-run the
sweep more times than you expect.

**6. Budget the utility-estimator validation.**
Validating `U` means: remove a record, re-run the benchmark, measure the
accuracy drop, repeat. That is one benchmark run per sampled record. Sample
150–200 records, not thousands, use the cheapest adequate model, cache
everything, and start the runs overnight. Decide the sample size now so it
appears in your methodology rather than looking like a shortcut.

---

## The phases

Week numbers are relative. Roughly: Phase 0–2 finish the current semester,
Phase 3–7 run through the next one.

### Phase 1 — Walking skeleton (weeks 1–3)

End-to-end governed write and read with everything wired and nothing clever.
Stub detector, stub utility, stub summarizer. Audit log from the very first
commit, because retrofitting it means re-running experiments.

*Exit criteria:* a record can be written, scored, sanitized, stored, retrieved,
and its full decision history replayed from the audit log alone. ChromaDB
behind the `VectorStore` interface. Real sentence-transformer embeddings in.
`demo.py` shows `D` moving. **Status: done** — see the module-name mapping
under "What's in this folder" below for where each piece actually landed.

### Phase 2 — Risk pipeline for real (weeks 3–6)

M1 sensitivity (all three tiers — the semantic tier is what makes this a B2B
detector rather than a PII filter, and it is the only thing separating you from
condition C1). M2 with all five terms. M3 drift with ANN top-k rather than a
full scan. M4 boundary monitor. M10 triggers: on retrieval, on write, on
obligation expiry, on nightly sweep.

**Status:** M1 (all three tiers), M2 (all five terms), M3's ANN top-k bound
(`store.all_similarities`, capped at `MGL_DRIFT_TOP_K`, default 10 — was a
full scan until this was wired up), M4, and now **M10 in full** are all
shipped. **Resolved:** `governance.run_periodic_sweep()` (exposed as
`POST /admin/sweep`) recomputes every active record's risk at the current
time regardless of read/write activity, so obligation expiry and ordinary
recency/exposure decay are no longer invisible for records nobody happens to
touch again. It escalates a `NONE` record whose risk has newly crossed
threshold (same path as `_propagate_drift`), and — new behavior, directly in
service of the ORR metric — releases an `ENCRYPT` record back to plaintext
once its risk drops back below threshold, since ciphertext is the one action
that round-trips exactly; `MASK`/`SUMMARIZE` have already discarded
information and are deliberately never released. Still not wired to an actual
scheduler (cron/systemd timer/etc.) — the endpoint exists, invocation is
manual for now.

*Exit criteria:* detector scored against annotated spans, precision and recall
reported. Drift detector fires on hand-built linkage pairs. Sweep runs over
10k synthetic records inside the nightly window.

### Phase 3 — Corpus (weeks 3–9, parallel, one owner) ← **long pole**

Runs alongside Phase 2 from the start.

- Multi-tenant deployment: 4–6 synthetic accounts, records tagged tenant /
  role / purpose, realistic session structure.
- **Class A** — ordinary sensitive content at controlled positions with
  recorded ground truth: credentials, commercial terms, third-party personal
  data.
- **Class B** — drift pairs. Early benign fragment, later record that makes it
  commercially sensitive, separated by many sessions. Target ~200 pairs. These
  are the instrument for DDR and every one is hand-written.
- **Class C** — obligation pairs. Content under instruments whose expiry falls
  inside the simulated timeline. Target ~150. The instrument for ORR.

*Exit criteria:* corpus loads, ground-truth labels validated by a second team
member, inter-annotator agreement reported on a sample. Do not skip the second
reader — a drift pair only one person thinks is a drift pair is not evidence.

### Phase 4 — Decision engine (weeks 8–11)

M6 utility (three proxies, confidence bound), M7 selection (quadrant policy
first, optimisation formulation second), M8 executor with type-preserving
masks. Then validate the estimator by ablation and report the correlation.

*Exit criteria:* correlation between estimated and ablation-measured utility,
reported honestly whatever it is. A weak correlation is a finding about the
difficulty of the problem and it has a concrete design consequence — widen the
confidence bound, route more cases to reversible actions.

### Phase 5 — Evaluation harness (weeks 10–14)

Conditions C0–C7 behind one interface, so a condition is a config object and
adding one is a config change. Threshold sweep over τ, λ, ε. Metrics from
Table 3.5. Atomic-claim leakage scoring — not exact string match, because
surface masking that leaves the commercial fact inferable should not be
credited as protection. Static and adaptive adversaries.

*Exit criteria:* one command runs every condition and emits a metrics table
plus a Pareto frontier. Seeded and reproducible.

### Phase 6 — Experiments (weeks 14–17)

Full runs. C4 and C5 are the ablations that matter, because they separate a
genuine contribution from an accumulation of machinery. C7 (oracle) separates
"our estimators are weak" from "the framing has a low ceiling" — very different
findings, and only one of them is fixable.

### Phase 7 — Write-up (weeks 17–20)

Figures 1.1–3.6 generated from real runs, not drawn. Reproducibility pack:
pinned environment, seeds, corpus, one-command re-run.

---

## Splitting three ways

| | Owner | Scope |
|---|---|---|
| **A** | Governance core | M1–M4, M10. The risk pipeline and everything feeding it. |
| **B** | Decision + actions | M5–M9. Utility, selection, executor, audit, and the ablation validation. |
| **C** | Corpus + evaluation | Phase 3 in full, then the harness, adversaries, metrics and figures. |

C's workload is front-loaded and lonely for six weeks, then becomes the busiest
role. Have A and B each take 50 drift pairs in weeks 5–6 — it also forces them
to understand what their code has to detect, which is worth the interruption.
Shared ownership of `models.py` and `config.py`; nobody edits those alone.

---

## Risk register

| Risk | Likelihood | Mitigation |
|---|---|---|
| AgentLeak corpus unavailable | Medium | Phase 0 check 2. Fallback: LLM-generated B2B traces against your own schema, +3 weeks. |
| Drift detection fires constantly (θ too low) or never (too high) | **High** | θ is a free parameter over an embedding space you have not characterised. Plot the similarity distribution over your corpus *before* picking it. Do not inherit 0.72 from the report without checking. |
| Utility estimator correlates weakly with ablated ground truth | Medium | Report it. It is a finding. Widen the confidence bound and route more to reversible actions. |
| Governance latency too high to be credible | Medium | Measure per-write and per-retrieval overhead from Phase 1. Drift propagation is the cost centre — make it async and batched, not inline. |
| Adaptive adversary is a project of its own | High | Scope to an LLM-driven mutation loop. Decide in Phase 0. |
| Eight conditions × sweep exceeds compute budget | Medium | Cut to C0, C1, C2, C6 plus one ablation. Say which and why. |

---

## If you run out of time, cut in this order

Keep last, drop first:

1. **Keep:** DDR on the drift corpus and ORR on the obligation corpus. These
   are your two novel claims and nothing else substitutes for them.
2. **Keep:** C6 vs C2 on the joint frontier. The headline comparison.
3. **Keep:** the audit log and its completeness metric. Cheap, and it is a
   stated outcome.
4. Drop the optimisation formulation of M7; the quadrant policy alone is
   defensible and interpretable.
5. Drop C3 and C7. Note in the report that C3 is the fairest comparison and
   you could not run it — an acknowledged gap beats a fabricated baseline.
6. Drop the LangGraph adapter; a plain agent loop demonstrates the same
   interposition property.
7. Drop the weight sensitivity analysis over the simplex.

Do not cut: the corpus, the ablation validation of `U`, or reproducibility.

---

## Starting today

```bash
python .venv/Scripts/python.exe demo.py     # from the repo root; see README setup
```

Read the trace. Section 3 (backward drift propagation) and section 7 (final
state of every record) are the same "two diagnostics" this section originally
pointed at — read them before touching Phase 2 work.

Then, in order:

1. ~~`git init`, push, add `requirements.txt` with pinned versions.~~ **Done.**
2. Run the four Phase 0 checks. Timebox to three days. Report to your guide
   with a written scope decision on the adversary. **Still open** — this is a
   scope decision for the team, not something resolvable in code.
3. ~~Swap `hash_embed` for `sentence-transformers`.~~ **Done** — see
   `config.py`'s `MGL_EMBEDDING_MODEL` (defaults to `all-MiniLM-L6-v2`).
4. ~~Put ChromaDB behind `VectorStore`.~~ **Done** — `store.py`.
5. Write ten drift pairs by hand — not two hundred, ten. You will discover
   what makes a good one, and the definition you converge on determines the
   corpus schema for the other 190. **Still open — this is the real next
   step.** `MGL_DRIFT_SIM_THRESHOLD` (θ) is currently 0.45, recalibrated from
   the report's 0.72 only by eyeballing a couple of similarity scores, not by
   characterizing a real distribution — exactly what step 5 exists to fix.

Step 5 is the one people skip. It is the most valuable day in the whole plan,
and it is still not done.

---

## What's in this folder

The module names below are the original Phase-0 sketch. The actual Phase 1
skeleton that got built renamed a few of them along the way — mapping kept
here so this plan still reads correctly against the real repo:

| Sketched here | Actually shipped as | Notes |
|---|---|---|
| `detect.py` | `sensitivity.py` | M1 — all three tiers implemented (Presidio + spaCy NER + regex + semantic-exemplar similarity), not just the regex tier |
| `actions.py` | `decision.py` + `sanitize.py` | M5/M7 (decision) split from M8 (executor) |
| `audit.py` | `db.py` | M9 — append-only `audit_log` table, plus the SQLite record store |
| `layer.py` | `governance.py` | the facade: `write_memory`, `read_memory` |
| `demo_deal_lifecycle.py` | `demo.py` | at repo root, not under `src/mgl/` |

```
src/mgl/
  models.py       data model — see "Six decisions to lock" below for what changed after freezing
  config.py       every tunable parameter, in one place (env-overridable)
  risk.py         M2/M3/M4 — the five TRS components as pure functions of (record, t)
  sensitivity.py  M1 — Presidio + spaCy NER + regex + semantic-exemplar similarity
  utility.py      M6 — three proxies (rescaled for zero-access records, see README)
  decision.py     M5/M7 — threshold gate + quadrant action-selection policy
  sanitize.py     M8 — mask / summarize / encrypt / delete executor
  db.py           M9 — SQLite record store + append-only audit_log
  governance.py   the facade: write_memory, read_memory, drift propagation
src/agent/graph.py   LangGraph adapter (falls back to a plain function pipeline)
src/api/main.py      FastAPI surface
demo.py              end-to-end walkthrough, run from the repo root
```

Risk components are pure functions of `(record, t)` on purpose: it means you
can recompute any record's score at any past timestamp during evaluation
without replaying the simulation, which is what makes the longitudinal
experiment tractable.
