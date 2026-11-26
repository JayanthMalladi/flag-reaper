"""Unit tests for reaper.testprune.prune_test_text (hermetic, string-level).

The pruner drops a reaped flag's now-dead-branch test lines (route assertions
+ py param rows) while leaving seam/accessor lines untouched.
"""
import reaper.testprune as tp
from reaper.testprune import prune_test_text, is_test_file


def test_is_test_file_heuristics():
    assert is_test_file("test_shop.py")
    assert is_test_file("shop.test.js")
    assert is_test_file("tests/test_shop.py")
    assert is_test_file("shop.test.ts")
    assert not is_test_file("main.py")
    assert not is_test_file("routes.ts")
    assert not is_test_file("seed_flags.py")


def test_py_route_line_for_dead_value_is_dropped():
    src = (
        'def t():\n'
        '    assert get_json("/theme", darkMode=True) == {"theme": "dark"}\n'
        '    assert get_json("/theme", darkMode=False) == {"theme": "light"}\n'
    )
    # darkMode is rolled_out -> inlined True -> dead value is False
    out = prune_test_text(src, "darkMode", dead_value=False, lang="py")
    assert 'darkMode=False' not in out
    assert 'darkMode=True' in out          # surviving branch kept
    assert out.count("assert") == 1


def test_py_route_line_for_dead_value_kept_when_surviving():
    src = (
        'def t():\n'
        '    assert get_json("/theme", darkMode=True) == {"theme": "dark"}\n'
        '    assert get_json("/theme", darkMode=False) == {"theme": "light"}\n'
    )
    # dead flag reaped -> inlined False -> dead value is True
    out = prune_test_text(src, "darkMode", dead_value=True, lang="py")
    assert 'darkMode=True' not in out
    assert 'darkMode=False' in out


def test_py_param_rows_for_dead_value_are_dropped():
    src = (
        '@pytest.mark.parametrize(\n'
        '    "newflow,loyalty,expected",\n'
        '    [\n'
        '        (True, True, 65),\n'
        '        (True, False, 75),\n'
        '        (False, True, 80),\n'
        '        (False, False, 90),\n'
        '    ],\n'
        ')\n'
    )
    out = prune_test_text(src, "newCheckoutFlow", dead_value=False, lang="py")
    assert "(True, True, 65)" in out
    assert "(True, False, 75)" in out
    assert "(False, True, 80)" not in out
    assert "(False, False, 90)" not in out


def test_ts_route_line_for_dead_value_is_dropped():
    src = (
        'test("/theme", async () => {\n'
        '  assert.deepEqual(await fetchJson(appWith({ darkMode: true }), "/theme"), { theme: "dark" });\n'
        '  assert.deepEqual(await fetchJson(appWith({ darkMode: false }), "/theme"), { theme: "light" });\n'
        '});\n'
    )
    out = prune_test_text(src, "darkMode", dead_value=False, lang="ts")
    assert 'darkMode: false' not in out
    assert 'darkMode: true' in out


def test_seam_and_accessor_lines_are_untouched():
    # Lines that merely seed the provider / read the accessor must survive —
    # they are not route lines, so they stay green after the source is reaped.
    src = (
        'def t():\n'
        '    set_provider(make_stub_provider({"darkMode": True, "legacyDiscountBanner": True}))\n'
        '    assert flags.get("darkMode") is True\n'
        '    assert get_json("/theme", darkMode=False) == {"theme": "light"}\n'
    )
    out = prune_test_text(src, "darkMode", dead_value=False, lang="py")
    # the accessor line is preserved even though it mentions the flag
    assert 'assert flags.get("darkMode") is True' in out
    # the seam line is preserved
    assert 'make_stub_provider' in out
    # the dead-value ROUTE line is dropped
    assert 'get_json("/theme", darkMode=False)' not in out


def test_absent_flag_is_byte_identical():
    src = 'assert get_json("/shipping", fastShipping=True) == {"fee": 0}\n'
    assert prune_test_text(src, "darkMode", dead_value=False, lang="py") == src
