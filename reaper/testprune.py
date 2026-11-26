"""Demo-app test migration for a reaped flag (pure, hermetic, string-level).

When a flag is reaped, its dead branch is removed from the *production* source.
But the demo-app test suite deliberately exercises BOTH branches of every flag,
so the assertions that drove the now-removed branch no longer reflect the code
and must be pruned as part of the migration — otherwise the suite goes red.

prune_test_text(text, code_name, dead_value, lang) -> str
    `dead_value` is the branch value that no longer exists after the reap:
      - rolled_out (inlined True) -> dead_value = False  (OFF branch is gone)
      - dead       (inlined False)-> dead_value = True   (ON  branch is gone)

What is dropped (route-exercising lines ONLY; seam/accessor lines are left
untouched so they stay green):
  1. A route line (get_json / fetchJson) that pins the reaped flag to
     `dead_value` — that branch is gone.
  2. (Python) a parametrize data row whose leading value is `dead_value`.

Seam lines (`make_stub_provider({...})`) and accessor lines
(`flags.get(...)`) are NOT route lines, so they survive — and they stay green
because the generic accessor still delegates to the injected provider.
"""
import re


def prune_test_text(text: str, code_name: str, dead_value: bool, lang: str) -> str:
    """Return `text` with the reaped flag's dead-branch test lines removed."""
    dlit = _dead_literal(lang, dead_value)
    out = []
    for ln in text.split("\n"):
        if lang == "py" and _param_row_dead(ln.strip(), dlit):
            continue                                   # py parametrize row, dead value
        if _is_route_line(ln, lang) and _pins_dead(ln, code_name, dlit, lang):
            continue                                   # route assertion driving the dead branch
        out.append(ln)
    return "\n".join(out)


def _dead_literal(lang: str, dead_value: bool) -> str:
    if lang == "py":
        return "True" if dead_value else "False"
    return "true" if dead_value else "false"


def _is_route_line(ln: str, lang: str) -> bool:
    """Only lines that actually exercise a route (drop candidates)."""
    return ("get_json(" in ln) if lang == "py" else ("fetchJson(" in ln)


def _pins_dead(ln: str, code_name: str, dlit: str, lang: str) -> bool:
    """Does this line pin the reaped flag to its dead value?"""
    if lang == "py":
        return re.search(re.escape(code_name) + r"\s*=\s*" + dlit + r"\b", ln) is not None
    return re.search(re.escape(code_name) + r"\s*:\s*" + dlit + r"\b", ln) is not None


def _param_row_dead(s: str, dlit: str) -> bool:
    """Python parametrize data row whose leading value is the dead value.

    Matches `    (False, True, 80),   # ...` — the leading bool is the first
    parametrize column (the flag being reaped); if it equals the dead literal
    the whole row is unreachable and is dropped.
    """
    m = re.match(r"^\(\s*(True|False)\s*,", s)
    return bool(m) and m.group(1) == dlit


def is_test_file(name: str) -> bool:
    """Heuristic: is this a demo-app *test* file (vs production source)?"""
    n = name.lower()
    return n.startswith("test_") or n.endswith(".test.js") or n.endswith(".test.ts") \
        or "/tests/" in n.replace("\\", "/") or "/test_" in n.replace("\\", "/")
