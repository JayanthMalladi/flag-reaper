"""Tests for reaper.snapshots — the sqlite "stable since" store.

Ground truth (HERMES_BUILD.md, Changes after Prompt A, item 2): every `scan`
records each flag's state per environment; "stable since" is the first
snapshot with the current state. Nothing is backdated: the first observation
of a flag yields "stable since now" (0 days), and a state that changed and
came back yields the start of the CURRENT continuous run, not the first time
the value was ever seen.
"""
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from reaper.snapshots import SnapshotStore


def _t(hours: int) -> datetime:
    """A deterministic UTC timestamp offset from a fixed base."""
    base = datetime(2026, 11, 26, 0, 0, 0, tzinfo=timezone.utc)
    return base + timedelta(hours=hours)


@pytest.fixture
def store(tmp_path: Path):
    s = SnapshotStore(tmp_path / "snaps.db")
    yield s
    s.close()


def test_empty_store_has_no_stable_since(store):
    assert store.stable_since(7, {"dev": True, "prod": True}) is None
    assert store.days_stable(7, {"dev": True, "prod": True}, now=_t(10)) is None


def test_first_observation_is_stable_since_now(store):
    t0 = _t(0)
    store.record([(7, "loyalty_points", {"dev": True, "prod": False})], when=t0)
    # current run started at t0 (first observation) — no backdating
    assert store.stable_since(7, {"dev": True, "prod": False}) == t0
    assert store.days_stable(7, {"dev": True, "prod": False}, now=t0) == 0


def test_stable_since_grows_with_unchanged_state(store):
    t0, t5, t9 = _t(0), _t(5), _t(9)
    store.record([(7, "f", {"dev": True, "prod": True})], when=t0)
    store.record([(7, "f", {"dev": True, "prod": True})], when=t5)
    store.record([(7, "f", {"dev": True, "prod": True})], when=t9)
    # the continuous run began at t0 even after later confirmations
    assert store.stable_since(7, {"dev": True, "prod": True}) == t0
    assert store.days_stable(7, {"dev": True, "prod": True}, now=_t(29)) == 1  # 29h -> 1 full day
    assert store.days_stable(7, {"dev": True, "prod": True}, now=_t(53)) == 2  # 53h -> 2 full days


def test_change_and_back_resets_the_run(store):
    t0, t3, t7 = _t(0), _t(3), _t(7)
    store.record([(7, "f", {"dev": True, "prod": True})], when=t0)
    store.record([(7, "f", {"dev": False, "prod": False})], when=t3)  # flipped
    store.record([(7, "f", {"dev": True, "prod": True})], when=t7)    # back
    # current value (True/True) has only been stable since t7 — NOT t0
    assert store.stable_since(7, {"dev": True, "prod": True}) == t7
    # the flipped value's own run started at t3
    assert store.stable_since(7, {"dev": False, "prod": False}) is not None


def test_env_addressed_by_api_key_not_name(store):
    """States are keyed by environment api_key (ground truth); the store is key-agnostic."""
    t0 = _t(0)
    store.record([(1, "f", {"ek-dev": True, "ek-prod": False})], when=t0)
    assert store.stable_since(1, {"ek-dev": True, "ek-prod": False}) == t0


def test_missing_env_in_current_states_is_not_stable(store):
    """An env that was never observed can't be claimed stable -> None (unknown)."""
    t0 = _t(0)
    store.record([(1, "f", {"ek-dev": True})], when=t0)
    assert store.stable_since(1, {"ek-dev": True, "ek-prod": False}) is None


def test_persists_across_instances(tmp_path: Path):
    p = tmp_path / "snaps.db"
    s1 = SnapshotStore(p)
    t0 = _t(0)
    s1.record([(3, "f", {"dev": True})], when=t0)
    s1.close()
    s2 = SnapshotStore(p)
    assert s2.stable_since(3, {"dev": True}) == t0
    s2.close()


def test_paths_accept_str(tmp_path: Path):
    s = SnapshotStore(str(tmp_path / "snaps.db"))  # str path must work
    t0 = _t(0)
    s.record([(3, "f", {"dev": True})], when=t0)
    assert s.stable_since(3, {"dev": True}) == t0
    s.close()
