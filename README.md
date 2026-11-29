# Flag Reaper

**On the free and self-hosted builds, Flagsmith's audit history and stale-flag
detection are locked away. Flag Reaper gives self-hosters both, and then
removes the dead code for you.**

**Demo video:** https://www.youtube.com/watch?v=vJi1CfVK4FE

Flag Reaper is a free, self-hosted add-on for **open-source Flagsmith**. It
finds flags that are *finished* — rolled out to 100% everywhere, or off
everywhere, or never referenced in code at all — then opens a **GitHub pull
request that deletes the dead branch from the code, with the test suite
green**. A human reviews and merges; only then does Flag Reaper archive the
flag in Flagsmith and tag it `reaped`. Humans approve every change.

---

## The problem

Feature flags are fast to add and slow to remove, so they accumulate. This is
a real, documented pain — not a hypothetical one:

- Cobi, co-founder of DevCycle, on the build-up — [https://news.ycombinator.com/item?id=36295460](https://news.ycombinator.com/item?id=36295460)
  > "Most engineers with feature flagging experience are worried about the
  > build-up of stale flags and their code being filled with unnecessary
  > conditionals."
- Flagsmith issue, on why a stale-flag report alone doesn't help — [j5_devto-45]
  > "The flag stays in the code because removing it means opening the file,
  > reading the branch, deciding which arm survives, deleting the other one,
  > and convincing yourself you did not just change behavior in production."
- Flagsmith issue, on stale detection being inaccurate — [j1-184]
  > "Currently, stale flags are determined based solely on creation date…
  > using the date of last evaluation is more correct."

The middle quote is the gap Flag Reaper closes: **a stale-flag report is a
list that never gets worked.** Flag Reaper does the work — and proves it's
safe (tests green, surgical diff) inside a PR a human approves.

---

## 30-second quick start

```bash
git clone <this-repo> && cd flag-reaper
docker compose up        # one command: Flagsmith + postgres + redis, the seed,
                         #   the reaper report (:8010), and both demo shops
                         #   (:3000 TS / :8091 Py). The seed service bootstraps
                         #   the org/project/environments + 6 flags and writes
                         #   the API keys into the git-ignored .env.
```

Then, from a terminal at the repo root:

```bash
flag-reaper scan                        # the 6 flags, each labelled with its class
flag-reaper reap new_checkout_flow --pr # open a PR that removes the dead branch
#  -> see the live example PR: https://github.com/JayanthMalladi/flag-reaper-demo-shop/pull/7
flag-reaper sync                        # archive + tag `reaped` the merged flag
```

The UI is `http://localhost:8080` (Swagger at `/api/v1/docs/`). The host port
is `FLAGSMITH_PORT` (default **8080** on this machine, where 8000 was taken by
another app; set `FLAGSMITH_PORT=8000` to use 8000). The container always
listens on `:8000` internally.

---

## Architecture

```
┌────────────────────────────── docker compose ──────────────────────────────┐
│  flagsmith (official OSS) + postgres + redis        host :8080 / net :8000 │
│                                                                                │
│  reaper (Python FastAPI)  serve: one-page HTML report + Reap button (:8010)  │
│   flagsmith_client.py  Admin API: features, per-env states, tags, archive;    │
│                        login token + refresh on 401                           │
│   classify.py          ROLLED_OUT | DEAD | UNUSED | ACTIVE                    │
│   coderefs.py          scan TS + Py source for flag references                │
│   snapshots.py         sqlite "stable-since" store (never backdates)          │
│   codemod/{ts,py}.py   deterministic: if/else, ternary, early-return collapse  │
│   llm_fallback.py      awkward patterns -> Claude diff, applied only if the   │
│                        tests pass, else parked as a DRAFT PR                 │
│   pr.py                branch, commit, run tests, open the PR                │
│   webhook.py / sync    on merge -> archive + tag `reaped`                    │
│   cli.py               scan | reap | sync | serve                             │
│                                                                                │
│  demo-app  TS/Express shop (:3000)  +  Python/FastAPI shop (:8091)          │
│             6 flags via the Flagsmith SDKs; tests cover both branches        │
└──────────────────────────────────────────────────────────────────────────────┘
        │ PR (private demo repo)                 ▲ merge webhook / sync polling
        ▼                                        │ (archive happens on merge)
     GitHub  flag-reaper-demo-shop  ────────────┘

  action/action.yml + .github/workflows/weekly-scan.yml — weekly scan that
  posts the report as an issue comment; reap-tests.yml runs the demo suites
  on every reap PR.
```

The demo app uses **6 flags** through the Flagsmith SDKs: 2 rolled out (on
everywhere), 1 dead (off everywhere), 1 unused (no code refs), 2 active. The
reaped tree is tested by **both** demo-app suites before the PR opens; a red
suite refuses the PR.

---

## How the human approval works

1. **Detect** — `scan` classifies each flag: `ROLLED_OUT` (on in every env),
   `DEAD` (off in every env), `UNUSED` (zero code refs), `ACTIVE` (mixed).
2. **Propose** — `reap <flag> --pr` runs the deterministic codemod (or, for a
   pattern the codemod can't handle, the LLM fallback), rewrites the source to
   keep the surviving branch, runs **both demo-app test suites on the reaped
   tree**, and opens a PR with a plain-English summary table (flag, class,
   days stable, refs removed, test results).
3. **Approve** — a human reviews the diff (it shows *only* the dead branch
   removed) and merges.
4. **Archive** — the merge (webhook, or `flag-reaper sync` as a no-public-URL
   fallback) sets `is_archived=true` in Flagsmith and tags the flag `reaped`.

Nothing is archived on open; archiving happens only after a human merges. A
failed or risky LLM rewrite is left as a **draft PR** with the reason, not
silently dropped.

---

## "Stable since" — no backdating

The open-source build's audit log is empty through the API (rows exist in
Postgres but the free plan filters them to a 0-day window). So "days since
last change" comes from, in order:

1. feature-state / feature `updated_at` / `created_at` timestamps, if present;
2. the reaper's own **sqlite snapshot store** — every `scan` records each
   flag's state per environment; "stable since" is the *first* snapshot with
   the current state (never backdated);
3. an optional `--db-url` **read-only** Postgres adapter that reads
   `audit_auditlog` directly — self-hosters only (a good Track-3 talking
   point).

The demo uses a 0-day stale threshold.

---

## Limits (by design)

- **Languages:** TypeScript + Python only (the two demo-app languages).
- **Host:** GitHub only (via the `gh` CLI); no other git hosts.
- **Repo scope:** the single demo repo; no multi-repo.
- **Auth:** no user model — the reaper authenticates with the admin
  credentials from `.env` and refreshes the token on a 401.
- **Flagsmith:** self-hosted only; SaaS-only features are out of scope.
- **The deterministic codemod** covers the demo-app patterns (if/else,
  ternary, early-return); anything else goes to the LLM fallback and parks as
  a draft PR if the tests don't pass.

### OSS build API gaps (documented in `notes/flagsmith_api.md`)

- `POST /api/v1/accounts/register/` returns **405** even with admin
  registration enabled — the first admin is created once in the Web UI; the
  bootstrap is login-first.
- `GET /api/v1/auth/` returns only a `users` pointer (no `organisation`/
  `organisation_key`); the org is derived by listing `/organisations/`.
- The organisations list exposes **no** `api_key`.
- The audit log API is empty on the free plan (0-day visibility window).
- The org Master API Key is issued but does **not** authenticate admin
  endpoints in this build — the reaper uses the admin login token instead.
- The Flagsmith SDKs read the environment key from the `X-Environment-Key`
  header.

---

## Files

| Path | Purpose |
|---|---|
| `reaper/` | The add-on: `flagsmith_client`, `classify`, `coderefs`, `snapshots`, `codemod/{ts,py}`, `llm_fallback`, `pr`, `webhook`, `report`, `cli` (`scan \| reap \| sync \| serve`). |
| `demo-app/` | The TS/Express + Python/FastAPI shop, 6 flags, both-branch test suites, `seed_flags.py`, and the live entrypoints (`src/app.ts`, `pyapp/run.py`) kept outside the scanned flag-ref tree. |
| `action/action.yml` | Weekly-scan GitHub Action; posts the report as an issue comment. |
| `.github/workflows/` | `reap-tests.yml` (demo-suite CI on reap PRs) + `weekly-scan.yml`. |
| `setup_flagsmith.py` + `demo-app/seed_flags.py` | Idempotent bootstrap + idempotent 6-flag seeder (docker-compatible, OSS-tolerant). |
| `Dockerfile.*` + `docker/` | One-command `docker compose up` (Flagsmith + reaper-serve + 2 shops + auto-seed). |
| `notes/flagsmith_api.md` | Every Admin API path curl-tested against the live instance. |
| `.env` (git-ignored) | API keys + admin creds — never committed, never printed. |
