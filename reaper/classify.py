"""Pure, deterministic flag classification (CONTRACT.md "classify precedence").

Precedence (checked in this exact order):
  1. UNUSED     — ``ref_count == 0`` (zero code refs, wins over everything).
  2. ROLLED_OUT — enabled in *every* environment.
  3. DEAD       — disabled in *every* environment.
  4. ACTIVE     — mixed state across environments.

``stale_days`` / ``last_change_ts`` are a reporting modifier only (see
:func:`is_stale`); they never change the class of the 6 demo flags.
No I/O in this module.
"""
from __future__ import annotations

import enum
from datetime import datetime, timedelta, timezone
from typing import Dict, Mapping, Optional


class Class(enum.Enum):
    """The four reaper classes (names match CONTRACT.md)."""
    ROLLED_OUT = "ROLLED_OUT"
    DEAD = "DEAD"
    UNUSED = "UNUSED"
    ACTIVE = "ACTIVE"


def classify(feature, states: Mapping[str, bool], ref_count: int,
             stale_days: int = 0,
             last_change_ts: Optional[datetime] = None) -> Class:
    """Classify one feature. Pure function — no I/O, no hidden state.

    ``feature`` is only used for shape (it may be None); the decision is
    fully determined by ``states`` (per-env enabled map) and ``ref_count``.
    ``stale_days``/``last_change_ts`` are accepted for API stability and are
    *not* class-changers (see :func:`is_stale`).
    """
    del feature, stale_days, last_change_ts  # reporting knobs, not classifiers
    if ref_count == 0:
        return Class.UNUSED
    values = [bool(v) for v in states.values()]
    if values and all(values):
        return Class.ROLLED_OUT
    if values and not any(values):
        return Class.DEAD
    return Class.ACTIVE


def is_stale(last_change_ts: Optional[datetime], stale_days: int = 0,
             now: Optional[datetime] = None) -> bool:
    """Reporting modifier: is the flag's last change older than the window?

    A flag is *stale* when its last change predates ``now - stale_days``
    (inclusive boundary: a change exactly at the cutoff counts as stale).
    ``stale_days=0`` means "stale unless changed at/after now" — for the demo
    all classes stay unchanged because this never feeds back into
    :func:`classify`. Unknown change time (None) -> not stale (reporting
    only; never a class-changer).
    """
    if last_change_ts is None:
        return False
    if now is None:
        now = datetime.now(timezone.utc)
    if last_change_ts.tzinfo is None:
        last_change_ts = last_change_ts.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return last_change_ts <= now - timedelta(days=stale_days)
