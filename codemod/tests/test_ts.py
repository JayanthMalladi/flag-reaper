"""String-level unit tests for codemod.ts.reap_ts (no demo-app needed).

Covers the 3 canonical flag patterns (CONTRACT.md "Concrete pattern examples")
x 2 inline values, plus idempotence and no-churn guarantees.
"""
import pytest

from codemod.ts import reap_ts

# Canonical shapes from CONTRACT.md, in a plausible module.
TS_SRC = (
    'import { flags } from "./flags";\n'
    '\n'
    'function shipDays() {\n'
    '  const discount = flags["loyaltyPoints"] ? discounted : base;\n'   # L_TERNARY
    '  const price = 100;\n'                                              # L_PRICE
    '  if (flags["fastShipping"]) { return "2-day"; } else { return "5-day"; }\n'  # L_IFELSE
    '  if (!flags["legacyDiscountBanner"]) { return null; }   // skip the rest when off\n'  # L_GUARD
    '  const text = renderBanner(price, discount);\n'          # L_TEXT
    '  return text;\n'                                          # L_RETURN
    '}\n'
    '\n'
    'export function keepUntouched() {\n'
    '  const x = 1 + 2;\n'
    '  return x;\n'
    '}\n'
)

L_IMPORT = 0
L_TERNARY = 3
L_PRICE = 4
L_IFELSE = 5
L_GUARD = 6

KEEP_UNTOUCHED = (
    'export function keepUntouched() {\n'
    '  const x = 1 + 2;\n'
    '  return x;\n'
    '}\n'
)


def _expect(replacements):
    """Apply a {line_index: replacement_or_None} map to TS_SRC (None = delete)."""
    out = []
    for idx, line in enumerate(TS_SRC.split('\n')):
        if idx in replacements:
            if replacements[idx] is not None:
                out.append(replacements[idx])
        else:
            out.append(line)
    return '\n'.join(out)


# --- pattern 1: if/else -----------------------------------------------------

def test_if_else_true_keeps_taken_branch():
    got = reap_ts(TS_SRC, 'fastShipping', True)
    assert got == _expect({L_IFELSE: '  return "2-day";'})
    assert KEEP_UNTOUCHED in got
    assert 'flags["fastShipping"]' not in got


def test_if_else_false_keps_other_branch():
    got = reap_ts(TS_SRC, 'fastShipping', False)
    assert got == _expect({L_IFELSE: '  return "5-day";'})
    assert KEEP_UNTOUCHED in got
    assert 'flags["fastShipping"]' not in got


# --- pattern 2: ternary ------------------------------------------------------

def test_ternary_true_picks_a():
    got = reap_ts(TS_SRC, 'loyaltyPoints', True)
    assert got == _expect({L_TERNARY: '  const discount = discounted;'})
    assert KEEP_UNTOUCHED in got
    assert 'flags["loyaltyPoints"]' not in got


def test_ternary_false_picks_b():
    got = reap_ts(TS_SRC, 'loyaltyPoints', False)
    assert got == _expect({L_TERNARY: '  const discount = base;'})
    assert KEEP_UNTOUCHED in got


# --- pattern 3: early-return guard ------------------------------------------

def test_early_return_true_removes_guard_keeps_fall_through():
    got = reap_ts(TS_SRC, 'legacyDiscountBanner', True)
    assert got == _expect({L_GUARD: None})
    assert '  const text = renderBanner(price, discount);' in got
    assert '  return text;' in got
    assert KEEP_UNTOUCHED in got


def test_early_return_false_collapses_body_to_return():
    got = reap_ts(TS_SRC, 'legacyDiscountBanner', False)
    # guard line becomes the return; the dead fall-through lines up to the
    # closing brace are removed; the closing brace and everything after it
    # survive byte-identical.
    assert got == (
        'import { flags } from "./flags";\n'
        '\n'
        'function shipDays() {\n'
        '  const discount = flags["loyaltyPoints"] ? discounted : base;\n'
        '  const price = 100;\n'
        '  if (flags["fastShipping"]) { return "2-day"; } else { return "5-day"; }\n'
        '  return null;\n'
        '}\n'
        '\n'
        + KEEP_UNTOUCHED
    )
    assert '  const text = renderBanner(price, discount);' not in got
    assert KEEP_UNTOUCHED in got


# --- bare references (not one of the 3 canonical shapes) ---------------------

GENERIC = 'function f() {\n  const on = flags["darkMode"];\n  console.log(on);\n}\n'


def test_bare_reference_inlined_true():
    assert reap_ts(GENERIC, 'darkMode', True) == \
        'function f() {\n  const on = true;\n  console.log(on);\n}\n'


def test_bare_reference_inlined_false():
    assert reap_ts(GENERIC, 'darkMode', False) == \
        'function f() {\n  const on = false;\n  console.log(on);\n}\n'


# --- idempotence + no-churn ---------------------------------------------------

ALL = [
    ('fastShipping', True), ('fastShipping', False),
    ('loyaltyPoints', True), ('loyaltyPoints', False),
    ('legacyDiscountBanner', True), ('legacyDiscountBanner', False),
]


@pytest.mark.parametrize('flag,value', ALL)
def test_idempotent(flag, value):
    once = reap_ts(TS_SRC, flag, value)
    assert reap_ts(once, flag, value) == once
    assert flag not in once  # no references left to find


@pytest.mark.parametrize('flag,value', ALL)
def test_no_churn_unrelated_lines(flag, value):
    got = reap_ts(TS_SRC, flag, value)
    assert got.startswith('import { flags } from "./flags";\n\nfunction shipDays() {\n')
    assert '  const price = 100;' in got
    assert KEEP_UNTOUCHED in got
    assert got.endswith('export function keepUntouched() {\n  const x = 1 + 2;\n  return x;\n}\n')


@pytest.mark.parametrize('value', [True, False])
def test_absent_flag_is_byte_identical(value):
    # Reaping a flag with zero references must not touch a single byte.
    assert reap_ts(TS_SRC, 'darkMode', value) == TS_SRC
