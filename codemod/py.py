"""Python reaper — pure string transforms, no parser dependency.

reap_py(source_text, code_name, inline_value) rewrites the three canonical
flag patterns from CONTRACT.md ("Concrete pattern examples") and inlines the
flag value per the "Reap semantics" section:

    1. if/else   `if flags.get("F"): A`   /   `else: B`
                 -> keep the taken branch (A when inline_value, else B),
                    drop the other. Canonical demo-app shape is a one-line
                    if-statement followed by a one-line else-statement; the
                    result keeps the taken statement on the if-line and
                    deletes the else-line.
    2. ternary   `x = A if flags.get("F") else B`
                 -> pick the chosen operand (A when True, B when False).
    3. early-return  `if not flags.get("F"): return X`   # fall-through Y
                 -> flag ON  (inline True):  the guard never fires — the
                    whole guard line is removed and the fall-through kept.
                    flag OFF (inline False): the guard always fires — the
                    guard line becomes `return X` and the dead
                    fall-through up to the enclosing function's end is
                    removed.

Any remaining bare reference (`on = flags.get("F")`) is inlined to the
literal `True`/`False`.

Approach / why churn stays zero: line-oriented, regex-anchored on the exact
canonical shapes (`flags.get("<code>")` / `flags.get('<code>')`). Lines that
do not match any pattern pass through byte-identical, so `git diff` after
reaping shows only the dead-branch removal + inlining. Idempotence is by
construction: pass 1 collapses the matched shapes (rewriting only lines that
contain the flag reference); pass 2 inlines any remaining bare reference; a
second run then finds zero references for this flag and returns the input
unchanged.

Deliberate scope: multi-line branch bodies are NOT collapsed (a formatter
can trim them later); the canonical demo-app shapes are single-line, which
is what the no-churn done-definition covers.
"""
import re


def reap_py(source_text: str, code_name: str, inline_value: bool) -> str:
    lit = 'True' if inline_value else 'False'
    ref = _ref_regex(code_name)
    lines = source_text.split('\n')
    lines = _collapse(lines, ref, bool(inline_value))
    bare = re.compile(ref)
    return '\n'.join(bare.sub(lit, ln) for ln in lines)


def _ref_regex(code_name: str) -> str:
    """Regex matching flags.get("<code>") / flags.get('<code>') in Py source."""
    return r'flags\.get\(\s*["\']' + re.escape(code_name) + r'["\']\s*\)'


def _collapse(lines, ref, value):
    """Rewrite the three canonical shapes in place (mutates `lines`)."""
    # one-line ternary:  [lhs =] A if F else B
    # group 2 = optional assignment prefix ("discount = "), group 3 = A,
    # group 4 = B; the chosen operand keeps the prefix.
    tern_re = re.compile(
        r'^(\s*)([A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*\s*=\s*)?'
        r'([^\s].*?)\s+if\s+' + ref + r'\s+else\s+([^\s].*?)\s*$')
    # one-line if statement:  [if not] F: A      (canonical, one-line branch)
    if_re = re.compile(r'^(\s*)if\s*(not\s+)?' + ref + r':\s*(.*)$')
    # canonical else line:    else: B
    else_re = re.compile(r'^\s*else:\s*(.*)$')

    i = 0
    while i < len(lines):
        ln = lines[i]

        t = tern_re.match(ln)
        if t:
            indent, prefix, a, b = t.groups()
            kept_operand = a if value else b
            lines[i] = f'{indent}{prefix or ""}{kept_operand}'
            i += 1
            continue

        m = if_re.match(ln)
        if m:
            indent, neg, stmt_a = m.groups()
            stmt_a = stmt_a.strip()
            if not stmt_a:
                # Non-canonical shape (e.g. a multi-line `if F:` body) — leave
                # the line for bare inlining in pass 2; no collapsing, no churn.
                i += 1
                continue
            taken = (not value) if neg else value
            m_else = else_re.match(lines[i + 1]) if i + 1 < len(lines) else None
            if m_else:
                # 1) if/else: keep the taken branch, drop the else line.
                stmt_b = m_else.group(1).strip()
                lines[i] = f'{indent}{stmt_a if taken else stmt_b}'
                del lines[i + 1]
            elif taken:
                # 3) early-return guard, flag OFF: guard always fires — the
                # fall-through is dead. Keep the return, drop the dead body.
                end = _py_body_end(lines, i, indent)
                lines[i] = f'{indent}{stmt_a}'
                if end is not None:
                    # Drop the dead statement lines; blank lines stay in place
                    # (no churn between functions).
                    for j in range(end - 1, i, -1):
                        if lines[j].strip():
                            del lines[j]
            else:
                # 3) early-return guard, flag ON: guard never fires — remove
                # the guard line (and any trailing comment on it), keep the
                # fall-through.
                del lines[i]
            i += 1
            continue

        i += 1
    return lines


def _py_body_end(lines, start, indent_of_guard):
    """Index of the first content line at or outside the guard's indent.

    Python blocks end when a line with content sits at a shallower indent
    than the block. The guard line is at the block's own indent; function
    body lines are more deeply indented, so the first shallower content
    line (e.g. a `def`/`class` at module level or the next function) marks
    the end. Blank lines are skipped. Returns None when no such line
    exists (nothing is dropped — safe, no churn).
    """
    guard_indent = len(indent_of_guard)
    for j in range(start + 1, len(lines)):
        s = lines[j]
        if not s.strip():
            continue
        cur = len(s) - len(s.lstrip())
        if cur < guard_indent:
            return j
    return None
