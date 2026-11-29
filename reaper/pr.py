"""reaper.pr — the PR loop: branch, commit, push, open a reap PR.

Ground truth (HERMES_BUILD.md Prompt C+D step 1): a reap opens a GitHub pull
request on the private demo repo ``flag-reaper-demo-shop`` that deletes the
dead branch, with the demo-app test results and a plain-English summary.
Nothing is made public; the repo is flipped public at submission time.

Split:
* pure helpers (unit-tested): :func:`reap_branch_name`, :func:`summary_table`,
  :func:`pr_body`, :func:`parse_test_summary`, :func:`test_summary_compact`.
* live layer (integration-verified, hermetic unit tests never touch it):
  :func:`gh`, :func:`ensure_repo`, :func:`sync_mirror`, :func:`open_reap_pr`.
  The live layer shells out to ``gh`` (already authenticated) and keeps a
  local git mirror under ``<repo>/.pr_mirror/`` (gitignored).

Secrets rule: no tokens are ever printed or committed; only non-secret
identifiers (repo name, PR number, test counts) are returned/logged.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence

__all__ = [
    "REPO_NAME", "reap_branch_name", "summary_table", "pr_body",
    "parse_test_summary", "test_summary_compact",
    "gh", "gh_owner", "ensure_repo", "prepare_pr", "open_reap_pr",
]

#: The private demo repo (ground truth: create it private, flip at submission).
REPO_NAME = "flag-reaper-demo-shop"

#: Local git mirror of the demo repo (gitignored).
MIRROR_REL = Path(".pr_mirror") / "shop"


# ------------------------------------------------------------------ pure helpers

def reap_branch_name(seeded_name: str) -> str:
    """The reap branch name: ``reap/<seeded>`` (webhook step parses this back)."""
    return f"reap/{seeded_name}"


def _cell(v) -> str:
    """Table cell: None/unknown -> 'unknown', never a blank cell."""
    return "unknown" if v is None else str(v)


def summary_table(rows: Sequence[dict]) -> str:
    """Markdown summary table: flag | class | days stable | refs removed |
    files | tests."""
    lines = [
        "| flag | class | days stable | refs removed | files | tests |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append(
            f"| {_cell(r.get('flag'))} | {_cell(r.get('class'))} "
            f"| {_cell(r.get('days_stable'))} | {_cell(r.get('refs_removed'))} "
            f"| {_cell(r.get('files'))} | {_cell(r.get('tests'))} |")
    return "\n".join(lines)


def pr_body(seeded_name: str, cls_value: str, rows: Sequence[dict],
            days_stable: Optional[int], inline_value: bool) -> str:
    """The PR description: plain-English summary + table + merge contract."""
    if cls_value == "ROLLED_OUT":
        what = ("is on in every environment and is safe to reap: its ON "
                "behaviour is now hardcoded, and the dead OFF branch is "
                "removed.")
    elif cls_value == "DEAD":
        what = ("is off in every environment (dead): the surviving OFF "
                "behaviour is hardcoded and the unreachable ON branch is "
                "removed.")
    else:
        what = "is being reaped."
    stable_txt = f"{days_stable} days" if days_stable is not None \
        else "an unknown number of days"
    return f"""## Reap `{seeded_name}` ({cls_value})

{seeded_name} {what}

