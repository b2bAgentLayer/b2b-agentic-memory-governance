# B2B Agentic Memory Governance

Working MVP of the system described in the project report *"Adaptive
Privacy-Aware Memory Management for Enterprise B2B Agentic AI"* — a
governance layer that sits between an AI agent and its long-term vector
memory, and adaptively masks / summarizes / encrypts / deletes memories
based on a continuously recomputed **Temporal Risk Score**, instead of a
one-time sensitivity check at write time.

Runs fully offline (no API key required) by falling back to rule-based
intent routing and extractive summarization — set `ANTHROPIC_API_KEY` or
`OPENAI_API_KEY` in `.env` to upgrade those two pieces to an LLM.

## Architecture -> code map

| Report module | File |
|---|---|
| M1 Sensitivity Detection | [src/mgl/sensitivity.py](src/mgl/sensitivity.py) |
| M2 Temporal Risk Score | [src/mgl/risk.py](src/mgl/risk.py) |
| M3 Context Drift Detection | `risk.drift_score` + backward propagation in [src/mgl/governance.py](src/mgl/governance.py) |
| M4 Cross-Boundary Exposure Monitor | `risk.exposure_score` + boundary check in `governance.read_memory` |
| M5 Risk Decision (threshold) | [src/mgl/decision.py](src/mgl/decision.py) `needs_review` |
| M6 Utility Estimation | [src/mgl/utility.py](src/mgl/utility.py) |
| M7 Sanitization Action Selection | [src/mgl/decision.py](src/mgl/decision.py) `select_action` |
| M8 Sanitization Executor | [src/mgl/sanitize.py](src/mgl/sanitize.py) |
| M9 Audit Logger | [src/mgl/db.py](src/mgl/db.py) (`audit_log` table) |
| M10 Feedback Loop | `governance.read_memory` (recency/frequency update + recompute) |
| Orchestration (Algorithm 1) | [src/mgl/governance.py](src/mgl/governance.py) |
| Agent (LangGraph) | [src/agent/graph.py](src/agent/graph.py) |
| API | [src/api/main.py](src/api/main.py) |

The Temporal Risk Score is implemented exactly as specified in the report:

```
R(m,t) = w1*S(m,t) + w2*A(m,t) + w3*F(m,t) + w4*D(m,t) + w5*X(m,t)
```

with reference weights (0.34/0.12/0.12/0.24/0.18), a 30-day recency
half-life, and a 180-day exposure half-life seeded in
[src/mgl/config.py](src/mgl/config.py) and overridable via `.env`. Two
values are deliberately *recalibrated* from the report rather than copied
verbatim — see "Known MVP simplifications" below for why:

- **Risk threshold τ**: 0.32, not an arbitrary round number. With the
  weights above, w1+w2=0.46 is the ceiling a brand-new isolated record can
  reach (drift/frequency/exposure all start at 0), so τ must sit below
  that for write-time gating to ever fire at all.
- **Drift similarity threshold θ**: 0.45, not the report's reference 0.72
  — that value is tuned for larger embedding models; the MVP's default
  `all-MiniLM-L6-v2` produces a lower absolute similarity range.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m spacy download en_core_web_sm
copy .env.example .env
```

`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `MGL_ENCRYPTION_KEY` in `.env` are
all optional — sensible defaults kick in without them.

## Run the demo

```powershell
python demo.py
```

Walks through, against the real pipeline (no mocks): a routine memory
being stored untouched, a memory with a leaked credential being
auto-masked, **backward drift propagation** (an earlier benign-looking
note becomes sensitive once a later note links it to a confidential deal
— and gets retroactively sanitized without its own content changing), a
cross-tenant read attempt being logged and denied, and the full audit
trail.

## Run the API

```powershell
uvicorn api.main:app --reload --app-dir src
```

- `POST /chat {"message": "...", "tenant_id": "...", "role": "...", "purpose": "..."}`
- `GET /admin/records` — current risk/utility/action state of every memory
- `GET /admin/audit?record_id=...` — audit trail

## Run the tests

```powershell
pytest
```

`tests/test_risk.py`, `test_decision.py`, `test_sanitize.py` cover the
scoring math, action-selection policy, and mask/encrypt logic without
requiring the heavier ML dependencies to be downloaded.

## Known MVP simplifications (documented, not accidental)

- **Utility estimation** uses lightweight proxies (retrieval frequency,
  embedding uniqueness, a length/density heuristic) instead of the
  report's LLM-judged informativeness rubric with confidence intervals —
  kept swappable in `utility.py` so an LLM-judge scorer can be dropped in.
