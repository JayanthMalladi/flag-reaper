"""String-level unit tests for codemod.py.reap_py (no demo-app needed).

Covers the 3 canonical flag patterns (CONTRACT.md "Concrete pattern examples")
x 2 inline values, plus idempotence and no-churn guarantees.
"""
import pytest

from codemod.py import reap_py

# Canonical shapes from CONTRACT.md, in a plausible module.
PY_SRC = (
    'from pyapp.flags import flags\n'
    '\n'
    '\n'
    'def ship_days():\n'
    '    discount = discounted if flags.get("loyaltyPoints") else base\n'  # L_TERNARY
    '    price = 100\n'                                                    # L_PRICE
    '    if flags.get("fastShipping"): return "2-day"\n'                   # L_IF
    '    else: return "5-day"\n'                                            # L_ELSE
    '    if not flags.get("legacyDiscountBanner"): return None\n'         # L_GUARD
    '    text = render_banner(price, discount)\n'                          # L_TEXT
    '    return text\n'                                                     # L_RETURN
    '\n'
    '\n'
    'def keep_untouched():\n'
    '    x = 1 + 2\n'
    '    return x\n'
)

L_TERNARY = 4
L_PRICE = 5
L_IF = 6
L_ELSE = 7
L_GUARD = 8
L_TEXT = 9
L_RETURN = 10

KEEP_UNTOUCHED = (
    'def keep_untouched():\n'
    '    x = 1 + 2\n'
    '    return x\n'
)


def _expect(replacements):
    """Apply a {line_index: replacement_or_None} map to PY_SRC (None = delete)."""
    out = []
    for idx, line in enumerate(PY_SRC.split('\n')):
        if idx in replacements:
            if replacements[idx] is not None:
                out.append(replacements[idx])
        else:
            out.append(line)
    return '\n'.join(out)


# --- pattern 1: if/else (one-line branches, canonical) -----------------------

def test_if_else_true_keeps_taken_branch():
    got = reap_py(PY_SRC, 'fastShipping', True)
    assert got == _expect({L_IF: '    return "2-day"', L_ELSE: None})
    assert KEEP_UNTOUCHED in got
    assert 'flags.get("fastShipping")' not in got


def test_if_else_false_keeps_other_branch():
    got = reap_py(PY_SRC, 'fastShipping', False)
    assert got == _expect({L_IF: '    return "5-day"', L_ELSE: None})
    assert KEEP_UNTOUCHED in got
    assert 'flags.get("fastShipping")' not in got


# --- pattern 2: ternary -------------------------------------------------------

def test_ternary_true_picks_a():
    got = reap_py(PY_SRC, 'loyaltyPoints', True)
    assert got == _expect({L_TERNARY: '    discount = discounted'})
    assert KEEP_UNTOUCHED in got
    assert 'flags.get("loyaltyPoints")' not in got


def test_ternary_false_picks_b():
    got = reap_py(PY_SRC, 'loyaltyPoints', False)
    assert got == _expect({L_TERNARY: '    discount = base'})
    assert KEEP_UNTOUCHED in got


# --- pattern 3: early-return guard -------------------------------------------

def test_early_return_true_removes_guard_keeps_fall_through():
    got = reap_py(PY_SRC, 'legacyDiscountBanner', True)
    assert got == _expect({L_GUARD: None})
    assert '    text = render_banner(price, discount)' in got
    assert '    return text' in got
    assert KEEP_UNTOUCHED in got


def test_early_return_false_collapses_body_to_return():
    got = reap_py(PY_SRC, 'legacyDiscountBanner', False)
    assert got == _expect({L_GUARD: '    return None', L_TEXT: None, L_RETURN: None})
    assert '    text = render_banner(price, discount)' not in got
    # structural blank lines between functions survive (no churn)
    assert '\n\ndef keep_untouched():' in got
    assert KEEP_UNTOUCHED in got


# --- bare references (not one of the 3 canonical shapes) ----------------------

GENERIC_PY = 'def f():\n    if flags.get("darkMode"):\n        print(1)\n'


def test_bare_reference_inlined_true():
    assert reap_py(GENERIC_PY, 'darkMode', True) == 'def f():\n    if True:\n        print(1)\n'


def test_bare_reference_inlined_false():
    assert reap_py(GENERIC_PY, 'darkMode', False) == 'def f():\n    if False:\n        print(1)\n'


# --- idempotence + no-churn ----------------------------------------------------

ALL = [
    ('fastShipping', True), ('fastShipping', False),
    ('loyaltyPoints', True), ('loyaltyPoints', False),
    ('legacyDiscountBanner', True), ('legacyDiscountBanner', False),
]


@pytest.mark.parametrize('flag,value', ALL)
def test_idempotent(flag, value):
    once = reap_py(PY_SRC, flag, value)
    assert reap_py(once, flag, value) == once
    assert flag not in once  # no references left to find


@pytest.mark.parametrize('flag,value', ALL)
def test_no_churn_unrelated_lines(flag, value):
    got = reap_py(PY_SRC, flag, value)
    assert got.startswith('from pyapp.flags import flags\n\n\ndef ship_days():\n')
    assert '    price = 100' in got
    assert KEEP_UNTOUCHED in got
    assert got.endswith('def keep_untouched():\n    x = 1 + 2\n    return x\n')


@pytest.mark.parametrize('value', [True, False])
def test_absent_flag_is_byte_identical(value):
    # Reaping a flag with zero references must not touch a single byte.
    assert reap_py(PY_SRC, 'darkMode', value) == PY_SRC
