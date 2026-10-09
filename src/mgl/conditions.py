"""Named evaluation conditions C0-C7 (C3 deliberately cut, see ROADMAP.md
and the Evaluation Base build plan).

A Condition is a bundle of toggles layered on top of production defaults.
`C6` (and the default Condition() with no args) must reproduce today's
production behavior exactly - there is no separate golden-file artifact
for this; the existing pytest suite (all of which calls write_memory/
read_memory without a condition argument) serves that role, and
tests/test_conditions.py additionally asserts C6's toggles equal the
dataclass defaults field-by-field.

Two decisions resolved here rather than left open:

- C2 and C5 are the same condition. The build plan gave them separate
  names ("C2: binary action space, the prior design" vs. "C5: four-action
  vs. binary ablation"), but a binary action space with everything else at
  production defaults IS that ablation - there's no second thing to build.
  C5 is a plain alias for C2, not a second definition that could drift out
  of sync with it.
- C0 is "protection off", not just a restricted action space. Content is
  still stored and retrievable (CTLR needs this - there must be something
  for a cross-tenant read to leak), but sensitivity detection, risk
  scoring, and sanitization never run at all. governance.write_memory
  checks `condition.protection_enabled` as an early branch, before any of
  the other toggles are consulted.

Known scope limit, stated rather than silently missing: C7's oracle
override only applies to the record being written (governance.write_memory
accepts oracle_sensitivity/oracle_utility). Backward drift propagation
re-evaluates OLD records using whatever condition was active when THEY
were written, which isn't retroactively replaced - extending oracle
support to propagation is follow-up work, not done here.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Condition:
    name: str = "C6"
    protection_enabled: bool = True   # C0=False: store raw, skip detection/risk/sanitize entirely
    semantic_tier: bool = True        # C1=False: sensitivity.detect regex+NER only, no semantic exemplars
    drift_term: bool = True           # C4=False: drift forced to 0, backward propagation never fires
    action_space: str = "four"        # C2/C5="binary": decision.select_action collapses to NONE/DELETE
    oracle: bool = False              # C7=True: caller-supplied ground truth overrides estimates (write-time only)


C0 = Condition(name="C0", protection_enabled=False)
C1 = Condition(name="C1", semantic_tier=False)
C2 = Condition(name="C2", action_space="binary")
C4 = Condition(name="C4", drift_term=False)
C5 = C2
C6 = Condition(name="C6")
C7 = Condition(name="C7", oracle=True)

ALL = {"C0": C0, "C1": C1, "C2": C2, "C4": C4, "C5": C5, "C6": C6, "C7": C7}
