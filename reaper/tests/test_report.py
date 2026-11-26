"""Tests for reaper.report — HTML report page (plain, no framework).

Ground truth (Prompt C+D step 3): one page listing flags by class, days
stable and code refs, with a Reap button that calls the same code as the CLI.
"""
import re

from reaper.report import build_report_html, FLAG_CLASSES


def test_flag_classes_are_the_four_reported():
    assert FLAG_CLASSES == ("ROLLED_OUT", "DEAD", "UNUSED", "ACTIVE")


def _rows():
    return [
        {"name": "new_checkout_flow", "feature_id": 2, "class": "ROLLED_OUT",
         "days_stable": 0, "refs": 27, "values": {"dev": True, "prod": True}},
        {"name": "legacy_discount_banner", "feature_id": 3, "class": "DEAD",
         "days_stable": 0, "refs": 28, "values": {"dev": False, "prod": False}},
        {"name": "beta_waitlist", "feature_id": 4, "class": "UNUSED",
         "days_stable": 0, "refs": 0, "values": {"dev": None, "prod": None}},
        {"name": "fast_shipping", "feature_id": 5, "class": "ACTIVE",
         "days_stable": 0, "refs": 31, "values": {"dev": True, "prod": False}},
    ]


def _reap_buttons(html):
    """The set of flag names that have a Reap button in the page."""
    return set(re.findall(r'data-reap="([^"]+)"', html))


def test_build_report_html_groups_by_class_and_shows_refs():
    html = build_report_html(_rows(), stale_days=0)
    for cls in FLAG_CLASSES:
        assert f'data-class="{cls}"' in html, f"missing section {cls}"
    assert "new_checkout_flow" in html
    assert "0d" in html
    assert "27 refs" in html
    assert "stale threshold: 0 days" in html


def test_reap_buttons_only_for_reapable_classes():
    html = build_report_html(_rows(), stale_days=0)
    assert _reap_buttons(html) == {"new_checkout_flow", "legacy_discount_banner"}
    assert "/api/reap" in html          # posts to the endpoint the CLI drives


def test_report_is_plain_and_fast_no_framework():
    html = build_report_html(_rows(), stale_days=0)
    assert "<script src=" not in html   # no framework script tags
    assert "fetch(" in html             # vanilla JS only
