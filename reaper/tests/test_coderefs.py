"""Tests for reaper.coderefs — scanning a source tree for flag references.

CONTRACT.md "Flag identifiers in code": the canonical identifier is the
camelCase code name used as a string literal in BOTH languages
(`flags["<codeName>"]` TS / `flags.get("<codeName>")` Py); the snake_case
seeded name is the other identifier form. `coderefs` counts occurrences of
either form across the tree.

Fixture layout (built in tmp_path, independent of demo-app), mirroring the
demo-app layout:
  tree/
    app/src/{flags,shop,routes,app}.ts   TS shop (if/else, ternary, early-return)
    app/pyapp/{flags,main}.py             Python shop
    seed_flags.py                         the ONLY file mentioning `betaWaitlist`
    node_modules/fakepkg/index.js         2 newCheckoutFlow mentions (skipped)
    dist/bundle.js                        1 newCheckoutFlow mention   (skipped)
  extra/   sibling of tree/, scanned only via extra_roots=
    lib/widget.py                         camel + snake forms

Expected counts under the main scan root (seed_flags.py excluded):
  newCheckoutFlow / new_checkout_flow      = 3  (shop.ts x2, app.ts x1)
  loyaltyPoints   / loyalty_points         = 2  (routes.ts x1, app.ts x1)
  legacyDiscountBanner / legacy_discount   = 1  (routes.ts x1)
  fastShipping    / fast_shipping          = 2  (main.py x2)
  betaWaitlist    / beta_waitlist          = 0  (only mention is in the excluded seed file)
"""
from pathlib import Path

import pytest

from reaper.coderefs import scan_flag_refs, scan_flag_refs_by_file

# ---------------------------------------------------------------- fixture files

APP_TS_FLAGS = """\
// Generic accessor: index signature only, MUST NOT name individual flags.
export const flags: { [name: string]: boolean } = {};
"""

APP_TS_SHOP = """\
import { flags } from "./flags";

// 1) if/else
export function shipWindow() {
  if (flags["newCheckoutFlow"]) { return "express"; } else { return "standard"; }
}

// 3) early-return guard
export function maybeExpress() {
  if (!flags["newCheckoutFlow"]) { return; }
  expressCheckout();
}
"""

APP_TS_ROUTES = """\
import { flags } from "./flags";

// 2) ternary
export const price = flags["loyaltyPoints"] ? 19 : 29;

// 3) early-return guard
export function banner() {
  if (!flags["legacyDiscountBanner"]) { return null; }
  return "show-banner";
}
"""

APP_TS_APP = """\
import { flags } from "./flags";

const F1 = flags["newCheckoutFlow"];
const F2 = flags["loyaltyPoints"];
export { F1, F2 };
"""

PY_FLAGS = """\
# Generic accessor: mirrors flags.ts; MUST NOT name individual flags.
flags: dict = {}
"""

PY_MAIN = """\
from .flags import flags


def ship_window():
    if flags.get("fastShipping"):
        return "2-day"
    else:
        return "5-day"


def maybe_coupon():
    if not flags.get("fastShipping"):
        return None
    return "coupon-10"
"""

SEED_FLAGS = '''\
"""Seed the 6 flags into dev+prod via the admin API. Idempotent."""

SEEDS = [
    ("newCheckoutFlow", True, True),
    ("betaWaitlist", True, False),
]
'''

NM_INDEX = """\
// dependency noise - must never be scanned
module.exports = { a: "newCheckoutFlow", b: "newCheckoutFlow" };
"""

DIST_BUNDLE = """\
// build artifact - must never be scanned
console.log("newCheckoutFlow");
"""

EXTRA_WIDGET = """\
from flags import flags

# camelCase code-name form
on = flags.get("loyaltyPoints")
# snake_case seeded-name form
off = flags.get("loyalty_points")
"""