**State:** {cls_value}. Stable in this state for {stable_txt} (stale
threshold: 0 days for the demo; the reaper records its own snapshots — the
open-source audit API returns no rows, so "stable since" comes from the
reaper's snapshot store, never backdated).

**Code change:** the flag reference is inlined to `{inline_value}` and the
dead branch is deleted; demo-app tests were pruned of the removed branch's
assertions. Everything else is untouched.

{summary_table(rows)}

**Approval contract:** when this PR is merged, the reaper webhook archives
`{seeded_name}` in Flagsmith and tags it `reaped`. The live app behaves
exactly as before (the surviving branch's value is now hardcoded).
"""


def parse_test_summary(text: str, lang: str, returncode: Optional[int] = None) -> dict:
    """Parse a pytest / node --test summary tail into
    ``{passed, skipped, failed, ok}``.

    ``ok`` prefers explicit counts; when the tail has no counts (e.g. pytest
    captured under -q shows only dots) it falls back to the process
    ``returncode`` (0 = green).
    """
    out = {"passed": 0, "skipped": 0, "failed": 0, "ok": False}
    if lang == "py":
        m = re.search(r"(\d+) passed", text)
        if m:
            out["passed"] = int(m.group(1))
        s = re.search(r"(\d+) skipped", text)
        if s:
            out["skipped"] = int(s.group(1))
        f = re.search(r"(\d+) failed", text)
        out["failed"] = int(f.group(1)) if f else 0
        if out["failed"] == 0 and out["passed"] == 0 and returncode is not None:
            out["ok"] = returncode == 0          # dot-only tail: trust the exit code
        else:
            out["ok"] = out["failed"] == 0 and out["passed"] > 0
    else:  # node --test
        m = re.search(r"# pass (\d+)", text)
        out["passed"] = int(m.group(1)) if m else 0
        f = re.search(r"# fail (\d+)", text)
        out["failed"] = int(f.group(1)) if f else 0
        out["ok"] = out["failed"] == 0 and out["passed"] > 0
    return out


def test_summary_compact(parsed: dict) -> str:
    """'17/17' or '15/15+1s'; 'ok' when only the exit code was captured."""
    if not parsed.get("passed") and not parsed.get("failed"):
        return "ok" if parsed.get("ok") else "FAIL"
    base = f"{parsed['passed']}/{parsed['passed'] + parsed['failed']}"
    if parsed.get("skipped"):
        base += f"+{parsed['skipped']}s"
    return base


# ------------------------------------------------------------------ live layer

def gh(args: Sequence[str], cwd: Optional[Path] = None, timeout: int = 120,
      check: bool = True) -> str:
    """Run a ``gh`` command; return stdout. Raises on non-zero (check=True).

    Never prints tokens or credentials — only the subcommand's own output,
    which is filtered to non-secret identifiers by callers.
    """
    cmd = ["gh", *args]
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                          capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed ({proc.returncode}): "
                           f"{(proc.stderr or proc.stdout).strip()[:400]}")
    return proc.stdout


def gh_owner() -> str:
    out = gh(["api", "user", "-q", ".login"], check=True)
    return out.strip()


def _mirror_dir(repo_root: Path) -> Path:
    return repo_root / MIRROR_REL


def ensure_repo(repo_root: Path, private: bool = True) -> str:
    """Create the private demo repo if it does not exist; return owner/name."""
    owner = gh_owner()
    repo = f"{owner}/{REPO_NAME}"
    proc = subprocess.run(["gh", "repo", "view", repo, "--json", "isPrivate"],
                          capture_output=True, text=True, timeout=60)
    if proc.returncode == 0:
        import json
        try:
            priv = json.loads(proc.stdout or "{}").get("isPrivate", True)
        except json.JSONDecodeError:
            priv = True
        if private and not priv:
            raise RuntimeError(f"{repo} exists but is not private; refusing")
        return repo
    # does not exist -> create it private
    args = ["gh", "repo", "create", f"{owner}/{REPO_NAME}",
            "--private" if private else "--public",
            "--description", "Flag Reaper demo shop (private until submission)"]
    subprocess.run(args, capture_output=True, text=True, timeout=120, check=True)
    return repo


def _git(args: Sequence[str], cwd: Path, timeout: int = 180,
         check: bool = True) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd),
                          capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {cwd}: "
                           f"{proc.stderr.strip()[:400]}")
    return proc.stdout


def _archive_baseline(repo_root: Path, ws: Path) -> None:
    """Extract the pristine (HEAD) demo-app into the mirror workspace.

    ``git archive HEAD demo-app`` is the byte-exact pre-reap tree — the branch
    diff against main is then exactly the reap change and nothing else.
    """
    arch = subprocess.run(["git", "-C", str(repo_root), "archive", "HEAD", "demo-app"],
                          capture_output=True, timeout=180)
    if arch.returncode != 0:
        raise RuntimeError("git archive of the demo-app baseline failed: "
                           f"{arch.stderr.decode('utf-8', 'replace').strip()[:200]}")
    import tarfile, io
    ws.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(arch.stdout)) as tf:
        for m in tf.getmembers():
            # strip the leading demo-app/ component (keep the rest RELATIVE —
            # on Windows a leading '/' in the joined path would resolve to the
            # drive root, so the remainder must never be absolute).
            parts = m.name.split("/", 1)
            if parts[0] != "demo-app" or len(parts) < 2 or not parts[1]:
                continue
            m.name = parts[1]
            if m.isdir():
                (ws / m.name).mkdir(parents=True, exist_ok=True)
            elif m.isfile():
                data = tf.extractfile(m)
                dest = ws / m.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data.read() if data else b"")


def prepare_pr(repo_root: Path, demo_app: Path, repo: str, branch: str,
               message: str) -> Path:
    """Prepare the PR branch in the local mirror; return the workspace path.

    Layout guarantee: ``main`` = pristine demo-app (from the repo HEAD),
    ``branch`` = main + the current (reaped) demo-app working tree. So the PR
    diff is exactly the reap change.
    """
    mirror = _mirror_dir(repo_root)
    mirror.mkdir(parents=True, exist_ok=True)
    ws = mirror
    src_url = f"https://github.com/{repo}.git"

    if not (ws / ".git").exists():
        subprocess.run(["git", "init", "-b", "main", str(ws)],
                       capture_output=True, text=True, timeout=180)
        _git(["config", "user.email", "flag-reaper@local"], ws)
        _git(["config", "user.name", "Flag Reaper"], ws)
    # origin: add if fresh, re-point if it already exists
    add = subprocess.run(["git", "remote", "add", "origin", src_url],
                         cwd=str(ws), capture_output=True, text=True)
    if add.returncode != 0:
        _git(["remote", "set-url", "origin", src_url], ws)
    _git(["fetch", "origin", "--prune"], ws, check=False)

    # main: pristine baseline
    has_main = subprocess.run(["git", "rev-parse", "--quiet", "--verify",
                              "refs/remotes/origin/main"],
                              cwd=str(ws), capture_output=True).returncode == 0
    if not has_main:
        _git(["checkout", "--orphan", "main"], ws, check=False)
        _archive_baseline(repo_root, ws)
        _git(["add", "-A"], ws)
        _git(["commit", "-m", "demo-app baseline (pre-reap)"], ws)
        _git(["push", "-u", "origin", "main"], ws)
    else:
        _git(["checkout", "main"], ws)
        _git(["reset", "--hard", "origin/main"], ws)
        _archive_baseline(repo_root, ws)
        _git(["add", "-A"], ws)
        # If the seeded baseline differs from remote main, commit it as a CHILD
        # of origin/main — NEVER amend. Amending an (orphan) root rewrites the
        # root object, so the reap branch built off it shares no ancestry with
        # remote main ("branch has no history in common with main"). Then push
        # main so remote main == this baseline root; the branch shares that root.
        if _git(["status", "--porcelain"], ws).strip() != "":
            _git(["commit", "-m", "demo-app baseline (seeded, all six flags)"],
                 ws)
        _git(["push", "-f", "origin", "main"], ws, check=False)

    # branch: main + the reaped working tree
    _git(["checkout", "-B", branch], ws)
    _sync_files(demo_app, ws)
    _git(["add", "-A"], ws)
    if _git(["status", "--porcelain"], ws).strip() != "":
        _git(["commit", "-m", message], ws)
    _git(["push", "--force-with-lease", "origin", branch], ws)
    return ws


def _sync_files(src_root: Path, dst_root: Path) -> None:
    """Copy demo-app source into the mirror workspace (byte-exact)."""
    for f in sorted(src_root.rglob("*")):
        if f.is_dir():
            continue
        rel = f.relative_to(src_root)
        # never copy build artifacts / local state
        parts = rel.parts
        if parts and parts[0] in ("node_modules", "dist", "__pycache__",
                                  "build", ".pytest_cache"):
            continue
        if f.suffix == ".pyc":
            continue
        dest = dst_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(f), str(dest))
    # drop files that vanished from the source tree (e.g. removed tests)
    for f in list(dst_root.rglob("*")):
        if f.is_dir() or not f.name.endswith((".py", ".ts", ".js", ".json",
                                              ".md", ".yml", ".yaml")):
            continue
        if f.name in ("tsconfig.json", "package.json") and \
           f.parent.name in ("node_modules",):
            continue
        if not (src_root / f.relative_to(dst_root)).exists() and \
           f.name != "package.json" and f.name != "tsconfig.json" and \
           f.parent.name not in ("node_modules",):
            _git(["rm", "-f", "--", str(f.relative_to(dst_root))],
                 dst_root, check=False)


def open_reap_pr(repo_root: Path, demo_app: Path, seeded_name: str,
                 cls_value: str, days_stable: Optional[int],
                 refs_removed: int, files_rewritten: int,
                 test_results: Dict[str, dict],
                 private: bool = True,
                 dry_run: bool = False, draft: bool = False,
                 reason: str = "") -> str:
    """Run the full PR flow; return the PR URL (or '' on dry run).

    test_results: {'ts': parsed, 'py': parsed} from parse_test_summary.
    A NON-draft PR refuses to open when either suite is red. A DRAFT PR is the
    LLM-fallback's parking spot: when the rewrite did NOT pass the tests (or
    the LLM could not produce one at all), the PR is still opened — but as a
    draft, with ``reason`` written into the body so a human can finish it.
    """
    ts = test_results.get("ts", {})
    py = test_results.get("py", {})
    if not draft and (not ts.get("ok") or not py.get("ok")):
        raise RuntimeError(
            "demo-app tests are not green; refusing to open the reap PR "
            f"(ts={test_summary_compact(ts)}, py={test_summary_compact(py)})")

    branch = reap_branch_name(seeded_name)
    repo = ensure_repo(repo_root, private=private)
    ws = prepare_pr(repo_root, demo_app, repo, branch,
                    f"Reap {seeded_name}: inline {cls_value} value, remove dead branch")

    if dry_run:
        return f"dry-run:{repo}/{branch}"

    title = (f"Reap {seeded_name} ({cls_value}): remove dead branch")
    rows = [{
        "flag": seeded_name,
        "class": cls_value,
        "days_stable": days_stable,
        "refs_removed": refs_removed,
        "files": files_rewritten,
        "tests": f"ts {test_summary_compact(ts)} / py {test_summary_compact(py)}",
    }]
    body = pr_body(seeded_name, cls_value, rows, days_stable,
                   inline_value=(cls_value == "ROLLED_OUT"))
    args = ["pr", "create", "--repo", repo, "--head", branch,
            "--title", title, "--body", body, "--base", "main"]
    if draft:
        # A draft: mark it, explain why, and don't let the red-test gate block it.
        args[2] = "DRAFT: " + title
        why = (reason or
               "Left as a draft: the automated rewrite did not pass the "
               "demo-app test suite, so it was not opened for merge.")
        banner = (
            "## :warning: DRAFT — automatic flag-reaper (LLM fallback)\n\n"
            + why + "\n\n"
            + f"_Demo-app suites: ts {test_summary_compact(ts)} / py "
            + f"{test_summary_compact(py)}. A human should finish/review before "
            + f"merging. Merging archives `{seeded_name}` in Flagsmith and tags it "
            + "`reaped`._\n\n---\n\n")
        args[6] = banner + body
        args.append("--draft")
    out = gh(args, cwd=repo_root)
    url = out.strip().splitlines()[-1] if out.strip() else ""
    return url
