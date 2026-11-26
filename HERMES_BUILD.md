# Flag Reaper: build plan + prompts for Hermes

Track 3 ("Build on Open Source Flagsmith"). Hacking: **Nov 26 8:00 AM to Nov 29 8:00 PM IST**. 2 people, Python + TypeScript, Docker.

## The idea in one breath
Flagsmith only detects stale flags on its paid Scale-up/Enterprise plans, and even then someone has to delete the dead code
by hand. **Flag Reaper** is a free, self-hosted add-on for open-source Flagsmith. It finds flags that are finished, then opens
a GitHub pull request that removes the dead branch from the code, with tests passing. When a human merges the PR, it archives
the flag in Flagsmith. Humans approve every change.

## Demo moment (60-90 s of the video)
1. Self-hosted Flagsmith shows a flag `new_checkout` that has been 100% on in every environment for 45 days.
2. Run `flag-reaper scan`: the report lists it as **Rolled out: safe to reap**, with 3 code references in the demo app.
3. Click **Reap** (or run `flag-reaper reap new_checkout`): a PR appears that deletes the `else` branch and the flag check,
   with the test suite green in CI and a plain-English summary.
4. Merge the PR. A webhook archives the flag in Flagsmith and tags it `reaped`. The demo app behaves exactly as before.

## Scope (in / out)
In: flag classifier, code reference scan (TS + Python), deterministic codemod for common patterns, LLM rewrite fallback that
must pass tests, GitHub PR, archive-on-merge, a one-page report, a GitHub Action, `docker compose up` for everything.
Out: other languages, other git hosts, multi-repo, auth/users, Flagsmith SaaS-only features.

## Architecture
```
docker compose:  flagsmith (official image) + postgres  |  reaper (Python FastAPI)  |  demo-app (TS + Python, uses flags)
reaper/
  flagsmith_client.py   Admin API: projects, features, feature states per environment, audit log, tags, archive
  classify.py           per flag: ROLLED_OUT (on 100% everywhere) | DEAD (off everywhere) | UNUSED (0 code refs) | ACTIVE,
                        plus days since last change (audit log); threshold default 30 days, configurable
  coderefs.py           ripgrep for flag keys across the repo -> file, line, pattern kind
  codemod/              ts.py + py.py: rewrite known patterns (if/else on has_feature/isFeatureEnabled/getValue,
                        ternaries, early returns), keep the live branch, drop the dead one, remove unused imports
  llm_fallback.py       for patterns the codemod can't handle: Claude proposes a diff; accepted ONLY if tests pass
  pr.py                 branch, commit, run tests, open PR with summary table (flag, state, days stale, refs removed)
  webhook.py            GitHub "PR merged" -> archive flag in Flagsmith + tag `reaped`
  report.py             one HTML page: flags by class, Reap buttons
  cli.py                flag-reaper scan | reap <flag> | serve
action/action.yml       GitHub Action: weekly scan, comment the report on an issue
```
Check every Admin API path against your own instance's Swagger page (`http://localhost:8000/api/v1/docs/`) before you code it.
Auth is the organisation API key in the header `Authorization: Api-Key <key>`.

## Judging fit (25% each)
- Use of Flagsmith: self-hosted Flagsmith, Admin API, environments, audit log, tags, archive. Plus a reusable add-on.
- Impact: flag debt is a real pain in the scraped corpus (stale flags, flag debt). It saves real cleanup time, and every change is approved by a human.
- Creativity: it closes the loop from detection all the way to a merged code change. That is the part nobody automates.
- Demo: one flag goes from stale to PR to merged to archived in about 90 seconds.

---

## Prompt A: tonight (head start on Flagsmith setup is allowed)
> Create `D:/hermes/toggle-wars/flag-reaper/` as a new git repo. Do NOT write product code yet (hacking opens Nov 26 8:00 IST).
> Only set up the environment:
> 1. Write `docker-compose.yml` that runs the official open-source Flagsmith (`flagsmith/flagsmith` image + postgres) on port 8000.
>    Start it, create an admin user, an organisation, a project "demo-shop" and environments "dev" and "prod".
> 2. Save the organisation API key and the environment keys to `.env` (git-ignored). Never print the keys in chat.
> 3. Open `http://localhost:8000/api/v1/docs/` and write `notes/flagsmith_api.md`: the exact paths, methods and example responses for
>    listing features, feature states per environment, the audit log, tags, and archiving/deleting a feature. Test each one with curl.
> 4. Report: Flagsmith version, which of those endpoints work, and anything that is missing on the open-source build.

