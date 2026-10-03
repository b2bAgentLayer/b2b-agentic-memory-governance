# Demo & Presentation Guide

A complete script for presenting this project: what to click, what to say,
and how to handle the questions that are actually likely to come up. Built
from what's real and measured in this repo — not aspirational claims.

**Before you present**: run `uvicorn api.main:app --app-dir src --port 8001`
from the project root (with `.venv` activated), open http://127.0.0.1:8001/,
and confirm the login screen loads before your audience is watching.

---

## 1. Opening framing (30 seconds)

Say this before touching the keyboard — it sets up everything that follows:

> "This is a governance layer that sits between an AI agent and its
> long-term memory. Instead of checking sensitivity once when something is
> written, it continuously re-scores every memory over time — so something
> that looked harmless last week can get automatically flagged and
> protected once new context makes it sensitive. I'll show that actually
> happening live, not simulated."

Don't oversell novelty in the opening. Let the drift-propagation demo (step
5 below) make that case for you — it's the strongest evidence you have.

## 2. The demo script (~8 minutes)

**Step 1 — Login.**
Open the dashboard. Point at the login screen before logging in: "This is
real username/password auth with session tokens, not a shared key — I'll
come back to why that matters." Log in as `acme` (click the quick-login
button, or type `acme` / `demo1234`).

**Step 2 — Routine memory.**
Run the "Routine memory / low risk" scenario. Ordinary business content
gets stored untouched. This is the baseline — nothing interesting yet, say
so explicitly ("this is the control case").

**Step 3 — Credential leak.**
Run "Leaked credential / protection". The API key and password in that
message get auto-masked. Click the resulting record row to open the detail
drawer — show the masked content and its audit trail entry. This is M1
(detection) + M7/M8 (policy + sanitization) working together.

**Step 4 — The centerpiece: backward drift propagation.**
Run "Benign codename / first context", then immediately "Confidential link
/ drift propagation". Narrate this precisely:

> "The first note just says 'codename: Falcon' — nothing sensitive, it
> gets stored as-is. The second note reveals Falcon is a confidential
> acquisition. Watch the *first* record" — point at it in the table —
> "its action just changed from 'keep' to 'summarize', automatically,
> without anyone touching it."

Open the drawer on that first record and show the audit trail now has a
`drift_propagation` entry. This is the single most convincing moment in the
demo — slow down here.

**Step 5 — Cross-tenant isolation (the auth payoff).**
Sign out. Log in as `globex`. Run "Cross-tenant read / exposure" (asks
about Acme's API key). Show the records/audit panels: globex sees nothing
of Acme's.

> "Before this session's work, this boundary only existed by convention —
> a client could just claim to be any tenant. Now it's enforced by a
> verified login. I tested this directly: logged in as globex, tried to
> write data under acme's name in the request body, and the server ignored
> it and filed it under globex anyway."

**Step 6 — Risk sweep.**
Click "Run risk sweep". Explain: this is the scheduled recomputation pass
— it catches things like an obligation (an NDA, say) expiring on a record
nobody's touched since, without needing a read or write to trigger it.

**Step 7 — Close on the metrics panel.**
Point at the risk/action distribution and metrics row. This is a good
visual to end on — it shows the system operating over everything that's
happened in the session, not just one message.

## 3. If you have 3 minutes instead of 8

Cut to: Step 1 (login, one sentence) → Step 4 (drift propagation, this is
non-negotiable, it's your strongest evidence) → Step 5 (cross-tenant, one
sentence + the demo). Skip 2, 3, 6, 7.

## 4. The honest numbers to have ready

Don't wait to be asked — citing these unprompted signals you know exactly
where the project stands, which reads better than being caught by a
question you should have anticipated.

| Claim | Real number | Source |
|---|---|---|
| Test suite | 65/65 passing | `test_results.txt` |
| Sensitivity detection recall (hand-annotated) | 94.44% | `results_and_evaluation.md` §5.2 |
| Sensitivity detection precision | 62.16% | same |
| Drift detection | 10/10 on the hand-built corpus | same |
| Drift false-link rate | 0/180 on an unrelated-content baseline | same |
| Corpus scale | 10 Class B pairs, 8 Class C pairs, 10 Class A samples — against roadmap targets of ~200 / ~150 / more | `corpus/README.md` |

**The single most important sentence if asked "does this actually work":**
*"The mechanism is verified — drift propagation and cross-tenant isolation
both demonstrably work, live, not simulated. What's not yet done is
validating detection accuracy at real scale — right now precision/recall
numbers come from a corpus I hand-built and self-graded, which is a spot
check, not proof. That's the explicit next phase, and I know exactly what
it requires."*

## 5. Likely questions and how to answer them honestly

**"Is this novel?"**
The mechanism — retroactive re-classification of memory via semantic
drift, applied specifically to long-term agent memory — is a genuinely
interesting, non-obvious framing. Individually, the underlying techniques
(NER-based PII detection, embedding similarity, risk scoring) are
well-established elsewhere. Whether the *combination* is novel relative to
prior work is a literature question you can't fully answer without a
proper related-work comparison — say that plainly rather than overclaiming.

**"What's the accuracy?"**
Give the real numbers above. Do not round up. 62% precision sounds worse
than "it works great" but it's a defensible, specific number backed by a
real methodology you can explain — much stronger footing than a vague claim
that collapses under one follow-up question.

**"How do you know these numbers are right?"**
They came from a 10–18 example corpus I wrote and graded myself this
project — useful for catching real bugs (and it did: three separate
calibration bugs were found and fixed this way), but not a substitute for
independent validation. The real fix is already scoped: AgentLeak, a
published, professionally-labeled benchmark with 250 corporate-domain
scenarios, was confirmed available and is the actual next step — not
started yet.

**"Could this be a real product?"**
Yes, with two gaps named honestly: the detection accuracy gap above, and
the integration story (it currently wraps one specific agent framework
directly rather than sitting as middleware in front of whatever memory
store a customer already uses). Both are scoped, neither is done.

**"What was AI-assisted about this?"**
Be straightforward if asked. Say what's true: implementation, bug-finding,
calibration, test coverage, and this session's evaluation harnesses were
built with AI assistance; the underlying system design (the temporal risk
formula, the drift-propagation concept, the four-action policy) comes from
your own project report predating this work.

## 6. What not to say

- Don't claim "production-ready" or "enterprise-grade" — say "the
  mechanism works, the validation is in progress."
- Don't claim a specific precision/recall number without also stating the
  sample size it came from.
- Don't imply AgentLeak/MemBench data has already been integrated — it's
  been *found and confirmed accessible*, not yet used.
