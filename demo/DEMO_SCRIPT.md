# Flag Reaper — Demo Beat Sheet (2–3 min total)

Recorded as a screen capture of three beats against the live self-hosted stack.
`demo/record_demo.py` captures a **real terminal transcript** of the 90-second
loop (scan → reap `--pr` → merge → sync) and `demo/render.py` renders it to
`demo.gif` / `demo.mp4`. The polished narration below is for a screen capture.

Timings target **~150s** total (problem 20s + live loop 90s + self-host 20s).

---

## BEAT 1 — The problem (~20s)
> "Feature flags are fast to add and slow to remove, so they rot. The rolled-out
> and fully-off ones stay wired into your code as dead conditionals — and on the
> free, self-hosted Flagsmith build, stale-flag detection and the audit history
> are locked away behind the paid plans. **Flag Reaper** finds the finished flags
> and removes the dead code for you, behind a pull request a human approves."

On-screen: the `flag-reaper scan` output listing the six flags and their classes,
calling out `new_checkout_flow  ROLLED_OUT` — "rolled out: safe to reap."

## BEAT 2 — The live loop (~90s)
> "Here the whole thing runs against a self-hosted Flagsmith and a small demo
> shop. I run `reap` on the rolled-out flag. It rewrites the dead branch out of
> both the TypeScript and Python shops, runs both of their test suites on the
> reaped tree, and opens a pull request — with a plain-English summary table.
> I merge the PR the way a human would. And on merge, the webhook archives the
> flag in Flagsmith and tags it `reaped`. The app behaves exactly as before,
> and the dead branch is gone."

On-screen (four commands, each with its real output):
1. `flag-reaper scan` — the class of every flag.
2. `flag-reaper reap new_checkout_flow --pr` — files rewritten + `PR: …/pull/N`
   (CI green shown on the PR page).
3. *(human)* merge the PR — `gh pr merge N --squash` → `MERGED`.
4. `flag-reaper sync` — `archived+tagged 'new_checkout_flow'`.

## BEAT 3 — How to self-host (~20s)
> "One command: `docker compose up` brings up Flagsmith, the reaper report page,
> and both demo shops, and seeds everything automatically. On a truly fresh
> instance you create the first admin once in the Flagsmith web UI, then re-run
> the seed — it tells you exactly that. Everything else is automatic. That's the
> whole thing: a free add-on that closes the loop from 'this flag is done' to
> 'the dead code is merged out,' with a human approving every change."

On-screen: `docker compose up` log + the report page at `:8010` + the two shops
returning live flag-driven values.

---

## Notes for the recorder
- **Repeatable:** `record_demo.py` uses `legacy_discount_banner` (DEAD) and
  self-restores (re-checks the demo tree + un-archives the flag), so the demo
  can be re-recorded any number of times. Swap `FLAG` in the script to
  `new_checkout_flow` for the rolled-out variant.
- **The terminal GIF/MP4** is a genuine capture of the real loop (no
  fabrication) and is committed alongside this beat sheet. The *polished*
  20/90/20 screen capture (with the UI: report page, PR page, Flagsmith
  dashboard) is the final 2–3 min deliverable for submission.
- Keep the Flagsmith instance demo-ready: at least one rolled-out or dead flag
  must be **not** archived so the loop has something to reap.
