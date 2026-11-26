"""Unit tests for reaper.classify — pure rules, no I/O."""
from datetime import datetime, timezone

import pytest

from reaper.classify import Class, classify, is_stale


def test_six_flags_match_expected_classes(six_flag_world):
    """The 6 demo flags from CONTRACT.md classify exactly as the table says."""
    features, states, expected = six_flag_world
    for f in features:
        result = classify(f, states[f.id], f.ref_count)
        assert result == Class(expected[f.name]), \
            f"{f.name}: expected {expected[f.name]}, got {result.name}"


def test_ref_count_zero_always_unused(six_flag_world):
    features, states, _ = six_flag_world
    import types as _t
    for f in features:
        # zero code refs -> UNUSED regardless of state (checked first, wins)
        zero = _t.SimpleNamespace(
            id=f.id, code_name=f.code_name, name=f.name, seeded_name=f.seeded_name,
            default_enabled=f.default_enabled, ref_count=0)
        assert classify(zero, states[f.id], 0) is Class.UNUSED


def test_empty_env_map_refs_positive(six_flag_world):
    """No environments at all: no env is 'disabled everywhere' -> ACTIVE (refs>0)."""
    features, _, _ = six_flag_world
    assert classify(features[0], {}, 3) is Class.ACTIVE
    # ... but zero refs still wins (unused precedence)
    assert classify(features[0], {}, 0) is Class.UNUSED


def test_single_env_enabled(six_flag_world):
    f, _, _ = six_flag_world
    assert classify(f, {"dev_key_1": True}, 3) is Class.ROLLED_OUT
    assert classify(f, {"dev_key_1": False}, 3) is Class.DEAD


def test_mixed_states_active():
    import types
    f = types.SimpleNamespace(id=5, code_name="fastShipping", name="fast_shipping",
                              seeded_name="fast_shipping", default_enabled=True, ref_count=3)
    assert classify(f, {"dev": True, "prod": False}, 3) is Class.ACTIVE
    assert classify(f, {"dev": False, "prod": True}, 3) is Class.ACTIVE


def test_stale_is_reporting_modifier_not_class_changer():
    """stale_days/last_change_ts must not change the 4 classes."""
    import types
    f = types.SimpleNamespace(id=3, code_name="legacyDiscountBanner",
                              name="legacy_discount_banner",
                              seeded_name="legacy_discount_banner",
                              default_enabled=False, ref_count=3)
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    nowish = datetime(2026, 11, 25, tzinfo=timezone.utc)
    states = {"dev": False, "prod": False}
    assert classify(f, states, 3) is Class.DEAD
    assert classify(f, states, 3, stale_days=30, last_change_ts=old) is Class.DEAD
    assert classify(f, states, 3, stale_days=30, last_change_ts=nowish) is Class.DEAD


def test_stale_helper():
    now = datetime(2026, 11, 26, tzinfo=timezone.utc)
    assert is_stale(datetime(2020, 1, 1, tzinfo=timezone.utc), stale_days=30, now=now) is True
    assert is_stale(datetime(2026, 11, 25, tzinfo=timezone.utc), stale_days=30, now=now) is False
    # stale_days=0: only "changed within the last 0 days" (i.e. in the future) is not stale
    assert is_stale(datetime(2026, 11, 26, tzinfo=timezone.utc), stale_days=0, now=now) is True
    # no known change time -> treat as stale-unknown -> not stale (reporting modifier only)
    assert is_stale(None, stale_days=30, now=now) is False
