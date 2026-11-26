"""Tests for reaper.webhook — merge-detection + archive-plan helpers
(hermetic: pure functions; the live gh/Flagsmith layer is integration-tested).
"""
import json
from pathlib import Path

from reaper.webhook import (
    parse_reap_branch,
    handle_pr_event,
    plan_sync,
    ProcessedStore,
)


def test_parse_reap_branch():
    assert parse_reap_branch("reap/legacy_discount_banner") == "legacy_discount_banner"
    assert parse_reap_branch("reap/dark_mode") == "dark_mode"
    # non-reap branches are ignored (human PRs, CI, etc.)
    assert parse_reap_branch("feature/thing") is None
    assert parse_reap_branch("main") is None
    assert parse_reap_branch(None) is None
    assert parse_reap_branch("") is None


def _pr_event(action, merged, head_ref, number=1):
    return {
        "action": action,
        "pull_request": {
            "merged": merged,
            "number": number,
            "head": {"ref": head_ref, "repo": {"full_name": "o/flag-reaper-demo-shop"}},
            "base": {"ref": "main"},
        },
    }


def test_handle_pr_event_merged_reap_branch():
    out = handle_pr_event(_pr_event("closed", True, "reap/dark_mode"))
    assert out == {"seeded_name": "dark_mode", "pr": 1, "repo": "o/flag-reaper-demo-shop"}


def test_handle_pr_event_closed_but_not_merged():
    assert handle_pr_event(_pr_event("closed", False, "reap/dark_mode")) is None


def test_handle_pr_event_non_reap_branch():
    assert handle_pr_event(_pr_event("closed", True, "feature/x")) is None


def test_handle_pr_event_opened_ignored():
    assert handle_pr_event(_pr_event("opened", False, "reap/dark_mode")) is None


def test_handle_pr_event_garbage_payload():
    assert handle_pr_event({}) is None
    assert handle_pr_event({"pull_request": "oops"}) is None
    assert handle_pr_event(None) is None


def test_plan_sync_marks_only_new_merges():
    merged = [
        {"number": 1, "headRefName": "reap/dark_mode", "mergedAt": "2026-11-26T08:00:00Z"},
        {"number": 2, "headRefName": "feature/x", "mergedAt": "2026-11-26T09:00:00Z"},
        {"number": 3, "headRefName": "reap/dark_mode", "mergedAt": "2026-11-26T10:00:00Z"},
    ]
    already = {"1", "3"}
    # PR 1 (reap) already processed; PR 3 (same branch) also processed; PR 2 is not a reap branch
    todo, skipped = plan_sync(merged, already_processed=already)
    assert todo == []
    # nothing processed -> all reap-branch merges are todo
    todo, skipped = plan_sync(merged, already_processed=set())
    assert [p["number"] for p in todo] == [1, 3]
    assert all(p["headRefName"].startswith("reap/") for p in todo)


def test_processed_store_roundtrip(tmp_path: Path):
    p = tmp_path / "merged.json"
    s1 = ProcessedStore(p)
    s1.mark_processed(1, "dark_mode")
    s1.save()
    s2 = ProcessedStore(p)
    assert s2.is_processed(1)
    assert not s2.is_processed(2)
    assert s2.processed_names() == {"dark_mode"}
    # idempotent: marking the same PR twice is a no-op (keys are strings — JSON)
    s2.mark_processed(1, "dark_mode")
    assert s2.processed_numbers() == {"1"}


def test_processed_store_missing_file_is_empty(tmp_path: Path):
    s = ProcessedStore(tmp_path / "nope.json")
    assert s.processed_numbers() == set()