## Prompt B: Nov 26, 8:00 AM, day 1 (core loop)
> In `flag-reaper/`, following `HERMES_BUILD.md`, build in this order. Write a test first for each module. Run them with pytest:
> 1. `demo-app/`: a small TS (Express) + Python (FastAPI) shop that uses 6 flags through the Flagsmith SDKs: 2 rolled out
>    (on everywhere), 1 dead (off everywhere), 1 unused (no code refs), 2 active. Add a test suite that covers both branches of each flag.
>    Seed those 6 flags in Flagsmith with a script, and backdate nothing: use the real audit log, and make the stale threshold configurable (use 0 days for the demo).
> 2. `reaper/flagsmith_client.py`, `classify.py`, `coderefs.py`, `cli.py scan`. Done when `flag-reaper scan` prints the right class for all 6 flags.
> 3. `codemod/ts.py` and `codemod/py.py` for the if/else, ternary and early-return patterns used in demo-app. Done when reaping each
>    rolled-out/dead flag leaves demo-app's tests green and `git diff` shows only the dead branch removed.
> Use parallel subagents for independent modules (demo-app, client+classify, coderefs, codemods). Report what passes at the end of the day.

## Prompt C: day 2 (PR loop + approval)
> 4. `pr.py`: branch, commit, run tests, push to a public GitHub repo `flag-reaper-demo-shop`, open a PR with the summary table.
> 5. `webhook.py`: on PR merged, archive the flag in Flagsmith and tag it `reaped`. Test with a real merge.
> 6. `llm_fallback.py`: for one deliberately awkward pattern in demo-app (a nested condition), ask Claude (sonnet, effort high) for a diff.
>    Apply it only if the tests pass, otherwise leave the PR as a draft and explain why. Use the same tool-based structured output as `app/llm.py`.
> 7. `report.py` + `cli.py serve`: one HTML page with flags by class and a Reap button that calls the same code as the CLI.

## Prompt D: day 3 (reuse + polish)
> 8. `action/action.yml`: a weekly scan that posts the report as an issue comment.
> 9. One-command start: `docker compose up` brings up Flagsmith, the reaper and demo-app, with the seed script run automatically.
>    Test it from a fresh clone on a clean folder.
> 10. README: the problem (quote 2-3 real pains from `runs/flagsmith/pains.jsonl`, with links), a 30-second quick start, an architecture diagram,
>     how the human approval works, and limits.

## Prompt E: day 4, by Nov 29 4:00 PM IST (ship)
> 11. Record the demo following "Demo moment" above (2-3 min total: problem 20 s, live loop 90 s, how to self-host 20 s).
> 12. Final check from a fresh clone, then make the repo public and submit: repo URL, README, demo video. Submit before 6:00 PM IST,
>     leaving 2 hours of buffer before the 8:00 PM cutoff.

## Risks and fallbacks
- An Admin API endpoint is missing on the open-source build: use the audit log or feature-state `updated_at` fields instead, and note it in the README.
- The codemod gets too broad: support only the patterns in demo-app, and send everything else to the LLM fallback as a draft PR.
- The relay is flaky: the LLM fallback is optional in the demo, and the deterministic codemod is the main path.

---

## Changes after Prompt A (Nov 26). These override anything above.
- Flagsmith runs on **host port 8080** (8000 is taken). Use `FLAGSMITH_URL` from `.env` everywhere, never a hard-coded port.
- **Auth:** org master API keys don't work on admin endpoints in v6.3.0. The reaper logs in with the admin credentials from `.env`
  (`POST /api/v1/auth/login/` gives `Authorization: Token <token>`) and refreshes the token on a 401.
