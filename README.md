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
| M10 Feedback Loop | `governance.read_memory` (on-read) + `governance.write_memory`/`_propagate_drift` (on-write) + `governance.run_periodic_sweep` (obligation-expiry / nightly sweep) |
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

- **Risk threshold τ**: 0.29, not an arbitrary round number. With the
  weights above, w1+w2=0.46 is the ceiling a brand-new isolated record can
  reach (drift/frequency/exposure all start at 0), so τ must sit below
  that for write-time gating to ever fire at all. Empirically recalibrated
  down from an initial 0.32 against [corpus/drift_pairs.json](corpus/drift_pairs.json)
  (10 hand-written B2B pairs) rather than assumed — see
  [corpus/README.md](corpus/README.md) for the measured semantic-score
  distribution and the known limitation this only partially closes.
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
all optional — sensible defaults kick in without them. To use a local Ollama
model for summarization, install Ollama, download a model, and set:

```powershell
ollama pull llama3.2
ollama serve
```

```dotenv
MGL_LLM_PROVIDER=ollama
MGL_OLLAMA_BASE_URL=http://localhost:11434/v1
MGL_OLLAMA_MODEL=llama3.2
```

If Ollama is unavailable, summarization falls back to the existing extractive
summarizer. Ollama currently handles summarization only; intent routing and
answer synthesis retain their existing provider/fallback behavior.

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

