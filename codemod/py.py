"""Python reaper — pure line-oriented string transforms, no parser dep.

reap_py(source_text, code_name, inline_value) rewrites the three canonical flag
patterns from CONTRACT.md ("Concrete pattern examples") and inlines the value
per "Reap semantics":

    1. if/else   `if F: A` / `else: B`        (one-line OR multi-line block)
                 -> keep the taken branch, drop the other + scaffolding.
    2. ternary   `x = A if F else B`
                 -> pick the chosen operand.
    3. early-return guard  `if not F: return X`   # fall-through Y
                 -> flag ON  (inline True):  guard never fires — drop the guard,
                    keep the fall-through.
                 -> flag OFF (inline False): guard always fires — keep the
                    guard body (dedented to the guard indent) and drop the dead
                    fall-through up to the enclosing block's end.

Ordering: bare flag references are inlined to the literal `True`/`False`
FIRST, then the collapse pass removes the now-static branch in a single
forward pass (never rescan, so it terminates). Blank lines are preserved when
a dead fall-through is removed, so the diff stays minimal.

Only the recognizable shapes are collapsed (single-line branches, multi-line
if/else, and the single-return early-return guard with fall-through). Anything
unrecognized is left after the bare-inlining pass, so the transform stays
conservative and churn-free.

Churn guarantee: only lines inside a reaped flag region are rewritten; every
other line passes through byte-identical. Idempotence: after one reap the flag
has zero refs, so a second run is a no-op.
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
    return r'flags\.get\(\s*["\']' + re.escape(code_name) + r'["\']\s*\)'


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _collapse(lines, ref, value):
    """Forward-pass rewrite of the three shapes; in-place, always advances."""
    tern_re = re.compile(
        r'^(\s*)([A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*\s*=\s*)?'
        r'([^\s].*?)\s+if\s+' + ref + r'\s+else\s+([^\s].*?)\s*$')
    if_inline_re = re.compile(r'^(\s*)if\s+(not\s+)?' + ref + r'\s*:\s*(\S.*)$')
    if_block_re = re.compile(r'^(\s*)if\s+(not\s+)?' + ref + r'\s*:\s*$')
    else_block_re = re.compile(r'^\s*else:\s*$')
    else_inline_re = re.compile(r'^(\s*)else:\s*(\S.*)$')

    i = 0
    while i < len(lines):
        ln = lines[i]

        # ---- pattern 2: one-line ternary `A if REF else B` ----------------
        t = tern_re.match(ln)
        if t:
            indent, prefix, a, b = t.groups()
            lines[i] = f'{indent}{prefix or ""}{a.strip() if value else b.strip()}'
            i += 1
            continue

        # ---- pattern 1/3: single-line branch or guard `if [not] REF: X` ---
        mi = if_inline_re.match(ln)
        if mi:
            indent, neg, stmt_a = mi.groups()
            body = stmt_a.strip()
            me = else_inline_re.match(lines[i + 1]) if i + 1 < len(lines) else None
            if me:
                # if/else with a single-line else
                taken = (not value) if neg else value
                stmt_b = me.group(2).strip()
                lines[i] = f'{indent}{body if taken else stmt_b}'
                del lines[i + 1]
                i += 1
                continue
            if neg:
                # early-return guard, single-line body
                taken = (not value)
                if taken:
                    # guard always fires: keep the return, drop dead fall-through
                    func_end = _py_body_end(lines, i, indent)
                    lines[i] = f'{indent}{body}'
                    if func_end is not None:
                        for j in range(func_end - 1, i, -1):
                            if lines[j].strip():
                                del lines[j]
                    i += 1
                    continue
                else:
                    # guard never fires: drop the guard line, keep fall-through
                    del lines[i]
                    continue
            # plain (non-negated) single-line `if REF: A` with no else
            taken = value
            if taken:
                i += 1
            else:
                del lines[i]
            continue

        # ---- pattern 1/3: multi-line block `if [not] REF:` ---------------
        mb = if_block_re.match(ln)
        if mb:
            indent, neg = mb.groups()
            gi = _collapse_block(lines, i, indent, neg, value,
                                 else_block_re, else_inline_re)
            n = len(lines)
            i = gi
            continue

        i += 1
    return lines


def _collapse_block(lines, i, indent, neg, value, else_block_re, else_inline_re):
    """Collapse a multi-line `if [not] REF: <body> [else: <body>]`. Returns next i."""
    gi = len(indent)
    n = len(lines)
    then_end = i + 1
    while (then_end < n and lines[then_end].strip()
           and _indent(lines[then_end]) > gi):
        then_end += 1
    then_body = lines[i + 1:then_end]
    is_else = then_end < n and lines[then_end].strip() == 'else:'

    if is_else:
        else_start = then_end + 1
        else_end = else_start
        while (else_end < n and lines[else_end].strip()
               and _indent(lines[else_end]) > gi):
            else_end += 1
        else_body = lines[else_start:else_end]
        taken = (not value) if neg else value
        chosen = _dedent(then_body if taken else else_body, indent)
        lines[i:else_end] = chosen
        return i + len(chosen)

    # no else: collapse only the recognizable early-return guard shape
    is_guard = neg and len(then_body) == 1 and then_body[0].strip().startswith('return')
    func_end = _py_body_end(lines, i, indent)
    taken = (not value)
    if is_guard and taken:
        # guard always fires: keep the (dedented) return, drop dead fall-through
        keep = _dedent(then_body, indent)
        lines[i:then_end] = keep
        if func_end is not None:
            # remove non-blank fall-through lines between the block and func_end
            start = i + len(keep)
            for j in range(func_end - 1, start - 1, -1):
                if lines[j].strip():
                    del lines[j]
        return i + len(keep)
    if is_guard and not taken:
        # guard never fires: drop the guard + its body, keep the fall-through
        lines[i:then_end] = []
        return i
    # unrecognized multi-line if — leave it (already bare-inlined); advance past
    return i + 1


def _dedent(lines_, target_indent: str):
    out = []
    for ln in lines_:
        s = ln.strip()
        out.append(target_indent + s if s else '')
    while out and not out[0]:
        out.pop(0)
    while out and not out[-1]:
        out.pop()
    return out


def _py_body_end(lines, start, indent_of_guard):
    """Index of the first content line at a shallower indent than the guard."""
    guard_indent = len(indent_of_guard)
    for j in range(start + 1, len(lines)):
        s = lines[j]
        if not s.strip():
            continue
        if _indent(s) < guard_indent:
            return j
    return None
