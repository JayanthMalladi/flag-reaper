"""TypeScript reaper — pure string transforms, no parser dependency.

reap_ts(source_text, code_name, inline_value) rewrites the three canonical
flag patterns from CONTRACT.md ("Concrete pattern examples") and inlines the
flag value per the "Reap semantics" section:

    1. if/else   `if (flags["F"]) { A } else { B }`
                 -> keep the taken branch (A when inline_value, else B),
                    drop the other. Single canonical line; result keeps the
                    taken statement on the same line.
    2. ternary   `x = flags["F"] ? A : B`
                 -> pick the chosen operand (A when true, B when false).
    3. early-return  `if (!flags["F"]) { return X; }   // fall-through Y`
                 -> flag ON  (inline true):  the guard never fires — the
                    whole guard line is removed and the fall-through kept.
                    flag OFF (inline false): the guard always fires — the
                    guard line becomes `return X;` and the dead
                    fall-through up to the enclosing function's closing
                    brace is removed.

Any remaining bare reference (`const on = flags["F"];`) is inlined to the
literal `true`/`false`.

Approach / why churn stays zero: line-oriented, regex-anchored on the exact
canonical shapes (double- or single-quoted flag code name, single-line
statement bodies as in the demo-app). Lines that do not match any pattern
pass through byte-identical, so `git diff` after reaping shows only the
dead-branch removal + inlining. Idempotence is by construction: pass 1
collapses the matched shapes (rewriting only lines that contain the flag
reference); pass 2 inlines any remaining bare reference; a second run then
finds zero references for this flag and returns the input unchanged.

Deliberate scope: multi-line branch bodies are NOT collapsed (a formatter
can trim `if (true) { ... }` shells later); the canonical demo-app shapes
are single-line, which is what the no-churn done-definition covers.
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
    """Regex matching flags["<code>"] or flags['<code>'] in TS source.

    Group-free (a quote character class, no `|` alternation) so callers can
    wrap it in their own literal parens without unbalancing the pattern.
    """
    n = re.escape(code_name)
    q = '["' + "'" + ']'   # character class matching a double or single quote
    return r'flags\[' + q + n + q + r'\]'


def _collapse(lines, ref, value):
    """Rewrite the three canonical shapes in place (mutates `lines`)."""
    # if/else (canonical, single line):  if (F) { A } else { B }
    # early-return guard:                if (!F) { return X; }  // comment
    # `ref` is group-free (a character class for the quote); the literal
    # parens of the if-condition are escaped so they stay balanced.
    if_re = re.compile(
        r'^(\s*)if\s*\((!?)' + ref + r'\)\s*\{([^{}]*)\}'
        r'(?:\s*else\s*\{([^{}]*)\})?\s*(?://.*)?$')
    # canonical one-line ternary:  x = F ? A : B;
    tern_re = re.compile(r'^(\s*)(.*?)' + ref + r'\s*\?([^:]*):\s*([^;]*?)(;?)\s*$')

    i = 0
    while i < len(lines):
        m = if_re.match(lines[i])
        if m:
            indent, neg, body_a, body_b = m.groups()
            taken = (not value) if neg else value   # does the if-statement run?
            a = body_a.strip()
            if body_b:
                # 1) if/else: keep the taken branch, drop the other.
                lines[i] = f'{indent}{a}' if taken else f'{indent}{body_b.strip()}'
            elif not taken:
                # 3) early-return guard, flag ON: guard never fires — remove
                # the guard line (and its trailing comment), keep the
                # fall-through.
                del lines[i]
            else:
                # 3) early-return guard, flag OFF: guard always fires — the
                # fall-through is dead. Keep the return, drop the body.
                end = _ts_body_end(lines, i)
                lines[i] = f'{indent}{a}'
                if end is not None:
                    del lines[i + 1:end]
            i += 1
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


def _ts_body_end(lines, start):
    """Index of the line holding the enclosing scope's closing brace.

    The matched line is brace-balanced (net 0), so track running depth from
    it: the first line that takes depth negative closes the function body.
    Returns None when no close is found (nothing is dropped — safe, no churn).
    """
    depth = 0
    for j in range(start, len(lines)):
        depth += lines[j].count('{') - lines[j].count('}')
        if depth < 0:
            return j
    return None
