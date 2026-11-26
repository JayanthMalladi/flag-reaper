"""Tests for reaper.pr — PR-loop helpers (hermetic: pure helpers only; the
live git/gh layer is integration-verified separately, not in unit tests).
"""
import re

from reaper.pr import (
    reap_branch_name,
    summary_table,
    pr_body,
    REPO_NAME,
    parse_test_summary,
)


def test_branch_name():
    assert reap_branch_name("new_checkout_flow") == "reap/new_checkout_flow"
    assert reap_branch_name("legacy_discount_banner") == "reap/legacy_discount_banner"


def test_repo_name_is_the_demo_repo():
    assert REPO_NAME == "flag-reaper-demo-shop"


def test_summary_table_rows():
    rows = [
        {"flag": "new_checkout_flow", "class": "ROLLED_OUT",
         "days_stable": 0, "refs_removed": 27, "files": 3, "tests": "34/34"},
    ]
    md = summary_table(rows)
    assert "flag | class | days stable | refs removed | files | tests" in md
    assert "| new_checkout_flow | ROLLED_OUT | 0 | 27 | 3 | 34/34 |" in md
    # unknown days-stable renders as "unknown", never blank
    md2 = summary_table([{"flag": "f", "class": "DEAD", "days_stable": None,
                          "refs_removed": 5, "files": 1, "tests": "17/17"}])
    assert "| f | DEAD | unknown | 5 | 1 | 17/17 |" in md2


def test_pr_body_contains_plain_english_and_table():
    rows = [
        {"flag": "dark_mode", "class": "ROLLED_OUT",
         "days_stable": 0, "refs_removed": 28, "files": 3, "tests": "34/34"},
    ]
    body = pr_body(
        seeded_name="dark_mode",
        cls_value="ROLLED_OUT",
        rows=rows,
        days_stable=0,
        inline_value=True,
    )
    assert "dark_mode" in body
    assert "ROLLED_OUT" in body
    # plain-English summary line (the demo requirement: "plain-English summary")
    assert re.search(r"safe to reap", body, re.I)
    assert "| dark_mode | ROLLED_OUT |" in body
    # the merge contract is stated: merging archives the flag in Flagsmith
    assert "archive" in body.lower()


def test_pr_body_dead_flag_reads_as_off_everywhere():
    body = pr_body(seeded_name="legacy_discount_banner", cls_value="DEAD",
                   rows=[], days_stable=0, inline_value=False)
    assert "off in every environment" in body.lower() or "dead" in body.lower()


def test_parse_test_summary_py():
    # the real pytest tail shape
    s = "15 passed, 1 skipped in 0.42s"
    out = parse_test_summary(s, "py")
    assert out == {"passed": 15, "skipped": 1, "failed": 0, "ok": True}


def test_parse_test_summary_py_failure():
    out = parse_test_summary("12 passed, 3 failed in 0.9s", "py")
    assert out == {"passed": 12, "skipped": 0, "failed": 3, "ok": False}


def test_parse_test_summary_ts():
    # node --test t-tap-ish summary shape we emit: "pass 17" / "fail 0"
    out = parse_test_summary("# tests 17\n# pass 17\n# fail 0", "ts")
    assert out == {"passed": 17, "skipped": 0, "failed": 0, "ok": True}


def test_parse_test_summary_ts_failure():
    out = parse_test_summary("# tests 17\n# pass 8\n# fail 9", "ts")
    assert out["failed"] == 9 and out["ok"] is False


def test_test_summary_compact_form():
    from reaper.pr import test_summary_compact
    assert test_summary_compact(parse_test_summary("# tests 17\n# pass 17\n# fail 0", "ts")) == "17/17"
    assert test_summary_compact(parse_test_summary("15 passed, 1 skipped in 0.42s", "py")) == "15/15+1s"
