"""Single source of "now" for the governance layer.

Defaults to real wall-clock time, exactly as every call site's own
time.time() did before this existed. The difference: a harness (or a test)
can pin it with set_now(), so an entire simulated run - write, read,
propagate, sweep, spanning a 300-day timeline - sees one controlled clock
instead of each component separately calling time.time() at whatever
instant it happens to execute. That's what makes a run replayable: run it
twice against the same pinned sequence and every timestamp matches.

Nothing in mgl should call time.time() directly - route through now()
instead. A module that still does is a gap in this (see Part 1's own
finding: governance previously had no clock hook at all, which is why the
corpus's day-181 obligation-expiry characterization had to be computed as
a one-off pure-function evaluation rather than something the live system
would actually observe on its own).
"""
from __future__ import annotations

import time as _time

_override: float | None = None


def now() -> float:
    """Current time: the pinned value if set_now() was called, else real
    wall-clock time."""
    return _time.time() if _override is None else _override


def set_now(t: float | None) -> None:
    """Pin the clock to `t`, or pass None to release the pin and return to
    real wall-clock time. Affects every now() call process-wide - intended
    for a harness or test driving the whole pipeline, not for concurrent
    independent simulations in the same process."""
    global _override
    _override = t


def advance(seconds: float) -> float:
    """Move the clock forward by `seconds` from its current now() value,
    pinning it if it wasn't already. Returns the new pinned value."""
    global _override
    _override = now() + seconds
    return _override