- **Zero-access utility is rescaled, not capped.** `retrieval_utility(0,
  n_max)` is always exactly 0 for a record that's never been read — never
  a low signal, no signal at all. Leaving that term's weight (0.4) in the
  denominator regardless would silently cap every zero-access record's
  utility at `w_uniq + w_inf = 0.6`, making the high-utility MASK/ENCRYPT
  quadrant (`>= 0.6`) almost unreachable for any first write no matter how
  unique or informative the content actually is. `utility_score` now
  redistributes that weight over uniqueness and informativeness when
  `access_count == 0`, instead of letting it act as dead weight.
- **DELETE requires real access history**, both at write time and during
  backward drift propagation (`decision.select_action(..., allow_delete=
  access_count > 0)` in `governance.write_memory` and
  `governance._propagate_drift`). A record's retrieval-frequency utility
  term is necessarily 0 until it's actually been read at least once, which
  would otherwise bias any zero-access record toward looking low-utility
  regardless of actual content — this is the report's own confidence-bound
  principle applied literally: low-confidence utility estimates should
  route to a reversible action (SUMMARIZE) instead. DELETE only becomes
  reachable once a record has had a chance to accumulate real usage
  signal, whether via a legitimate read or a later periodic re-evaluation.
- **MASK vs. ENCRYPT considers *why* content is sensitive, not just where.**
  `governance._is_diffuse` routes to ENCRYPT (not MASK) whenever
  `sensitivity.detect()`'s `semantic_dominant` flag is set — i.e.
  sensitivity was driven by contextual meaning rather than an identifiable
  span — in addition to the original span-coverage heuristic. Without
  this, a record flagged sensitive mainly by meaning but containing only a
  small, incidental span (e.g. a stray `DATE_TIME`) could be routed to
  MASK, which redacts that span and leaves the actually-sensitive wording
  untouched and stored in plain text.
- **Obligation-modulated sensitivity uses max-active-severity, not a binary
  flag.** `risk.obligation_modulated_sensitivity` computes `mu = floor +
  (1 - floor) * max(severity of every currently-active obligation)`, so a
  live severity-1.0 obligation (credential/PII) keeps mu at exactly 1.0
  while a lower-severity one (e.g. business-confidential, 0.8) only
  partially raises it — matching the module's own documented formula
  (`mu(max over obligations[severity * I(t < expiry)])`) rather than
  treating "any obligation active" as equivalent regardless of type.
- **Drift recomputation** (`governance._recompute_drift_sims`, shared by
  `read_memory` and backward drift propagation) re-embeds a record's
  *current* (possibly already-sanitized) content rather than caching the
  original embedding, since only the sanitized text is persisted. Noted as
  an approximation; a production version would keep the original
  embedding as a separate, access-controlled field. It's also ANN-bounded
  to the `MGL_DRIFT_TOP_K` nearest neighbors (default 10) rather than a
  full collection scan — per the project's build roadmap, this is the
  intended trade-off for M3 at real corpus scale, not a stopgap; revisit
  the value once there's a real corpus to characterize it against.
- **spaCy** defaults to `en_core_web_sm` (fast, small download) rather
  than the report's `en_core_web_trf`; swap via `MGL_SPACY_MODEL` in `.env`.
- **Sentence-Transformer** defaults to `all-MiniLM-L6-v2` rather than the
  report's `all-mpnet-base-v2` / `bge-large-en-v1.5`, for install speed;
  swap via `MGL_EMBEDDING_MODEL`.
- Encryption uses AES-256-**GCM** (via `cryptography`'s `AESGCM`) rather
  than naming a specific mode in the report; key is generated once and
  cached at `data/encryption.key` unless `MGL_ENCRYPTION_KEY` is set.
- No multi-tenant auth layer — `tenant_id`/`role`/`purpose` are passed
  directly by the caller (agent/API client) rather than derived from a
  verified identity token. Fine for a governance-logic demo; would need
  real authn/authz before any real deployment.

## What's not implemented yet (roadmap, matches report's evaluation plan)

- The report's full evaluation harness: MEXTRA-style / LeakAgent-style
  adversarial extraction attacks, the 8-condition (C0–C7) comparison
  table, and the 12-metric scorecard (ESR, CTLR, DDR, ORR, PUR, Pareto
  frontier sweep, etc.) — this MVP gives you the system under test, not
  the test harness itself.
- LLM-judged utility informativeness scoring.
- A UI for the `/admin` endpoints (currently JSON only).
