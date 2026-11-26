"""TypeScript reaper — pure line-oriented string transforms, no parser dep.

reap_ts(source_text, code_name, inline_value) rewrites the three canonical flag
patterns from CONTRACT.md ("Concrete pattern examples") and inlines the value
per "Reap semantics":

    1. if/else   `if (F) { A } else { B }`        (single-line OR multi-line block)
                 -> keep the taken branch's body, drop the other + scaffolding.
    2. ternary   `x = F ? A : B`
                 -> pick the chosen operand.
    3. early-return guard  `if (!F) { return X; } // fall-through`
                 -> flag ON  (inline true):  guard never fires — remove the whole
                    guard block, keep the fall-through.
                 -> flag OFF (inline false): guard always fires — keep the guard
                    body (dedented to the guard's indent) and drop the dead
                    fall-through up to the enclosing scope's close.

Any remaining bare reference (`const on = flags["F"]`) is inlined to the literal
`true`/`false` in a final pass.

Churn guarantee: only lines inside a reaped flag region are rewritten; every
other line passes through byte-identical, so `git diff` after a reap shows only
the dead branch removed (+ inlining / dedent of the survivor). Idempotence: after
one reap the flag has zero refs, so a second run is a no-op.
"""
import re


def reap_ts(source_text: str, code_name: str, inline_value: bool) -> str:
    lit = 'true' if inline_value else 'false'
    ref = _ref_regex(code_name)
    lines = source_text.split('\n')
    lines = _collapse(lines, ref, bool(inline_value))
    bare = re.compile(ref)
    return '\n'.join(bare.sub(lit, ln) for ln in lines)


def _ref_regex(code_name: str) -> str:
    """Group-free regex matching flags["<code>"] or flags['<code>']."""
    n = re.escape(code_name)
    q = '[\"' + "'" + ']'
    return r'flags\[' + q + n + q + r'\]'


def _collapse(lines, ref, value):
    single_if = re.compile(
        r'^(\s*)if\s*\(\s*(!?)' + ref + r'\s*\)\s*\{([^{}]*)\}'
        r'(?:\s*else\s*\{([^{}]*)\})?\s*(?://.*)?$')
    block_if = re.compile(r'^(\s*)if\s*\(\s*(!?)' + ref + r'\s*\)\s*\{\s*$')
    else_open = re.compile(r'^(\s*)\}\s*else\s*\{\s*$')
    bare_close = re.compile(r'^\s*\}\s*$')
    tern_re = re.compile(r'^(\s*)(.*?)' + ref + r'\s*\?([^:]*):\s*([^;]*?)(;?)\s*$')

    i = 0
    while i < len(lines):
        s = single_if.match(lines[i])
        if s:
            indent, neg, body_a, body_b = s.groups()
            taken = (not value) if neg else value
            _do_single(lines, i, indent, taken, body_a, body_b)
            i += 1
            continue

        bo = block_if.match(lines[i])
        if bo:
            _do_block(lines, i, bo.group(1), bo.group(2),
                      else_open, bare_close, value)
            i = 0  # region changed; rescan
            continue

        t = tern_re.match(lines[i])
        if t:
            indent, prefix, a, b, semi = t.groups()
            kept = a.strip() if value else b.strip()
            lines[i] = f'{indent}{prefix}{kept}{semi}'
            i += 1
            continue

        i += 1
    return lines


def _do_single(lines, i, indent, taken, body_a, body_b):
    """Collapse a single-line if/else or guard (original semantics)."""
    a = body_a.strip()
    if body_b is not None:
        lines[i] = f'{indent}{a}' if taken else f'{indent}{body_b.strip()}'
    elif not taken:
        del lines[i]                                   # guard never fires
    else:
        end = _ts_body_end(lines, i)                    # guard always fires
        lines[i] = f'{indent}{a}'
        if end is not None:
            del lines[i + 1:end]


def _do_block(lines, i, indent, neg, else_open, bare_close, value):
    """Collapse a multi-line `if (F) { ... }` block, with optional `} else {`."""
    taken = (not value) if neg else value
    j = i + 1
    while j < len(lines) and not (else_open.match(lines[j]) or bare_close.match(lines[j])):
        j += 1
    then_body = lines[i + 1:j]
    if else_open.match(lines[j]):
        k = j + 1
        while k < len(lines) and not bare_close.match(lines[k]):
            k += 1
        else_body = lines[j + 1:k]
        chosen = _dedent(then_body if taken else else_body, indent)
        lines[i:k + 1] = chosen
    elif taken:
        end = _ts_body_end(lines, i)
        hi = end if end is not None else j + 1
        lines[i:hi] = _dedent(then_body, indent)
    else:
        lines[i:j + 1] = []


def _dedent(lines_, target_indent: str):
    """Re-indent each line's content to `target_indent`; trim edge blank lines."""
    out = []
    for ln in lines_:
        s = ln.strip()
        out.append(target_indent + s if s else '')
    while out and not out[0]:
        out.pop(0)
    while out and not out[-1]:
        out.pop()
    return out


def _ts_body_end(lines, start):
    """Index of the line closing the enclosing scope (running depth from `start`)."""
    depth = 0
    for j in range(start, len(lines)):
        depth += lines[j].count('{') - lines[j].count('}')
        if depth < 0:
            return j
    return None
