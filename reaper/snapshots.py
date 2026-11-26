"""reaper.snapshots — sqlite "stable since" store (documented OSS-audit-gap workaround).

The open-source Flagsmith audit API returns zero rows on the free plan
(0-day visibility window), so "days since last change" cannot come from the
audit log. Per HERMES_BUILD.md ("Changes after Prompt A", item 2) the reaper
keeps its own snapshot store:

* every ``scan`` records the observed state of every flag in every
  environment (keyed by environment ``api_key``), with the scan wall-clock;
* "stable since" for a flag's *current* state is the first snapshot that
  matches it continuously to the present — i.e. the start of the current
  uninterrupted run, which is **never earlier than the first observation**.
  Nothing is backdated: a flag the reaper has never seen reports unknown.

The store is a single sqlite file (default: ``flag_reaper_snapshots.sqlite3``
next to the repo's ``.env``; overridable). Read-side queries are pure with
respect to the running app: the store never mutates Flagsmith.

API:
    SnapshotStore(path)
        .record(rows, when=None)     rows: iterable of (feature_id, seeded_name, {env_key: bool})
        .stable_since(feature_id, states) -> datetime | None
        .days_stable(feature_id, states, now=None, threshold_days=0) -> int | None
        .close()

``stable_since`` returns None when (a) no snapshot exists for the feature, or
(b) the given state map does not equal the most recent observation (i.e. the
flag just changed and the new run started at the last snapshot — callers that
call ``record`` first in the same scan will always find the run).
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, Mapping, Optional, Union

__all__ = ["SnapshotStore", "default_snapshot_path"]


def default_snapshot_path() -> str:
    """Repo-local default: <repo>/.flag_reaper/snapshots.sqlite3.

    Living under ``.flag_reaper/`` keeps it out of demo-app scan roots and is
    git-ignorable (the directory is added to .gitignore — it is local state,
    not source).
    """
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(repo_root, ".flag_reaper", "snapshots.sqlite3")


def _norm(states: Mapping[str, bool]) -> str:
    """Canonical, order-independent form of the per-env enabled map."""
    return json.dumps({k: bool(v) for k, v in sorted(states.items())}, sort_keys=True)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


class SnapshotStore:
    """Append-only per-scan state log + 'stable since' queries (sqlite)."""

    def __init__(self, path: Union[str, os.PathLike] = None):
        path = str(path or default_snapshot_path())
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.path = path
        self._db = sqlite3.connect(path)
        self._db.execute(
            """create table if not exists snapshots (
                 rowid      integer primary key autoincrement,
                 feature_id integer not null,
                 seeded_name text not null,
                 states     text not null,
                 recorded_at text not null)""")
        self._db.execute(
            "create index if not exists idx_snap_feature_time "
            "on snapshots(feature_id, recorded_at)")
        self._db.commit()

    # -- recording -------------------------------------------------------

    def record(self, rows: Iterable, when: Optional[datetime] = None) -> int:
        """Append one scan's observations. Returns the number of rows written.

        ``rows`` items are ``(feature_id, seeded_name, {env_key: bool})``.
        Timestamps are stored as ISO-8601 UTC; passing ``when=None`` uses the
        wall clock (the real scan time — the store never invents times).
        """
        when = when or datetime.now(timezone.utc)
        ts = _iso(when)
        n = 0
        with self._db:
            for fid, seeded, states in rows:
                if not states:
                    continue
                self._db.execute(
                    "insert into snapshots (feature_id, seeded_name, states, recorded_at) "
                    "values (?, ?, ?, ?)",
                    (int(fid), seeded, _norm(states), ts))
                n += 1
        return n

    # -- queries ----------------------------------------------------------

    def stable_since(self, feature_id: int,
                     states: Mapping[str, bool]) -> Optional[datetime]:
        """Start of the most recent continuous run of ``states`` (or None).

        Walks the feature's snapshots newest→oldest: the newest row matching
        the requested value starts that value's most recent run; consecutive
        matches belong to the same run, so scanning continues over them and
        stops at the first differing row. Works for the *current* state as
        well as past states (e.g. a value the flag had before flipping back).
        Returns None when the value was never observed.
        """
        cur = self._db.execute(
            "select states, recorded_at from snapshots "
            "where feature_id = ? order by recorded_at, rowid",
            (int(feature_id),))
        history = cur.fetchall()
        if not history:
            return None
        want = _norm(states)
        run_start: Optional[str] = None
        for stored, ts in reversed(history):
            if _norm_of_row(stored) == want:
                run_start = ts
            elif run_start is not None:
                break          # run is bounded above by a differing row
        return _from_iso(run_start) if run_start else None

    def days_stable(self, feature_id: int, states: Mapping[str, bool],
                    now: Optional[datetime] = None,
                    threshold_days: int = 0) -> Optional[int]:
        """Whole days the flag has held its most recent run of ``states``.

        ``None`` when the value was never observed (no backdating). The
        threshold argument is reserved for future stale-flag policy; it does
        not change the arithmetic (whole elapsed days via ``timedelta.days``).
        """
        since = self.stable_since(feature_id, states)
        if since is None:
            return None
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return (now - since).days

    def feature_names(self) -> Dict[int, str]:
        """{feature_id: seeded_name} for features ever recorded."""
        cur = self._db.execute(
            "select distinct feature_id, seeded_name from snapshots "
            "order by feature_id")
        return {fid: name for fid, name in cur.fetchall()}

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "SnapshotStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _norm_of_row(stored: str) -> str:
    """``stored`` is already canonical json; re-canonicalise defensively."""
    return _norm({k: v for k, v in sorted(json.loads(stored).items())})


def _from_iso(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
