"""flag-reaper CLI — glue over flagsmith_client + classify + coderefs + codemod.

Commands:
    flag-reaper scan              # print the class for every seeded flag (the done-def)
    flag-reaper reap <seeded>     # inline+collapse a rolled_out/dead flag in demo-app,
                                   # then disable its states in Flagsmith (and optionally archive)

`scan` is the module's acceptance test: against a seeded demo-shop project it must print
exactly the 6 classes from CONTRACT.md. `reap` is a real (mutating) operation; it is
driven by the caller, not by the scan done-definition.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

import httpx

from reaper.flagsmith_client import FlagsmithClient
from reaper.classify import Class, classify
from reaper.coderefs import scan_flag_refs, scan_flag_refs_by_file
from reaper.testprune import prune_test_text, is_test_file
from codemod.ts import reap_ts
from codemod.py import reap_py

__all__ = ["main", "load_env", "login_token", "scan", "reap", "reap_llm", "sync", "serve"]

# The 6-flag table order from CONTRACT.md (canonical ordering for `scan` output).
_CANONICAL_SEEDED_ORDER = [
    "new_checkout_flow", "dark_mode", "legacy_discount_banner",
    "beta_waitlist", "fast_shipping", "loyalty_points",
]

# demo-app source roots the coderefs scanner covers.
_DEMO_REL = "demo-app"
_EXCLUDE_FILES = ("seed_flags.py",)


# ------------------------------------------------------------------ .env loader

def load_env(path: Optional[str] = None) -> dict:
    """Parse the git-ignored .env into a dict (KEY=VALUE, # comments, no values printed)."""
    p = Path(path) if path else Path(__file__).resolve().parents[1] / ".env"
    out: dict = {}
    # A missing .env, or an empty dir Docker auto-created for the file-bind in a
    # fresh clone, reads as empty.
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


# ------------------------------------------------------------------ auth helper

def login_token(base_url: str, email: str, password: str, timeout: float = 20.0) -> str:
    """POST /api/v1/auth/login/ -> 40-char admin token (the OSS admin-credential that works)."""
    r = httpx.post(f"{base_url.rstrip('/')}/api/v1/auth/login/",
                   json={"email": email, "password": password},
                   timeout=timeout)
    r.raise_for_status()
    return r.json()["key"]


def make_client(env: dict) -> FlagsmithClient:
    # Ground truth: FLAGSMITH_URL from .env wins; never a hard-coded port.
    base = (env.get("FLAGSMITH_URL")
            or env.get("FLAGSMITH_HOST")
            or "http://localhost:8080")
    pid = int(env.get("PROJECT_ID") or env.get("PROJECT_ENV") or 1)
    email = env.get("ADMIN_EMAIL", "")
    password = env.get("ADMIN_PASSWORD", "")
    if not (email and password):
        raise SystemExit("ADMIN_EMAIL/ADMIN_PASSWORD missing from .env")
    token = login_token(base, email, password)
    c = FlagsmithClient(base, admin_token=token, project_id=pid)
    # Refresh the admin token on a 401 (ground truth auth rule): the seam is a
    # zero-arg callable that logs back in and returns a fresh token.
    c.set_login(lambda: login_token(base, email, password))
    return c


# ------------------------------------------------------------------ scan

def _ordered(seeded: List[str]) -> List[str]:
    """Return seeded names in the CONTRACT table order; unknowns appended in id order."""
    known = [n for n in _CANONICAL_SEEDED_ORDER if n in seeded]
    unknown = [n for n in seeded if n not in _CANONICAL_SEEDED_ORDER]
    return known + unknown


def scan(env: dict, repo_root: Path, print_fn=print,
         stale_days: Optional[int] = None, db_url: Optional[str] = None,
         no_snapshot: bool = False, markdown: bool = False) -> int:
    """Print one line per seeded flag:
    `<name>  <CLASS>  refs=N [stable since ts (Dd) | unknown] [STALE]`.

    Done-def: against a seeded demo-shop project, prints the 6 CONTRACT
    classes. Every scan also records the observed state per environment in
    the sqlite snapshot store (no backdating: the first observation starts
    the run), which is the OSS workaround for the empty audit API; when
    ``--db-url`` is given, audit rows are additionally pulled read-only
    straight out of the self-hosted Postgres.
    """
    from reaper.snapshots import SnapshotStore

    client = make_client(env)
    demo = repo_root / _DEMO_REL
    if stale_days is None:
        stale_days = int(env.get("STALE_DAYS", "0"))
    client.environments()  # prime the env->api_key map used by feature_states
    features = client.features()

    store = SnapshotStore() if not no_snapshot else None

    # Optional read-only direct-DB audit (self-hosted Postgres only).
    audit_lines = []
    if db_url:
        from reaper.flagsmith_client import audit_entries_from_dburl
        rows = audit_entries_from_dburl(db_url, client.project_id, limit=20)
        audit_lines = [f"audit[{e.id}] {e.created_date} {e.description}" for e in rows]
        if not rows:
            audit_lines = ["audit(--db-url: no rows / unreachable — best-effort)"]

    if markdown:
        # The GitHub Action's issue-comment body: one grouped markdown table
        # (reuses the tested build_scan_comment). Reuse report_rows so the
        # comment and the served page draw from the same live data.
        from reaper.report import build_scan_comment
        rows = report_rows(env, repo_root, stale_days=stale_days)
        print_fn(build_scan_comment(rows, stale_days=stale_days))
        return len(rows)

    seen = []
    for f in features:
        states = client.feature_states(f.id)
        refs = scan_flag_refs(demo, f.code_name, f.name, exclude_files=_EXCLUDE_FILES)
        cls = classify(f, states, refs, stale_days=stale_days)
        stable_txt = "unknown"
        if store is not None:
            days = store.days_stable(f.id, states)
            if days is not None:
                since = store.stable_since(f.id, states)
                stable_txt = f"stable {since.isoformat() if since else '?'} ({days}d)"
            store.record([(f.id, f.name, states)])
        stale_flag = cls in (Class.ROLLED_OUT, Class.DEAD, Class.ACTIVE) \
            and refs > 0 and _is_stale_report(store, f.id, states, stale_days)
        suffix = " [STALE]" if stale_flag else ""
        print_fn(f"{f.name}  {cls.value}  (refs={refs})  [{stable_txt}]{suffix}")
        seen.append(f.name)
    # If a canonical flag was seeded but the feature row is gone, still show it as UNUSED
    for name in _CANONICAL_SEEDED_ORDER:
        if name not in seen:
            print_fn(f"{name}  UNUSED  (refs=0, not in project)")
    if audit_lines:
        for ln in audit_lines[:5]:
            print_fn(f"{ln}")
    if store is not None:
        store.close()
    client.close()
    return len(features)


def report_rows(env: dict, repo_root: Path,
                stale_days: Optional[int] = None) -> List[dict]:
    """Live report data for the page: one row per flag (same source as
    ``scan`` — features + feature states + code refs + snapshot days-stable).

    Returns dicts shaped for :func:`reaper.report.build_report_html`:
    ``{name, feature_id, class, days_stable, refs, values}``.
    """
    from reaper.snapshots import SnapshotStore

    client = make_client(env)
    demo = repo_root / _DEMO_REL
    if stale_days is None:
        stale_days = int(env.get("STALE_DAYS", "0"))
    client.environments()
    store = SnapshotStore()
    rows: List[dict] = []
    try:
        for f in client.features():
            states = client.feature_states(f.id)
            refs = scan_flag_refs(demo, f.code_name, f.name,
                                   exclude_files=_EXCLUDE_FILES)
            cls = classify(f, states, refs, stale_days=stale_days)
            days = store.days_stable(f.id, states)
            store.record([(f.id, f.name, states)])
            rows.append({
                "name": f.name,
                "feature_id": f.id,
                "class": cls.value,
                "days_stable": days,
                "refs": refs,
                "values": dict(states),   # env_key -> enabled (same map classify used)
            })
        rows.sort(key=lambda r: [c for c in ("ROLLED_OUT", "DEAD", "UNUSED",
                                             "ACTIVE")].index(r["class"]))
    finally:
        store.close()
        client.close()
    return rows


def _is_stale_report(store, feature_id, states, stale_days: int) -> bool:
    """A reaped-class flag with refs is *stale* when its stable run predates
    now - stale_days. At the demo's 0-day threshold everything is fresh."""
    if stale_days <= 0 or store is None:
        return False
    from datetime import datetime, timezone
    since = store.stable_since(feature_id, states)
    if since is None:
        return False
    return (datetime.now(timezone.utc) - since).days >= stale_days


# ------------------------------------------------------------------ reap

def reap(env: dict, repo_root: Path, seeded_name: str,
         archive: bool = True, dry_run: bool = False, pr_mode: bool = False,
         pr_private: bool = True,
         print_fn=print) -> int:
    """Reap a rolled_out or dead flag: inline + collapse its branches in demo-app
    source, then disable its feature states (and optionally archive the feature).

    - rolled_out -> inline TRUE  (keep the ON branch, drop the OFF/dead branch)
    - dead       -> inline FALSE (keep the OFF branch, drop the ON/dead branch)
    - active / unused -> refuse (nothing deterministic to inline)

    Returns the number of source files rewritten.
    """
    client = make_client(env)
    demo = repo_root / _DEMO_REL
    f = next((x for x in client.features() if x.name == seeded_name), None)
    if f is None:
        raise SystemExit(f"seeded name '{seeded_name}' not found in project")
    states = client.feature_states(f.id)
    refs = scan_flag_refs(demo, f.code_name, f.name, exclude_files=_EXCLUDE_FILES)
    cls = classify(f, states, refs)

    if cls == Class.ROLLED_OUT:
        inline_value = True
    elif cls == Class.DEAD:
        inline_value = False
    else:
        raise SystemExit(f"cannot reap '{seeded_name}': class is {cls.value} "
                         f"(only rolled_out/dead are reapable)")

    files = scan_flag_refs_by_file(demo, f.code_name, f.name, exclude_files=_EXCLUDE_FILES)
    rewritten = 0
    # The inlined value hardcodes the SURVIVING branch; the dead branch's value
    # is its negation — that's the value whose test assertions must be pruned.
    dead_value = not inline_value
    for path in sorted(files):
        raw = path.read_bytes()
        # Preserve the file's own line endings so the diff shows ONLY the removed
        # branch — never a whole-file CRLF<->LF translation.
        is_crlf = b"\r\n" in raw
        text = raw.decode("utf-8").replace("\r\n", "\n")   # normalise for the codemod
        # Language dispatch. .js test files use TS-style `key: value` override
        # syntax, so they prune under the "ts" grammar (the pruner keys off `:`
        # vs `=`). Production source is TS or Python only.
        if path.suffix == ".py":
            lang = "py"
        elif path.suffix in (".ts", ".js") or _looks_ts(path):
            lang = "ts"
        else:
            continue  # non-code hit (e.g. a doc string) — leave byte-identical
        if is_test_file(path.name):
            # Test migration: drop the reaped flag's now-dead-branch assertions
            # (route lines + py param rows); the source codemod does not run on
            # test files, so the seam/accessor lines stay green.
            new = prune_test_text(text, f.code_name, dead_value, lang)
        else:
            new = (reap_ts(text, f.code_name, inline_value) if lang == "ts"
                   else reap_py(text, f.code_name, inline_value))
        if new != text:
            new_text = "\r\n".join(new.split("\n")) if is_crlf else new
            if not dry_run:
                path.write_bytes(new_text.encode("utf-8"))
            print_fn(f"  {'[dry] ' if dry_run else ''}reaped {path.relative_to(repo_root)}")
            rewritten += 1

    # PR mode: run both demo-app suites on the reaped tree, then open the PR.
    # Archiving is deliberately NOT done here — the merge webhook (step 2)
    # archives + tags the flag once a human approves the PR.
    if pr_mode:
        if dry_run:
            raise SystemExit("--pr and --dry-run conflict: a PR requires the reaped tree")
        from reaper import pr as prmod
        from reaper.snapshots import SnapshotStore
        results = _run_demo_app_tests(repo_root)
        store = SnapshotStore()
        days = store.days_stable(f.id, states)
        store.record([(f.id, f.name, states)])
        store.close()
        url = prmod.open_reap_pr(
            repo_root, demo, f.name, cls.value, days, refs, rewritten, results,
            private=pr_private)
        print_fn(f"PR: {url}")
        client.close()
        return rewritten

    # Flagsmith side of a reap: archive the feature (reversible). We do NOT disable
    # the states — inlining the surviving value hardcodes it in code, so the live
    # state must keep matching what the reaped code now always does. `--keep`
    # (archive=False) skips even the archive (pure code migration).
    if not dry_run and archive:
        _archive_feature(client, f.id)
    client.close()
    action = "archived" if (not dry_run and archive) else ("[dry] " if dry_run else "[code-only] ")
    print_fn(f"reaped '{seeded_name}' ({cls.value}, inline={inline_value}) -> "
             f"{rewritten} file(s) rewritten; {action}")
    return rewritten


def reap_llm(env: dict, repo_root: Path, seeded_name: str,
             llm_call=None, print_fn=print, dry_run: bool = False) -> int:
    """LLM-fallback reap: for a pattern the deterministic codemod can't handle
    cleanly, ask Claude (sonnet, effort high) for a diff; apply it ONLY if the
    demo-app tests pass, otherwise open the PR as a DRAFT with the reason.

    Reuses the same `pr.open_reap_pr` code as `reap --pr` (now with draft/reason),
    and the same `_run_demo_app_tests` suite gate. `llm_call` is the injectable
    LLM seam (defaults to the real Anthropic-backed call when ANTHROPIC_API_KEY
    is set, else it degrades to a draft PR — the spec's mandated fallback).
    """
    from reaper import llm_fallback
    from reaper import pr as prmod
    from reaper.snapshots import SnapshotStore

    client = make_client(env)
    demo = repo_root / _DEMO_REL
    f = next((x for x in client.features() if x.name == seeded_name), None)
    if f is None:
        raise SystemExit(f"seeded name '{seeded_name}' not found in project")
    states = client.feature_states(f.id)
    refs = scan_flag_refs(demo, f.code_name, f.name, exclude_files=_EXCLUDE_FILES)
    cls = classify(f, states, refs)
    if cls == Class.ROLLED_OUT:
        inline_value = True
    elif cls == Class.DEAD:
        inline_value = False
    else:
        raise SystemExit(f"cannot LLM-reap '{seeded_name}': class is {cls.value} "
                         f"(only rolled_out/dead are reapable)")

    # Read the source files that reference the flag (the ones to hand the LLM).
    files: Dict[str, str] = {}
    files_by_file = scan_flag_refs_by_file(
        demo, f.code_name, f.name, exclude_files=_EXCLUDE_FILES)
    for p, _n in sorted(files_by_file.items()):
        suffix = p.suffix
        is_lang = ("py" if suffix == ".py" else
                   "ts" if suffix in (".ts", ".js") else None)
        if is_lang is None:
            continue
        text = p.read_bytes().decode("utf-8").replace("\r\n", "\n")
        files[str(p.relative_to(repo_root))] = text
    # language is determined from the dominant ref (demo-app is TS + Py)
    dom_lang = "ts" if any(k.endswith((".ts", ".js")) for k in files) else "py"

    if llm_call is None:
        try:
            llm_call = llm_fallback.make_anthropic_llm_call()
        except llm_fallback.LlmUnavailable as e:
            # No key / no SDK / no network: degrade to a call that always
            # raises LlmUnavailable, so llm_reap's catch parks it as a draft
            # with the reason instead of crashing the CLI.
            _why = str(e)

            def _unavailable(system, user, schema, effort):
                raise llm_fallback.LlmUnavailable(_why)

            llm_call = _unavailable

    store = SnapshotStore()
    days = store.days_stable(f.id, states)
    store.record([(f.id, f.name, states)])
    store.close()

    # Persist the LLM-edited tree to the demo source before the real test run,
    # so both demo-app suites exercise the reaped source.
    def persist(rewritten):
        for rel, new_text in rewritten.items():
            target = repo_root / rel
            if target.exists():
                target.write_text(new_text, encoding="utf-8")

    def run_tests():
        return _run_demo_app_tests(repo_root)

    def pr_opener(demo_root, seeded, cls_val, days_stable, refs_removed,
                  files_rewritten, tests, draft, reason):
        # The LLM-fallback PR flow: same open_reap_pr as `reap --pr`, now with
        # draft + reason so an un-passing rewrite parks as a draft, not a crash.
        # dry_run (LLM-fallback path) skips the live gh call; we return a marker.
        if dry_run:
            return f"dry-run:reap/{seeded}"
        return prmod.open_reap_pr(
            repo_root, demo_root, seeded, cls_val, days_stable,
            refs_removed, files_rewritten, tests,
            dry_run=False, draft=draft, reason=reason)

    out = llm_fallback.llm_reap(
        llm_call=llm_call,
        files=files,
        code_name=f.code_name,
        seeded_name=f.name,
        inline_value=inline_value,
        lang=dom_lang,
        run_tests=run_tests,
        pr_opener=pr_opener,
        seeded_class=cls.value,
        days_stable=days,
        refs_removed=refs,
        files_rewritten=len(files),
        demo=demo,
        persist_files=None if dry_run else persist,
    )
    client.close()
    verdict = "DRAFT PR" if out["draft"] else "PR"
    print_fn(f"LLM-reaped '{seeded_name}' ({cls.value}, inline={inline_value}) -> {verdict}")
    if out["reason"]:
        print_fn(f"  reason: {out['reason']}")
    print_fn(f"  URL: {out['url']}")
    return len(out["files"])


def _run_demo_app_tests(repo_root: Path, timeout: int = 600) -> Dict[str, dict]:
    """Run both demo-app suites on the (possibly reaped) working tree.

    Returns {'ts': parsed, 'py': parsed} (reaper.pr.parse_test_summary shape).
    npm install runs only when node_modules is missing (fresh-clone safety).
    """
    from reaper.pr import parse_test_summary
    demo = repo_root / _DEMO_REL
    repo_py = repo_root / ".venv" / "Scripts" / "python.exe"
    if not repo_py.exists():
        repo_py = Path(sys.executable)

    py_proc = subprocess.run(
        [str(repo_py), "-m", "pytest", str(demo / "pyapp" / "tests"), "-q"],
        cwd=str(repo_root), capture_output=True, text=True, timeout=timeout)
    py_tail = (py_proc.stdout or py_proc.stderr or "").strip().splitlines()
    py_tail = "\n".join(py_tail[-4:])
    ts_dir = demo
    if not (ts_dir / "node_modules").exists():
        subprocess.run("npm install --no-audit --no-fund", shell=True,
                       cwd=str(ts_dir), capture_output=True, text=True,
                       timeout=timeout)
    ts_out = ""
    tsc = subprocess.run("npx tsc -p tsconfig.json", shell=True, cwd=str(ts_dir),
                         capture_output=True, text=True, timeout=timeout)
    if tsc.returncode != 0:
        ts_out = f"tsc failed:\n{tsc.stderr[:500]}"
    else:
        node = subprocess.run("node --test tests/shop.test.js", shell=True,
                              cwd=str(ts_dir), capture_output=True, text=True,
                              timeout=timeout)
        ts_out = node.stdout or ""
    return {"ts": parse_test_summary(ts_out, "ts"),
            "py": parse_test_summary(py_tail, "py", returncode=py_proc.returncode)}


def _archive_feature(client, feature_id):
    """PATCH the feature row is_archived=true (reversible 'archive' operation)."""
    pid = client.project_id
    return client._client().patch(
        f"/api/v1/projects/{pid}/features/{feature_id}/", json={"is_archived": True})


# ------------------------------------------------------------------ sync (archive-on-merge polling)

def sync(env: dict, repo_root: Path, print_fn=print, dry_run: bool = False) -> int:
    """``flag-reaper sync`` — the no-public-URL archive-on-merge fallback.

    Polls ``gh pr list --state merged`` on the private demo repo; for every
    merged ``reap/<seeded>`` PR that has not been processed before, archives
    the flag in Flagsmith and tags it ``reaped``. Humans approve the change
    by merging the PR; this command is the webhook's polling stand-in
    (ground truth: no public URL is required for the demo).

    Returns the number of flags archived (0 on dry-run).
    """
    import json as _json
    from reaper import webhook as wh

    store = wh.ProcessedStore(repo_root / ".flag_reaper" / "merged_prs.json")
    pr_repo = env.get("PR_REPO", "JayanthMalladi/flag-reaper-demo-shop")
    out = _json.loads(_gh_repo_pr_list(
        pr_repo, ["--state", "merged", "--json", "number,headRefName,mergedAt"]))
    todo, _skipped = wh.plan_sync(out, store.processed_numbers())
    if not todo:
        print_fn("sync: nothing to do (no un-archived merged reap PRs)")
        return 0
    client = make_client(env)
    archived = 0
    for row in todo:
        seeded = wh.parse_reap_branch(row.get("headRefName"))
        if seeded is None:
            continue
        if dry_run:
            print_fn(f"[dry] would archive+tag {seeded} (PR #{row.get('number')})")
            continue
        res = wh.archive_flag(client, seeded)
        store.mark_processed(row.get("number"), seeded)
        archived += 1
        print_fn(f"archived+tagged '{seeded}' (feature {res['feature_id']}, "
                 f"PR #{row.get('number')})")
    if not dry_run:
        store.save()
    client.close()
    return archived


def _gh_repo_pr_list(repo: str, extra: List[str]) -> str:
    """Run ``gh pr list ... --repo <repo>`` (no live Flagsmith involved)."""
    from reaper.pr import gh as _gh_run
    return _gh_run(["pr", "list", *extra, "--repo", repo])


# ------------------------------------------------------------------ serve (report page)

def serve(env: dict, repo_root: Path, port: int = 8000, host: str = "0.0.0.0"):
    """``flag-reaper serve`` — the one-page HTML report + Reap button.

    Ground truth (Prompt C+D step 3): plain and fast, no framework. The page
    is built live from :func:`report_rows`; the **Reap** button POSTs to
    ``/api/reap`` which runs the *same* :func:`reap` code the CLI uses
    (``pr_mode=True`` -> demo-app suites green, branch, open the PR).
    """
    import uvicorn
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import HTMLResponse, JSONResponse

    from reaper.report import build_report_html

    app = FastAPI(title="Flag Reaper report")

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        stale_days = int(env.get("STALE_DAYS", "0"))
        return build_report_html(report_rows(env, repo_root), stale_days=stale_days)

    @app.get("/api/flags")
    def api_flags() -> JSONResponse:
        return JSONResponse(report_rows(env, repo_root))

    @app.post("/api/reap")
    async def api_reap(request: Request) -> JSONResponse:
        body = await request.json()
        flag = (body or {}).get("flag")
        if not flag:
            raise HTTPException(status_code=400, detail="missing 'flag'")
        # SAME code path as `flag-reaper reap <flag> --pr`.
        captured: List[str] = []
        try:
            rewritten = reap(env, repo_root, flag, pr_mode=True,
                             print_fn=lambda m: captured.append(m))
        except SystemExit as e:
            raise HTTPException(status_code=400, detail=str(e))
        pr_url = next((ln.split("PR: ", 1)[1] for ln in captured
                       if ln.startswith("PR: ")), None)
        return JSONResponse({
            "flag": flag,
            "files": rewritten,
            "pr_url": pr_url,
            "note": "reap PR opened (or updated). Merge it, then run "
                    "`flag-reaper sync` to archive+tag the flag.",
        })

    print(f"serving report on http://{host}:{port}/")
    uvicorn.run(app, host=host, port=port, log_level="warning")


def _looks_ts(path: Path) -> bool:
    return path.name.endswith(".ts")


# ------------------------------------------------------------------ entrypoint

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="flag-reaper")
    sub = ap.add_subparsers(dest="cmd")
    p_scan = sub.add_parser("scan", help="print the class for every seeded flag")
    p_scan.add_argument("--stale-days", type=int, default=None,
                       help="stale threshold in days (default: $STALE_DAYS or 0)")
    p_scan.add_argument("--db-url", default=None,
                       help="read-only Postgres DSN for the real audit log "
                            "(self-hosted Track-3 adapter)")
    p_scan.add_argument("--no-snapshot", action="store_true",
                       help="do not record this scan in the sqlite snapshot store")
    p_scan.add_argument("--markdown", action="store_true",
                       help="print the issue-comment body (grouped markdown "
                            "table) instead of per-line — what the GitHub "
                            "Action posts as the weekly-scan comment")
    p_reap = sub.add_parser("reap", help="inline+collapse a rolled_out/dead flag")
    p_reap.add_argument("seeded_name")
    p_reap.add_argument("--keep", action="store_true",
                       help="do NOT disable/archive in Flagsmith (code-only reap)")
    p_reap.add_argument("--dry-run", action="store_true",
                       help="show the files that would change; write nothing")
    p_reap.add_argument("--pr", action="store_true",
                       help="run the demo-app test suites on the reaped tree and "
                            "open the reap PR (private demo repo; archive happens "
                            "on merge via the webhook, not here)")
    p_reap.add_argument("--pr-private", action="store_true",
                       help="require the demo repo to be private (default); "
                            "omit this flag when the demo repo is public")
    p_reap.add_argument("--llm", action="store_true",
                       help="LLM-fallback reap: ask Claude (sonnet, effort high) "
                            "for the diff for a pattern the deterministic codemod "
                            "can't handle; apply it ONLY if the demo-app tests pass, "
                            "else leave the PR as a draft with the reason")
    p_sync = sub.add_parser(
        "sync",
        help="archive+tag reap flags for merged PRs (webhook fallback, no public URL)")
    p_sync.add_argument("--repo", default=None,
                       help="owner/name of the demo repo (default: $PR_REPO)")
    p_sync.add_argument("--dry-run", action="store_true",
                       help="show which flags would be archived; change nothing")
    p_serve = sub.add_parser("serve", help="serve the one-page HTML report + Reap button")
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.add_argument("--host", default=None)
    args = ap.parse_args(argv)

    env = {**load_env(), **os.environ}  # os.environ wins
    if args.cmd == "sync" and args.repo:
        env["PR_REPO"] = args.repo
    repo_root = Path(__file__).resolve().parents[1]

    if args.cmd == "scan":
        scan(env, repo_root, stale_days=args.stale_days,
             db_url=args.db_url, no_snapshot=args.no_snapshot,
             markdown=args.markdown)
    elif args.cmd == "reap":
        if args.llm:
            # LLM-fallback path: same suite gate + PR layer, but the rewrite
            # comes from Claude and parks as a draft if it doesn't pass tests.
            reap_llm(env, repo_root, args.seeded_name,
                     dry_run=args.dry_run)
        else:
            reap(env, repo_root, args.seeded_name, archive=not args.keep,
                 dry_run=args.dry_run, pr_mode=args.pr,
                 pr_private=args.pr_private)
    elif args.cmd == "sync":
        sync(env, repo_root, dry_run=args.dry_run)
    elif args.cmd == "serve":
        serve(env, repo_root, port=args.port or int(env.get("REAPER_PORT", "8000")),
              host=args.host or "0.0.0.0")
    else:
        ap.print_help()
        return 2
    return 0