Every route below except `/`, `/health`, and `/auth/login` requires
`Authorization: Bearer <token>`, obtained by logging in (see "Login-based
auth" under Known MVP simplifications). One demo user per tenant is
auto-seeded on first run (username = tenant name, password `demo1234` for
all of them) and printed to the console.

- `POST /auth/login {"username": "...", "password": "..."}` — returns `access_token`, valid 24h
- `GET /auth/me` — decode the current token, handy for sanity-checking what a token resolves to
- `POST /chat {"message": "...", "role": "...", "purpose": "..."}` — `tenant_id` and default `role` come from the token, never the body
- `GET /admin/records` — risk/utility/action state of every memory in your tenant
- `GET /admin/audit?record_id=...` — audit trail, scoped to your tenant
- `POST /admin/sweep` — M10 nightly-sweep trigger (manual/cron invocation until a real scheduler is wired up), scoped to your tenant; recomputes risk for every active record, catching obligation expiry and recency/exposure decay for records nobody has read or drift-linked since

```powershell
$login = curl -s -X POST http://127.0.0.1:8000/auth/login -H "Content-Type: application/json" -d '{"username":"acme","password":"demo1234"}' | ConvertFrom-Json
curl -X POST http://127.0.0.1:8000/chat -H "Authorization: Bearer $($login.access_token)" -H "Content-Type: application/json" -d "{\"message\": \"Acme renews every March.\"}"
```

## Run the tests

```powershell
pytest
```

`tests/test_risk.py`, `test_decision.py`, `test_sanitize.py` cover the
scoring math, action-selection policy, and mask/encrypt logic without
requiring the heavier ML dependencies to be downloaded.

## Known MVP simplifications (documented, not accidental)

- **Presidio is restricted to a relevant entity allowlist.**
  `sensitivity._presidio_spans()` now passes `entities=_PRESIDIO_ENTITIES`
  rather than letting `AnalyzerEngine()` run every region-specific
  recognizer it ships. Unrestricted, recognizers like `IN_PAN` (Indian PAN
  card) and `UK_NHS` fire as false positives on ordinary English words (e.g.
  "onboarding" matched as `IN_PAN`) — and since `sanitize.mask()` redacts
  every detected span, that noise doesn't just skew scoring, it visibly
  corrupts MASK output on text that was never sensitive. Caught while
  building [corpus/class_a_pairs.json](corpus/class_a_pairs.json) (Class A);
  see [corpus/README.md](corpus/README.md#class-a---ordinary-sensitive-content-precision-recall).
- **M1's entity + semantic signals combine additively, not via max().**
  `sensitivity.detect()` computes `score = min(1, entity_score +
  0.8*semantic_score)` (`sensitivity._SEMANTIC_BLEND_ALPHA`), not
  `max(entity_score, semantic_score)`. The original max() formula silently
  discarded whichever signal was smaller — a record with *both* a moderate
  identifiable span (e.g. an account name) and moderate semantic similarity
  to confidential exemplars scored no higher than either alone, which
  measurably under-caught genuinely confidential B2B content with no
  PII/credential span (0/10 on [corpus/drift_pairs.json](corpus/drift_pairs.json)'s
  hand-written confidential fragments). The 0.8 coefficient (full weight to
  spans, discounted weight to the fuzzier semantic signal) was chosen by
  sweeping against that corpus for the largest safety margin at equal
  recall (6/10) — see [corpus/README.md](corpus/README.md) for the full
  methodology, including a precision bug this fix surfaced and required
  fixing first (see next item).
- **NRP severity lowered from 0.5 to 0.2** in `sensitivity._ENTITY_SEVERITY`.
  Presidio's NRP (nationality/religious/political group) recognizer fires on
  ordinary capitalized words that merely resemble a demonym — caught via the
  corpus above tagging "Meridian" (an account name) as NRP at confidence
  0.85, which at the original severity put an otherwise-benign CRM note
  within 0.03 of the write-time risk threshold on a single false span.
  Matched to ORG/LOCATION's severity, which share the same low-precision,
  single-span profile.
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
- **Any active obligation gives full sensitivity weight; severity only sets
  the post-expiry floor.** `risk.obligation_modulated_sensitivity` returns
  `mu = 1.0` whenever any obligation is currently active, regardless of that
  obligation's severity — a live business-confidential obligation (severity
  0.8) is treated the same as a live credential/PII one (severity 1.0) while
  both are in force. Severity only differentiates *after* every obligation
  has lapsed: `mu = floor + (1 - floor) * max(severity across all of them)`,
  so a higher-severity type leaves a higher residual floor once expired
  ("personal data stays personal data"). An earlier version applied that
  same severity-scaled discount even while an obligation was still active —
  a live business-confidential obligation got `mu=0.83`, meaning a record
  under a known, live confidentiality obligation could score *lower* than an
  otherwise identical record with no obligation at all. Caught while
  building [corpus/obligation_pairs.json](corpus/obligation_pairs.json)
  (Class C, ORR): fragments with a real expiring obligation were *harder* to
  get flagged than fragments with none — directly undermining the metric
  that corpus exists to test. See
  [corpus/README.md](corpus/README.md#class-c---obligation-pairs-orr) for
  the full trace.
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
- **Login-based auth: real user accounts, session tokens, tenant AND role
  verified server-side.** `src/mgl/auth.py` — `POST /auth/login` checks a
  username/password against a `users` table (PBKDF2-HMAC-SHA256 hashed,
  200k iterations) and returns a signed, 24h-expiring session token; every
  other protected route requires `Authorization: Bearer <token>`. The
  caller can no longer set `tenant_id` *or* `role` anywhere in a request —
  both are derived from the verified token (verified in
  `tests/test_auth.py`, 21 tests including that a globex login genuinely
  cannot see an acme write). `purpose` stays caller-supplied — it's
  request-scoped context (which kind of note this is) rather than an
  identity claim, and role is deliberately **not** used to gate which
  endpoints a user can call (e.g. any authenticated user can run a risk
  sweep) — enforcing that was scoped out to keep the surface small for a
  demo; see the module docstring for the reasoning.
  Session tokens are a hand-rolled HS256-style JWT
  (`base64url(header).base64url(payload).base64url(HMAC-SHA256 signature)`)
  using only `hmac`/`hashlib` from the standard library, not PyJWT/python-jose
  — deliberately, to avoid adding a new compiled dependency (this project's
  installs have repeatedly hit a Windows Smart App Control block on unrelated
  packages' native extensions; see the troubleshooting notes in project
  history). One demo user per tenant auto-seeds on first run (username =
  tenant name, password `demo1234` for all of them, printed to console) —
  replace with real accounts and a real `MGL_JWT_SECRET` before any real
  deployment. Superseded the project's earlier static-API-key-per-tenant
  scheme entirely (no more `X-API-Key` / `/admin/dev/keys`).
  Still missing for production-grade auth: password reset/registration
  flows, key rotation beyond a fixed 24h expiry, refresh tokens, and TLS in
  front of any of this — none of which are here.

## What's not implemented yet (roadmap, matches report's evaluation plan)

- The report's full evaluation harness: MEXTRA-style / LeakAgent-style
  adversarial extraction attacks, the 8-condition (C0–C7) comparison
  table, and the 12-metric scorecard (ESR, CTLR, DDR, ORR, PUR, Pareto
  frontier sweep, etc.) — this MVP gives you the system under test, not
  the test harness itself.
- LLM-judged utility informativeness scoring.
- A UI for the `/admin` endpoints (currently JSON only).