- **Audit log is empty through the API on the free/open-source build** (rows exist in the `audit_auditlog` table, but the API
  filters them to a 0-day window). So "days since last change" comes from, in order:
  1. the feature-state / feature timestamps that `notes/flagsmith_api.md` shows (`updated_at` / `created_at`), if present;
  2. the reaper's own **snapshot store** (sqlite): every `scan` records each flag's state per environment, and "stable since" is the
     first snapshot with the current state;
  3. optional `--db-url` read-only adapter that reads `audit_auditlog` directly from the self-hosted Postgres. Only self-hosters can
     do this, so it's a good Track 3 talking point. Keep it behind a flag and read-only.
  For the demo, use a stale threshold of 0 days.
- Environments are addressed by `api_key`, tags use `label`, archive is `PATCH is_archived=true`, the `?archived=` filter does nothing
  (filter on each item's `is_archived`), and the SDK key goes in the `X-Environment-Key` header.
- README pitch line: "On the free and self-hosted builds, Flagsmith's audit history and stale-flag detection are locked away.
  Flag Reaper gives self-hosters both, and then removes the dead code for you."

## Prompt B (revised, start now: we're about 4 hours into day 1)
> Hacking is open. The pick is final: **Flag Reaper**. Read `HERMES_BUILD.md` in full, including "Changes after Prompt A", and
> `notes/flagsmith_api.md`. In `D:/hermes/toggle-wars/flag-reaper/`, write a failing test first for each module, then build:
> 1. `demo-app/`: a small TS (Express) + Python (FastAPI) shop using 6 flags through the Flagsmith SDKs (2 rolled out, 1 dead,
>    1 unused, 2 active), with tests covering both branches of every flag. Add `seed_flags.py` to create and set those 6 flags in dev and prod.
> 2. `reaper/flagsmith_client.py` (token login + refresh, features, feature states per env, tags, archive),
>    `reaper/snapshots.py` (sqlite), `reaper/classify.py`, `reaper/coderefs.py`, and `reaper/cli.py scan`.
>    Done when `flag-reaper scan` labels all 6 flags correctly against the live Flagsmith on 8080.
> 3. `reaper/codemod/ts.py` and `reaper/codemod/py.py` for the if/else, ternary and early-return patterns in demo-app.
>    Done when reaping each rolled-out or dead flag leaves demo-app's tests green and the diff removes only the dead branch.
> Run the independent modules (demo-app, client + snapshots + classify, coderefs, codemods) as parallel subagents, then integrate.
> Commit after each module passes. At the end of the day, report which tests pass, what's left, and any API surprises.

## Prompt C+D (unattended, ~3 hours; paste this one before stepping away)
> Day 1 core is done and verified (commit f89ee60). Continue Flag Reaper per `HERMES_BUILD.md` ("Changes after Prompt A" wins), working
> unattended for the next 3 hours. Keep tests green and commit after each step. After every step, append one line to `STATUS.md`:
> time IST, step, done or blocked, test counts. A coordinator reads that file every 15 minutes.
> 1. `reaper/pr.py`: create a PRIVATE GitHub repo `flag-reaper-demo-shop` (via the `gh` CLI already logged in), push demo-app to it,
>    and have `flag-reaper reap <flag> --pr` branch, run demo-app tests, commit, push and open a PR with a summary table
>    (flag, class, days stable, refs removed, tests). Don't make anything public; we flip it at submission.
> 2. `reaper/webhook.py` + `flag-reaper serve`: on "PR merged" (GitHub webhook, or `flag-reaper sync` polling `gh pr list --state merged`
>    as a fallback that needs no public URL), archive the flag in Flagsmith and tag it `reaped`. Test with a real merge on a throwaway flag.
> 3. `reaper/report.py`: one HTML page served by `flag-reaper serve` listing flags by class, days stable and code refs, with a Reap
>    button that calls the same code as the CLI. Plain and fast, no framework.
> 4. `reaper/llm_fallback.py` (optional, only if steps 1-3 are done): one nested-condition case in demo-app goes to Claude; apply the diff only
>    if tests pass, otherwise open the PR as a draft with the reason. Reuse the tool-based structured output from the harness `app/llm.py`.
> 5. `action/action.yml`: a weekly scan that posts the report as an issue comment.
> 6. One command: `docker compose up` brings up Flagsmith, the reaper (serve) and demo-app, and runs the seed. Test it from a fresh clone in a temp folder.
> If something blocks for more than 20 minutes, write it in `STATUS.md`, skip to the next step, and come back to it later.
> Never print or commit keys. Don't delete Flagsmith data other than throwaway test flags.