FILES = {
    "app/src/flags.ts": APP_TS_FLAGS,
    "app/src/shop.ts": APP_TS_SHOP,
    "app/src/routes.ts": APP_TS_ROUTES,
    "app/src/app.ts": APP_TS_APP,
    "app/pyapp/flags.py": PY_FLAGS,
    "app/pyapp/main.py": PY_MAIN,
    "seed_flags.py": SEED_FLAGS,
    "node_modules/fakepkg/index.js": NM_INDEX,
    "dist/bundle.js": DIST_BUNDLE,
}


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Materialize the main fixture tree and return its root."""
    root = tmp_path / "tree"
    for rel, content in FILES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return root


@pytest.fixture
def extra(tmp_path: Path) -> Path:
    """A SEPARATE root (sibling of tree/) holding camel + snake references."""
    root = tmp_path / "extra"
    (root / "lib").mkdir(parents=True)
    (root / "lib" / "widget.py").write_text(EXTRA_WIDGET, encoding="utf-8")
    return root


# ------------------------------------------------------------------- the tests

def test_present_flag_true_ref_count(tree: Path) -> None:
    n = scan_flag_refs(tree, "newCheckoutFlow", "new_checkout_flow",
                       exclude_files=("seed_flags.py",))
    assert n == 3  # shop.ts x2 + app.ts x1; node_modules/dist/seed excluded


def test_other_present_flags_counts(tree: Path) -> None:
    excl = ("seed_flags.py",)
    assert scan_flag_refs(tree, "loyaltyPoints", "loyalty_points",
                          exclude_files=excl) == 2
    assert scan_flag_refs(tree, "legacyDiscountBanner", "legacy_discount_banner",
                          exclude_files=excl) == 1
    assert scan_flag_refs(tree, "fastShipping", "fast_shipping",
                          exclude_files=excl) == 2


def test_unused_flag_zero_under_scan_roots(tree: Path) -> None:
    # `betaWaitlist`'s only mention is in seed_flags.py, which is excluded
    # by filename, so under the scan roots it is 0 -> the "unused" class.
    n = scan_flag_refs(tree, "betaWaitlist", "beta_waitlist",
                       exclude_files=("seed_flags.py",))
    assert n == 0


def test_exclusion_mechanics_release_only_mention(tree: Path) -> None:
    # Without the exclusion the seed file's mention is visible: exactly 1,
    # proving the exclusion machinery is what drives the unused flag to 0.
    assert scan_flag_refs(tree, "betaWaitlist", "beta_waitlist") == 1
    # and excluding seed_flags.py drops even its newCheckoutFlow mention:
    assert scan_flag_refs(tree, "newCheckoutFlow", "new_checkout_flow") == 4
    assert scan_flag_refs(tree, "newCheckoutFlow", "new_checkout_flow",
                          exclude_files=("seed_flags.py",)) == 3


def test_node_modules_and_dist_are_skipped(tree: Path) -> None:
    # The 3 newCheckoutFlow mentions in node_modules/ + dist/ are never
    # counted: with seed excluded the total is exactly the 3 in app/src.
    n = scan_flag_refs(tree, "newCheckoutFlow", "new_checkout_flow",
                       exclude_files=("seed_flags.py",))
    assert n == 3
    paths = set(scan_flag_refs_by_file(tree, "newCheckoutFlow", "new_checkout_flow",
                                       exclude_files=("seed_flags.py",)))
    assert not any("node_modules" in p.parts or "dist" in p.parts for p in paths)


def test_extra_roots_are_additionally_scanned(tree: Path, extra: Path) -> None:
    main = tree / "app"
    # main/ only: routes.ts x1 + app.ts x1 (camel form)
    assert scan_flag_refs(main, "loyaltyPoints", "loyalty_points") == 2
    # main/ + extra/ : +2 more in widget.py (camel + snake form)
    assert scan_flag_refs(main, "loyaltyPoints", "loyalty_points",
                          extra_roots=(extra,)) == 4


def test_snake_case_seeded_name_counts_as_reference(tree: Path, extra: Path) -> None:
    main = tree / "app"
    per_file = scan_flag_refs_by_file(main, "loyaltyPoints", "loyalty_points",
                                      extra_roots=(extra,))
    total = sum(c for p, c in per_file.items() if p.name == "widget.py")
    assert total == 2  # camel + snake both matched in the extra root


def test_per_file_helper(tree: Path) -> None:
    per_file = scan_flag_refs_by_file(tree, "newCheckoutFlow", "new_checkout_flow",
                                      exclude_files=("seed_flags.py",))
    assert per_file == {
        tree / "app/src/shop.ts": 2,
        tree / "app/src/app.ts": 1,
    }
    assert sum(per_file.values()) == 3


def test_repeated_runs_are_deterministic(tree: Path, extra: Path) -> None:
    main = tree / "app"
    a = scan_flag_refs_by_file(main, "loyaltyPoints", "loyalty_points",
                               extra_roots=(extra,))
    b = scan_flag_refs_by_file(main, "loyaltyPoints", "loyalty_points",
                               extra_roots=(extra,))
    assert a == b
    assert sum(a.values()) == 4


def test_missing_tree_returns_zero(tmp_path: Path) -> None:
    assert scan_flag_refs(tmp_path / "does-not-exist", "x", "x") == 0
    assert scan_flag_refs_by_file(tmp_path / "does-not-exist", "x", "x") == {}
