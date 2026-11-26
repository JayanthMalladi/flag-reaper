"""demo/reset_demo_repo.py — reset the private demo repo to the reaper's seeded
`demo-app` baseline so the live-loop demo is deterministic and re-recordable.

Why: the demo repo's `main` drifts as reaps get merged (each merged reap
inlines a flag). `prepare_pr` builds each reap branch from the reaper's seeded
HEAD `demo-app` (all six flags), so re-reaping a flag whose baseline no longer
matches the drifted `main` produces a CONFLICTING branch. This resets `main`
back to the seeded baseline and deletes the stale remote `reap/*` branches, so
the next `reap <flag> --pr` opens a clean, mergeable PR.

Safe: the repo is private scratch (flipped public at submission). Uses
`pr.prepare_pr`'s byte-exact `git archive HEAD demo-app` baseline, so what is
pushed is exactly what the reaper diffs against.

Usage:
    .venv/Scripts/python.exe demo/reset_demo_repo.py
"""
from __future__ import annotations
import io
import json
import shutil
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from reaper import pr  # noqa: E402

MIRROR = ROOT / ".pr_mirror" / "shop"
REPO = "JayanthMalladi/flag-reaper-demo-shop"


def _git(args, cwd, check=True):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True,
                       text=True, timeout=180)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {cwd}: "
                           f"{(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout


def _seeded_baseline(ws: Path) -> None:
    """Lay the reaper's seeded `demo-app` (git archive HEAD) into ws."""
    arch = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD", "demo-app"],
                          capture_output=True, timeout=180)
    if arch.returncode != 0:
        raise RuntimeError(f"git archive failed: {arch.stderr.decode('utf-8','replace')[:200]}")
    tf = tarfile.open(fileobj=io.BytesIO(arch.stdout))
    for m in tf.getmembers():
        parts = m.name.split("/", 1)
        if parts[0] != "demo-app" or len(parts) < 2 or not parts[1]:
            continue
        rel = parts[1]
        if m.isdir():
            (ws / rel).mkdir(parents=True, exist_ok=True)
        else:
            f = tf.extractfile(m)
            dest = ws / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if f:
                dest.write_bytes(f.read())


def main():
    import tempfile
    print(f"resetting demo repo {REPO} main -> reaper seeded demo-app baseline")
    tmp = Path(tempfile.mkdtemp(prefix="fr-reset-"))
    ws = tmp / "ws"
    ws.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(ws)],
                   capture_output=True, text=True)
    _git(["config", "user.email", "flag-reaper@local"], ws)
    _git(["config", "user.name", "Flag Reaper"], ws)
    _git(["remote", "add", "origin", f"https://github.com/{REPO}.git"], ws)

    _git(["fetch", "origin", "main"], ws, check=False)
    _seeded_baseline(ws)
    _git(["add", "-A"], ws)
    _git(["commit", "-m", "demo-app baseline (seeded, all six flags)",
          "--allow-empty"], ws)
    _git(["push", "-f", "origin", "HEAD:main"], ws)
    print("  pushed force-reset main to the seeded baseline")

    # delete all remote reap/* branches (from the fresh mirror's ls-remote)
    ls = _git(["ls-remote", "--heads", "origin"], ws, check=False).strip()
    for line in ls.splitlines():
        name = line.split("\t")[-1].strip().split("refs/heads/")[-1]
        if name.startswith("reap/"):
            _git(["push", "origin", f":{name}"], ws, check=False)
            print(f"  deleted remote branch {name}")
    shutil.rmtree(tmp, ignore_errors=True)
    print("done. Next `reap <flag> --pr` will open a clean, mergeable PR.")


if __name__ == "__main__":
    main()
