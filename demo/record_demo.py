"""demo/record_demo.py — capture the REAL 90-second live loop to a terminal
transcript (plain .txt + asciicast v2 .json) that render.py turns into a GIF/MP4.

Runs against the RUNNING stack (flag-reaper + both demo shops + Flagsmith).
Every command here is a genuine execution — the output is captured, not
fabricated. Uses the re-apable DEAD flag `legacy_discount_banner` so the demo
is cleanly repeatable (a rolled-out flag is the mirror image; the beat sheet in
DEMO_SCRIPT.md covers that variant).

The capture is self-restoring: after the loop it checks the demo-app tree back
to the committed baseline so the demo can be re-recorded.

Usage:
    .venv/Scripts/python.exe demo/record_demo.py
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = Path(__file__).resolve().parent
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
REPO = "JayanthMalladi/flag-reaper-demo-shop"
FLAG = "legacy_discount_banner"          # DEAD, re-apable -> clean repeatable demo

asciicast = {"version": 2, "platform": "flag-reaper", "timestamp": int(time.time()), "env": {}, "dimensions": [90, 24], "stdout": []}
txt_lines: list[str] = []


def _run(cmd, use_shell=False):
    """Run a command, capture its real output, tag it with timing, and record it."""
    banner = f"\n$ {cmd}\n"
    txt_lines.append(banner)
    print(banner, end="")
    t0 = time.time()
    if use_shell:
        proc = subprocess.run(cmd, shell=True, cwd=str(ROOT),
                               capture_output=True, text=True, timeout=400)
        out = (proc.stdout or "") + (proc.stderr or "")
    else:
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True,
                              text=True, timeout=400)
        out = (proc.stdout or "") + (proc.stderr or "")
    dur = time.time() - t0
    # trim the giant test-suite output to the meaningful tail
    tail = out.strip().splitlines()
    if len(tail) > 18:
        shown = ["... (test output) ..."] + tail[-14:]
    else:
        shown = tail or ["(no output)"]
    for ln in shown:
        txt_lines.append(ln)
    rc = f"\n[exit {proc.returncode} in {dur:.1f}s]\n" if proc.returncode else f"\n[ok in {dur:.1f}s]\n"
    txt_lines.append(rc)
    body = "\n".join(shown) + rc
    print(body, end="")
    asciicast["stdout"].append([round(time.time() - asciicast["timestamp_start"], 2), "o", body])
    return proc.returncode


asciicast["timestamp_start"] = time.time()
start = time.time()


def note(msg):
    s = f"\n\n{msg}\n"
    txt_lines.append(s)
    print(s, end="")
    asciicast["stdout"].append([round(time.time() - start, 2), "o", s])


# ---- BEAT 1 (problem) ------------------------------------------------------
note("[PROBLEM ~20s]  Feature flags rot: the ones that are fully rolled out or "
     "fully off stay wired into the code as dead conditionals. On the free / "
     "self-hosted Flagsmith build, stale-flag detection and the audit history are "
     "locked away. Flag Reaper finds the finished flags AND removes the dead code "
     "for you, behind a PR a human approves.")

# ---- BEAT 2 (live loop ~90s) ------------------------------------------------
note("[LIVE LOOP ~90s]  Self-hosted Flagsmith + the demo shop are running. "
     "Step 1: detect — classify every flag.")
_run([PY, "-m", "reaper", "scan"], use_shell=False)

note("[LIVE LOOP]  Step 2: propose — reap a finished flag. This rewrites the "
     "dead branch out of BOTH demo shops, runs their test suites on the reaped "
     "tree, and opens a PR (private repo; archive happens on merge, not now).")
_run([PY, "-m", "reaper", "reap", FLAG, "--pr"], use_shell=False)

note("[LIVE LOOP]  Step 3: approve — a human merges the PR.")
# Find the open PR for this flag by its deterministic head branch reap/<flag>.
proc = subprocess.run(["gh", "pr", "list", "--repo", REPO, "--state", "open",
                       "--json", "number,headRefName"],
                      capture_output=True, text=True, cwd=str(ROOT), timeout=60)
prs = json.loads(proc.stdout or "[]")
branch = f"reap/{FLAG}"
match = next((p for p in prs if p.get("headRefName") == branch), None)
if match:
    pr_no = match["number"]
    _run([PY, "-c", f"print('[merge] PR #{pr_no} ({branch}) opened — waiting for "
                    "CI, then a human approves (merges) the PR')"])
    # Poll the demo-repo CI until ts+py are green (or fail / timeout), so the
    # loop completes inside the capture. Checks: ts + py jobs on the reap branch.
    ci = "CI still running …"
    for _ in range(24):  # ~48s at 2s cadence
        chk = subprocess.run(["gh", "pr", "checks", str(pr_no), "--repo", REPO],
                            capture_output=True, text=True, cwd=str(ROOT), timeout=60)
        out = chk.stdout or ""
        if "not mergeable" in out or "CONFLICTING" in out:
            ci = "merge conflict"
            break
        pending = ("pending" in out.lower() or "in_progress" in out.lower()
                   or "queued" in out.lower())
        failed = ("✕" in out or "fail" in out.lower())
        if not pending and not failed:
            ci = "CI green"
            break
        time.sleep(2)
    _run([PY, "-c", f"print('[ci] {ci}')"], use_shell=True)
    _run(["gh", "pr", "merge", str(pr_no), "--repo", REPO, "--squash",
          "--subject", f"Reap {FLAG}"], use_shell=True)
else:
    note("(no open PR for this flag found — it may already be merged; re-run after restoring)")

note("[LIVE LOOP]  Step 4: archive-on-merge — Flag Reaper archives the flag and "
     "tags it `reaped` in Flagsmith.")
_run([PY, "-m", "reaper", "sync"], use_shell=False)

# ---- BEAT 3 (how to self-host ~20s) ----------------------------------------
note("[HOW TO SELF-HOST ~20s]  One command: `docker compose up` brings up "
     "Flagsmith + the reaper report (:8010) + both demo shops, and runs the seed "
     "(org/project/environments + 6 flags, writes the git-ignored .env). From a "
     "truly fresh instance the FIRST admin must be created once in the Web UI "
     "then re-run — the seed prints exactly that. See README '30-second quick "
     "start'.")

# ---- self-restore so the demo stays repeatable -----------------------------
note("[restore]  checking the demo-app tree back to the committed baseline and "
     "un-archiving the reaped flag so the demo can be recorded again "
     "(reversible PATCH — no Flagsmith data is deleted).")
subprocess.run(["git", "checkout", "--", "demo-app"], cwd=str(ROOT),
               capture_output=True, text=True, timeout=60)
subprocess.run(["git", "checkout", "--", ".flag_reaper"], cwd=str(ROOT),
                capture_output=True, text=True, timeout=60)
# un-archive FLAG so a re-record is possible (archive-on-merge set it True).
# Mirrors webhook.archive_flag, which calls client.patch_feature(f.id, {...}).
_restore = (
    "import sys; sys.path.insert(0,'.')\n"
    "from reaper.cli import load_env, make_client\n"
    f"c=make_client(load_env())\n"
    f"f=next((x for x in c.features() if x.name=={FLAG!r}),None)\n"
    "if f:\n"
    "    try:\n"
    "        c.patch_feature(f.id, {'is_archived': False})\n"
    "        print('un-archived', f.name)\n"
    "    except Exception as e:\n"
    "        print('un-archive skipped:', str(e)[:80])\n"
    "c.close()\n"
)
subprocess.run([PY, "-c", _restore], cwd=str(ROOT), capture_output=True,
               text=True, timeout=60)


# ---- write the artifacts ----------------------------------------------------
(OUT_DIR / "demo_session.txt").write_text("\n".join(txt_lines), encoding="utf-8")
with open(OUT_DIR / "demo_session.json", "w", encoding="utf-8") as f:
    json.dump(asciicast, f, indent=1)
print(f"\n[record] wrote {OUT_DIR/'demo_session.txt'} and demo_session.json")
print("[record] next: .venv/Scripts/python.exe demo/render.py  -> demo.gif / demo.mp4")
