"""Shared real-pipeline check used by corpus build/measurement scripts.

Correction on scope: this function only replaces the duplicate between
build_v2.py's old `_would_flag_at_write` and run_drift_pairs.py's
`_check_flagged_alone` - both computed the identical isolated write-time
risk check. run_obligation_pairs.py's `_check_pair` is NOT a third copy of
this: it calls the real `governance.write_memory` and `run_periodic_sweep`
end-to-end (full action selection, encryption, sweep-driven release), which
is a materially different and more thorough check, not something to
collapse into this one.
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def flagged_alone(text: str) -> bool:
    """Would write_memory flag this text at write time, in complete
    isolation (no drift links, no access history)? Mirrors write_memory's
    own write-time TRS computation without touching the embedding backend."""
    from mgl import decision, risk, sensitivity
    from mgl.models import MemoryRecord

    now = time.time()
    sens = sensitivity.detect(text)
    record = MemoryRecord(base_sensitivity=sens.score, obligations=sens.obligations,
                           created_at=now, last_accessed_at=now)
    r = risk.temporal_risk_score(record, n_max=1, similarities_above_threshold=[], at=now)
    return decision.needs_review(r)
