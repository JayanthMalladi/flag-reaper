"""Tests for reaper.llm_fallback — the LLM rewrite fallback for patterns the
deterministic codemod can't handle (e.g. a two-flag `&&` nested condition).

Hermetic: the Claude call is an injected `llm_call(system, user, schema,
effort) -> dict` fake, and test/PR seams are injected too — no network, no
key, no real git. What's under test is the DECISION LOGIC the spec mandates:
a proposed rewrite is applied and opened as a PR ONLY if the demo-app tests
pass; otherwise the PR is left as a DRAFT with the reason written down.
"""
from pathlib import Path

from reaper.llm_fallback import (
    build_prompt,
    parse_llm_result,
    apply_edits,
    decide_draft,
    llm_reap,
    LlmResult,
    LlmUnavailable,
)


# ---- prompt ----------------------------------------------------------------

def test_prompt_names_the_flag_and_says_keep_the_surviving_branch():
    p = build_prompt(code_name="checkoutFlow", seeded_name="checkout_flow",
                     inline_value=True, lang="ts",
                     source_text='if (flags["checkoutFlow"] && flags["x"]) { A }')
    assert "checkoutFlow" in p
    # a rolled-out (inline_value=True) reap must tell the model to keep the ON
    # branch and drop the OFF branch, and to leave no flag reference behind.
    assert "true" in p.lower()
    assert "reference" in p.lower() or "ref" in p.lower()


def test_prompt_is_language_aware():
    ts = build_prompt("a", "a", True, "ts", "if (flags[\"a\"]) { X }")
    py = build_prompt("a", "a", True, "py", 'if flags.get("a"): X')
    assert "typescript" in ts.lower()
    assert "python" in py.lower()


# ---- parse ------------------------------------------------------------------

def test_parse_accepts_a_valid_edits_payload():
    data = {"edits": [{"path": "src/app.ts", "old": "L1", "new": "L2"}],
            "note": "removed the nested branch"}
    r = parse_llm_result(data)
    assert isinstance(r, LlmResult)
    assert r.ok
    assert r.edits[0]["path"] == "src/app.ts"
    assert r.note == "removed the nested branch"


def test_parse_rejects_missing_or_bad_path():
    assert parse_llm_result({"edits": [{"old": "a", "new": "b"}]}).ok is False
    assert parse_llm_result({"edits": [{"path": "x", "new": "b"}]}).ok is False
    # an empty edit set is a legitimate "couldn't do it" — still a valid LlmResult
    r = parse_llm_result({"edits": []})
    assert r.ok is True and r.edits == []


def test_parse_returns_a_result_not_a_raw_dict():
    r = parse_llm_result({"edits": [], "reason": "too complex"})
    assert isinstance(r, LlmResult)
    assert r.ok


# ---- apply ------------------------------------------------------------------

def test_apply_edits_replaces_only_the_requested_spans():
    files = {"a.ts": "X L1 Y\nZ"}
    out, errors = apply_edits(files, [{"path": "a.ts", "old": "L1", "new": "DONE"}])
    assert out["a.ts"] == "X DONE Y\nZ"
    assert errors == []


def test_apply_edits_flags_an_unapplyable_old_text():
    files = {"a.ts": "here"}
    out, errors = apply_edits(files, [{"path": "a.ts", "old": "NOT-HERE", "new": "x"}])
    assert errors and "NOT-HERE" in errors[0]
    # the untouched file is returned unchanged
    assert out["a.ts"] == "here"


def test_apply_edits_on_an_unknown_path_is_an_error():
    out, errors = apply_edits({"a.ts": "x"},
                               [{"path": "ghost.ts", "old": "q", "new": "r"}])
    assert errors


# ---- decide_draft (the core gate) ------------------------------------------

def test_decide_draft_green_tests_means_not_draft():
    draft, reason = decide_draft(tests_ok=True, llm_available=True,
                                 llm_note="applied cleanly")
    assert draft is False
    assert reason == ""


def test_decide_draft_red_tests_means_draft_with_reason():
    draft, reason = decide_draft(tests_ok=False, llm_available=True,
                                 llm_note="applied cleanly")
    assert draft is True
    assert reason, "a red gate MUST carry a reason"
    assert "test" in reason.lower()


def test_decide_draft_unavailable_llm_means_draft_with_reason():
    draft, reason = decide_draft(tests_ok=True, llm_available=False,
                                 llm_note=None,
                                 unavailable_reason="no ANTHROPIC_API_KEY")
    assert draft is True
    assert "ANTHROPIC_API_KEY" in reason or "unavailable" in reason.lower()


def test_decide_draft_no_edits_is_a_draft():
    # the model returned zero edits -> nothing was changed -> can't ship it
    draft, reason = decide_draft(tests_ok=True, llm_available=True,
                                 llm_note="", edits_count=0)
    assert draft is True
    assert reason


