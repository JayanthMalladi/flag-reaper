"""reaper.llm_fallback — the LLM rewrite fallback for flag patterns the
deterministic codemod cannot handle.

CONTRACT: for one deliberately awkward pattern in the demo-app (e.g. a
nested two-flag condition the codemod leaves as a bare inlined reference),
ask Claude for a diff; apply it ONLY if the demo-app tests pass, otherwise
leave the PR as a DRAFT and explain why. Uses the same tool-based structured
output as the harness `app/llm.py` (a forced `_structured` tool whose
`input_schema` is the result schema, so the answer is a parsed dict, not
free-form text).

Everything decision-bearing lives in pure, injected-seam functions so this
module is unit-tested with fakes (no network, no key, no git):

    build_prompt(...)           -> the task + schema the model must answer
    parse_llm_result(data)      -> LlmResult (validated structured output)
    apply_edits(files, edits)   -> (new_files, errors); byte-conservative
    decide_draft(...)           -> (draft: bool, reason: str)  — the gate
    llm_reap(...)               -> glue: prompt -> call -> apply -> test ->
                                    PR (normal) or DRAFT (with reason)

`make_anthropic_llm_call` builds the real provider's `llm_call(system, user,
schema, effort) -> dict` from an `anthropic` client; it raises
LlmUnavailable (caught by llm_reap) when no key / no SDK is present, which is
exactly the spec's mandated "leave as a draft + explain why" outcome.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional, Tuple

__all__ = [
    "LlmResult",
    "LlmUnavailable",
    "LlmCall",
    "build_prompt",
    "parse_llm_result",
    "apply_edits",
    "decide_draft",
    "llm_reap",
    "make_anthropic_llm_call",
]


class LlmUnavailable(RuntimeError):
    """No usable LLM backend (missing key / SDK / network). The caller's
    mandated response is to leave the PR a draft and record the reason."""


# The structured-output schema the model must fill (mirrors app/llm.py's
# tool-forced `_structured` contract). Each edit is a conservative
# old-text -> new-text replacement in a demo-app file.
LLM_RESULT_SCHEMA: Dict = {
    "type": "object",
    "properties": {
        "edits": {
            "type": "array",
            "description": "Ordered conservative replacements (old -> new text).",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "repo-relative demo-app file"},
                    "old": {"type": "string", "description": "exact existing text to replace"},
                    "new": {"type": "string", "description": "replacement text"},
                },
                "required": ["path", "old", "new"],
            },
        },
        "note": {"type": "string", "description": "plain-English: what you changed and why"},
    },
    "required": ["edits"],
}


@dataclass
class LlmResult:
    """Validated structured output from the model."""
    ok: bool
    edits: List[Dict] = field(default_factory=list)
    note: str = ""

    @property
    def has_edits(self) -> bool:
        return bool(self.ok and self.edits)


# Type alias for the injectable LLM call: llm_call(system, user, schema, effort) -> dict
LlmCall = Callable[[str, str, dict, Optional[str]], dict]


# ------------------------------------------------------------------ prompt

def build_prompt(code_name: str, seeded_name: str, inline_value: bool,
                 lang: str, source_text: str) -> str:
    """Compose the reaping task for the model. Names the flag, the surviving
    branch, and demands that no code reference to the flag remains. Language-
    aware (TypeScript vs Python) so the model emits the right literal."""
    language = "TypeScript" if lang == "ts" else "Python"
    literal = ("true" if inline_value else "false") if lang == "ts" else ("True" if inline_value else "False")
    ref = f'flags["{code_name}"]' if lang == "ts" else f'flags.get("{code_name}")'
    keep = ("the branch taken when the flag is ON"
            if inline_value else "the branch taken when the flag is OFF")
    return f"""You are a {language} refactoring assistant working on a feature-flag reaper.

The flag `{code_name}` (Flagsmith seeded name `{seeded_name}`) has been reaped:
it now permanently evaluates to `{literal}`. Rewrite the code so that:
1. Keep {keep}; delete the dead branch and its scaffolding.
2. No code reference to the flag (`{ref}`) may remain — inline the value `{literal}` instead.
3. Touch ONLY the lines that reference the flag; leave every other line byte-identical.
4. The demo-app test suite must still pass after your change.

Answer with the structured tool `_structured` (see schema). If the pattern is
too risky to change safely, return an empty `edits` array and say why in `note`.

Source to transform:
```{language.lower()}
{source_text}
```"""


# ------------------------------------------------------------------ parse

def parse_llm_result(data: Mapping) -> LlmResult:
    """Validate the model's structured output into an LlmResult.

    A single malformed edit (missing path/old/new) makes the whole result
    unusable (ok=False) — we would rather draft-PR than apply a half-valid
    patch. An empty `edits` array is a legitimate "couldn't do it" and is
    still ok=True (the caller drafts the PR and records the note)."""
    if not isinstance(data, dict):
        return LlmResult(ok=False, edits=[], note="LLM did not return a JSON object")
    edits_raw = data.get("edits") or []
    edits: List[Dict] = []
    for e in edits_raw:
        if (not isinstance(e, dict)
                or not isinstance(e.get("path"), str)
                or "old" not in e or "new" not in e):
            return LlmResult(ok=False, edits=[],
                             note="LLM edit missing path/old/new — treating as unusable")
        edits.append({"path": e["path"], "old": e["old"], "new": e["new"]})
    note = data.get("note") or ""
    return LlmResult(ok=True, edits=edits, note=str(note))


# ------------------------------------------------------------------ apply

def apply_edits(files: Mapping[str, str],
                edits: List[Dict]) -> Tuple[Dict[str, str], List[str]]:
    """Apply a list of {path, old, new} edits to an in-memory {path: text} tree.

    Byte-conservative: an edit whose `old` text is not found in its file, or
    whose `path` is not in the tree, is NOT applied and is reported in the
    returned error list; the untouched file is returned unchanged. Returns
    ``(new_files, errors)``."""
    out: Dict[str, str] = dict(files)
    errors: List[str] = []
    for e in edits:
        path, old, new = e["path"], e["old"], e["new"]
        if path not in out:
            errors.append(f"edit targets unknown file '{path}'")
            continue
        if old not in out[path]:
            errors.append(f"old text not found in '{path}': {old[:60]!r}")
            continue
        out[path] = out[path].replace(old, new)
    return out, errors


# ------------------------------------------------------------------ decide

def decide_draft(tests_ok: bool, llm_available: bool, llm_note: str = "",
                 unavailable_reason: str = "",
                 edits_count: Optional[int] = None) -> Tuple[bool, str]:
    """The gate the spec mandates: ship the PR only when the LLM produced a
    usable rewrite AND the tests are green. Everything else is a draft with a
    reason. (draft, reason) — reason is '' only for the ship path."""
    if not llm_available:
        return True, (unavailable_reason or "LLM backend unavailable — "
                  "left as a draft for a human to finish")
    if edits_count is not None and edits_count == 0:
        return True, ("LLM returned no edits"
                      + (f" (note: {llm_note})" if llm_note else "")
                      + " — nothing changed, so the PR stays a draft")
    if not tests_ok:
        return True, ("demo-app tests FAILED after the LLM rewrite — "
                      "the PR is left as a draft; fix the failing tests or "
                      "let a human finish the branch removal")
    return False, ""


# ------------------------------------------------------------------ glue

def llm_reap(llm_call: LlmCall, files: Mapping[str, str], code_name: str,
             seeded_name: str, inline_value: bool, lang: str,
             run_tests: Callable[[], Dict[str, dict]],
             pr_opener: Callable,
             seeded_class: str, days_stable: Optional[int],
             refs_removed: int, files_rewritten: int,
             system: Optional[str] = None,
             demo: Optional[object] = None,
             persist_files: Optional[Callable[[Mapping[str, str]], None]] = None) -> Dict:
    """The fallback reap, end to end. Returns
    ``{"url", "draft", "reason", "files", "note"}`` where ``files`` is the
    edited tree (for the caller to persist) and ``draft`` says whether the PR
    was (or should be) left as a draft.

    ``persist_files``, when given, is called with the edited tree just before
    the real test run so the suites exercise the reaped source (hermetic
    callers pass None / the default, so no disk side effects).

    Never raises on LLM unavailability — that degrades to a draft + reason.
    ``pr_opener`` is called as
    ``pr_opener(demo, seeded_name, seeded_class, days_stable, refs_removed,
    files_rewritten, tests, draft, reason) -> url``."""
    prompt = build_prompt(code_name, seeded_name, inline_value, lang,
                          "\n".join(files.values()))
    sys_txt = system or ("You are a careful, conservative refactorer. "
                         "Prefer no change over a wrong change.")
    llm_available = True
    unavailable_reason = ""
    note = ""
    edits: List[Dict] = []
    try:
        data = llm_call(sys_txt, prompt, LLM_RESULT_SCHEMA, "high")
    except LlmUnavailable as e:
        llm_available = False
        unavailable_reason = str(e)
    else:
        res = parse_llm_result(data)
        note = res.note
        edits = res.edits
        if not res.ok:
            llm_available = False
            unavailable_reason = f"LLM returned an unusable patch: {res.note}"

    # Apply the edits to the in-memory tree (only when we have a usable set).
    new_files, apply_errors = apply_edits(files, edits)
    if apply_errors:
        # A patch we cannot apply is no better than no patch.
        llm_available = False
        unavailable_reason = "edits not applicable: " + "; ".join(apply_errors[:3])
        new_files = dict(files)

    # Persist the edited tree to the demo source (before the real test run) so
    # the suites exercise the reaped source. No-op when the caller passes None
    # (hermetic tests) — only the real CLI flow supplies a persist hook.
    if persist_files is not None and edits:
        persist_files(new_files)

    # Run the demo-app suite on the (rewritten) tree.
    tests = run_tests()
    tests_ok = all(bool(t.get("ok")) for t in tests.values()) if tests else False

    draft, reason = decide_draft(
        tests_ok=tests_ok,
        llm_available=llm_available,
        llm_note=note,
        unavailable_reason=unavailable_reason,
        edits_count=len(edits),
    )
    # Attach a note to the ship path so the PR body reads well.
    if not draft and note:
        reason = note

    url = pr_opener(demo, seeded_name, seeded_class, days_stable, refs_removed,
                    files_rewritten, tests, draft, reason)
    return {"url": url, "draft": draft, "reason": reason,
            "files": new_files, "note": note}


# ------------------------------------------------------------------ real provider

def make_anthropic_llm_call(model: str = "claude-sonnet-5-5",
                            max_tokens: int = 16000) -> LlmCall:
    """Build the real Anthropic-backed ``llm_call(system, user, schema,
    effort) -> dict``. Mirrors the harness `app/llm.py` provider: force a
    `_structured` tool whose `input_schema` is the result schema and read the
    parsed `tool_use.input` (relays honour tool-based structured output even
    when native JSON mode is ignored).

    Raises LlmUnavailable (caught by llm_reap) when the SDK or a key is
    absent, so the unattended demo degrades to a draft PR rather than crash.
    """
    try:
        import anthropic  # type: ignore
    except Exception as e:  # pragma: no cover - SDK not installed
        raise LlmUnavailable(f"anthropic SDK not available ({e})")

    key = os.environ.get("ANTHROPIC_API_KEY", "")
    client = anthropic.Anthropic(api_key=key) if key else None
    if client is None:
        raise LlmUnavailable("no ANTHROPIC_API_KEY set — the LLM fallback is "
                             "unavailable; the PR will be left as a draft")

    def llm_call(system: str, user: str, schema: dict, effort: Optional[str]) -> dict:
        tools = [{"name": "_structured", "description": "Return the structured result.",
                  "input_schema": schema}]
        kw = dict(model=model, max_tokens=max_tokens, system=system,
                  messages=[{"role": "user", "content": user}],
                  tools=tools, tool_choice={"type": "tool", "name": "_structured"})
        try:
            resp = client.messages.create(**kw)
        except Exception as e:  # network / transient — treat as unavailable
            raise LlmUnavailable(f"Anthropic call failed ({e}); left as draft")
        tool = next((b.input for b in resp.content if b.type == "tool_use"), None)
        if tool is not None:
            return dict(tool)
        import json
        text = next((b.text for b in resp.content if b.type == "text"), "")
        if not text.strip():
            raise LlmUnavailable("empty LLM response — left as draft")
        return json.loads(text)

    return llm_call