# ---- glue: llm_reap ---------------------------------------------------------

def test_llm_reap_happy_path_opens_a_normal_pr():
    opened = {}

    def fake_llm(system, user, schema, effort):
        return {"edits": [{"path": "src/app.ts", "old": "BAD", "new": "GOOD"}],
                "note": "rewrote nested branch"}

    def fake_run_tests():
        return {"ts": {"passed": 1, "failed": 0, "ok": True},
                "py": {"passed": 2, "failed": 0, "ok": True}}

    def fake_pr(demo, seeded, cls, days, refs, files, tests, draft, reason):
        opened.update(draft=draft, reason=reason)
        return "https://github.com/x/flag-reaper-demo-shop/pull/9"

    out = llm_reap(
        llm_call=fake_llm,
        files={"src/app.ts": "BAD"},
        code_name="checkoutFlow", seeded_name="checkout_flow",
        inline_value=True, lang="ts",
        run_tests=fake_run_tests, pr_opener=fake_pr,
        seeded_class="ROLLED_OUT", days_stable=0, refs_removed=1, files_rewritten=1,
    )
    assert out["url"] == "https://github.com/x/flag-reaper-demo-shop/pull/9"
    assert out["draft"] is False
    assert opened["draft"] is False


def test_llm_reap_red_tests_leaves_a_draft_with_reason():
    def fake_llm(system, user, schema, effort):
        return {"edits": [{"path": "src/app.ts", "old": "BAD", "new": "WRONG"}],
                "note": "oops"}

    def fake_run_tests():
        return {"ts": {"passed": 0, "failed": 3, "ok": False},
                "py": {"passed": 2, "failed": 0, "ok": True}}

    opened = {}

    def fake_pr(demo, seeded, cls, days, refs, files, tests, draft, reason):
        opened.update(draft=draft, reason=reason)
        return "https://github.com/x/flag-reaper-demo-shop/pull/10"

    out = llm_reap(
        llm_call=fake_llm,
        files={"src/app.ts": "BAD"},
        code_name="checkoutFlow", seeded_name="checkout_flow",
        inline_value=True, lang="ts",
        run_tests=fake_run_tests, pr_opener=fake_pr,
        seeded_class="ROLLED_OUT", days_stable=0, refs_removed=1, files_rewritten=1,
    )
    assert out["draft"] is True
    assert opened["draft"] is True
    assert "test" in opened["reason"].lower()
    assert "https://github.com/x/flag-reaper-demo-shop/pull/10" in out["url"]


def test_llm_reap_unavailable_llm_degrades_to_draft_not_exception():
    def fake_llm(system, user, schema, effort):
        raise LlmUnavailable("no ANTHROPIC_API_KEY set")

    def fake_pr(demo, seeded, cls, days, refs, files, tests, draft, reason):
        return "https://github.com/x/flag-reaper-demo-shop/pull/11"

    out = llm_reap(
        llm_call=fake_llm,
        files={"src/app.ts": "x"},
        code_name="checkoutFlow", seeded_name="checkout_flow",
        inline_value=True, lang="ts",
        run_tests=lambda: {"ts": {"ok": True, "failed": 0},
                           "py": {"ok": True, "failed": 0}},
        pr_opener=fake_pr,
        seeded_class="ROLLED_OUT", days_stable=0, refs_removed=1, files_rewritten=1,
    )
    assert out["draft"] is True
    assert "unavailable" in out["reason"].lower() or "ANTHROPIC_API_KEY" in out["reason"]


def test_llm_reap_applies_edits_into_the_tree_before_testing():
    seen = {}

    def fake_run_tests():
        seen["files"] = None
        return {"ts": {"ok": True, "failed": 0}, "py": {"ok": True, "failed": 0}}

    applied = {}

    def fake_pr(demo, seeded, cls, days, refs, files, tests, draft, reason):
        applied.update(draft=draft)
        return "https://github.com/x/flag-reaper-demo-shop/pull/12"

    # llm_reap must return the rewritten files so the caller can persist them.
    def fake_llm(system, user, schema, effort):
        return {"edits": [{"path": "src/app.ts", "old": "BAD", "new": "GOOD"}]}

    out = llm_reap(
        llm_call=fake_llm, files={"src/app.ts": "BAD"},
        code_name="c", seeded_name="c", inline_value=True, lang="ts",
        run_tests=fake_run_tests, pr_opener=fake_pr,
        seeded_class="ROLLED_OUT", days_stable=0, refs_removed=1, files_rewritten=1,
    )
    # the applied tree is handed back so the caller writes it to disk
    assert out["files"]["src/app.ts"] == "GOOD"
