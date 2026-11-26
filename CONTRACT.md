# CONTRACT.md — shared definitions for the Flag Reaper build

Every subagent builds against THIS file. Do not deviate on flag names, classes,
patterns, or file layouts; deviate freely on everything else.

## The 6 flags (names are code-identifiers, no dashes)

| # | Flag name (code) | seeded `name` (Flagsmith) | default (dev) | default (prod) | code refs | Class |
|---|---|---|---|---|---|---|
| 1 | `newCheckoutFlow` | `new_checkout_flow` | ON  | ON | yes (all 3 patterns) | **rolled_out** |
| 2 | `darkMode` | `dark_mode` | ON  | ON | yes (all 3 patterns) | **rolled_out** |
| 3 | `legacyDiscountBanner` | `legacy_discount_banner` | OFF | OFF | yes (all 3 patterns) | **dead** |
| 4 | `betaWaitlist` | `beta_waitlist` | ON  | OFF | **zero** | **unused** |
| 5 | `fastShipping` | `fast_shipping` | ON  | OFF | yes (all 3 patterns) | **active** |
| 6 | `loyaltyPoints` | `loyalty_points` | OFF | ON | yes (all 3 patterns) | **active** |

`rolled_out` = enabled in **every** environment AND has code refs.
`dead` = disabled in **every** environment AND has code refs.
`unused` = **zero** code refs (regardless of state).
`active` = neither rolled_out nor dead (state differs per env) AND has code refs.

Flag **values** (for the inliner): rolled_out → inline `true`/ON; dead → inline
`false`/OFF. The `unused` flag has no code to reap.

## The 3 patterns (must appear in BOTH the TS and the Python demo-app, per flag with code refs)

1. **if/else** — `if (<flag>) { ...A... } else { ...B... }`
2. **ternary** — `<flag> ? A : B`
3. **early-return** — `if (!<flag>) return X; // fall through Y`
   (guard: skip the rest when the flag is off)

Flag identifiers in code (ONE canonical identifier per flag, used in BOTH languages
as a string literal — this is what `coderefs` greps for):
- The identifier is the **camelCase code name**, e.g. `"newCheckoutFlow"`, `"loyaltyPoints"`.
- **TypeScript:** `flags["newCheckoutFlow"]` — `flags.ts` exposes a generic accessor with
  an index signature (`flags[name: string]: boolean`); it must NOT name individual flags,
  so the unused flag appears nowhere in `flags.ts`.
- **Python:** `flags.get("loyaltyPoints")` — `pyapp/flags.py` exposes the same generic accessor.
- `betaWaitlist` (unused) appears in NO file under the scan roots (it only exists in
  Flagsmith and in `demo-app/seed_flags.py`, which coderefs excludes by filename).

## Concrete pattern examples (canonical — copy these exact shapes)

The 5 flags that have refs (`newCheckoutFlow`, `darkMode`, `legacyDiscountBanner`,
`fastShipping`, `loyaltyPoints`) each use all 3 patterns. `betaWaitlist` uses none.
Use `F = flags["<codeName>"]` (TS) / `F = flags.get("<codeName>")` (Py) as the local binding.

TS (`demo-app/src/*.ts`):
```
// 1) if/else
if (flags["fastShipping"]) { return "2-day"; } else { return "5-day"; }
// 2) ternary
const price = flags["loyaltyPoints"] ? discounted : base;
// 3) early-return
if (!flags["legacyDiscountBanner"]) { return null; }   // skip the rest when off
```
Python (`demo-app/pyapp/*.py`):
```
if flags.get("fastShipping"): return "2-day"
else: return "5-day"
price = discounted if flags.get("loyaltyPoints") else base
if not flags.get("legacyDiscountBanner"): return None
```
The same shapes exist in both the Express shop and the FastAPI shop so the codemods
have one grammar to learn per language.

## classify precedence (deterministic, pure)

Given `refs>0` vs `0`, and per-env enabled set, and `stale_days`/`last_change_ts`:
1. **unused** if `refs == 0` (checked first, wins over everything).
2. else **rolled_out** if enabled in *every* env.
3. else **dead** if disabled in *every* env.
4. else **active** (mixed).
`stale_days` (default 0 for the demo) marks a flag *stale* when `last_change_ts` is
older than `now - stale_days`; it is a reporting modifier and does **not** change the
4 demo classes (at 0 days every seeded flag is "as-new" → not stale). Keep it in the
signature so it's a real configurable knob for non-demo projects.

## Provider-seam test pattern (hermetic tests, no live Flagsmith required)

- Demo-app modules take a **flag provider** dependency. Production wiring points it at the
  Flagsmith SDK (TS: `flagsmith` package; Python: `flagsmith` package). **Tests inject a
  deterministic stub** provider with fixed values, so the suite passes with zero network.
- The Flagsmith SDK is used at runtime; it does NOT have to be installed to run tests.
- TS: node 22 built-in `node --test` (no Jest/Vitest needed; no `npm i` of test frameworks).
  `npm install typescript @types/node` only if a tsconfig build is used — prefer running
  tests via a TS loader (`node --import tsx` is NOT allowed; use `node --test` with
  plain JS test files that import the compiled/plain-JS modules, OR write the demo-app in
  TS and run `npx tsc` first — subagent picks, but the test command MUST be reproducible).
- Python: run with the repo venv (`flag-reaper/.venv`, created by the orchestrator) that has
  `pytest` (+ `fastapi` + `uvicorn` + `httpx`). No `flagsmith` SDK needed for tests.

## Reaper API surface (reaper package — client+classify subagent implements; others import)

```
reaper.flagsmith_client.FlagsmithClient(base_url, org_key=None, admin_token=None)
    .features() -> list[Feature]                    # GET /projects/{pid}/features/
    .feature_states(feature_id) -> dict[env_key, bool]  # GET /environments/{env_key}/featurestates/
    .environments(project_id) -> list[Environment]
    .audit(project_id, limit=...) -> list[AuditEntry]   # GET /projects/{pid}/audit/  (free plan: empty! see below)
    .patch_feature_state(env_key, fs_id, enabled=None, value=None)  # used by "reap" step
reaper.classify.classify(feature, states, ref_count, stale_days=0, last_change_ts=None) -> Class
    # Class is an enum: ROLLED_OUT | DEAD | UNUSED | ACTIVE
reaper.coderefs.scan_flag_refs(tree, code_name, seeded_name) -> int
    # recursive grep over the demo-app source dirs for either identifier form
reaper.cli (installed as console entry `flag-reaper`; `flag-reaper scan` prints:
    <seeded_name>  <CLASS>  (refs=N)   — one line per flag, 6 lines total, in table order)
```

**Audit-log reality (documented gap, do NOT fight it):** the OSS free-plan API returns
`{"count":0,"results":[]}` for `/projects/{id}/audit/` even though rows exist in the DB
(0-day visibility window). The client's `.audit()` therefore reads **Postgres directly**
(`audit_auditlog` table via the `postgres` service, `psql`/`asyncpg`/`psycopg2` through the
compose network — for local dev use `docker exec`-free TCP on 127.0.0.1:5432 with
`postgres/postgres` trust is NOT exposed to host; use `docker exec flag-reaper-postgres-1
psql ...` from a shell, or map 5432 in compose for dev). For THIS build: `last_change_ts`
is derived from the `created_date`/`live_from` fields the API DOES return plus, where
available, the DB audit rows via a helper that shells out to psql. The **stale threshold
(`STALE_DAYS`, default 0)** means: a flag is "stale" when it has had no change newer than
`now - STALE_DAYS`. At 0 days every flag whose last change predates *now* counts as
changed-at-least-today → for the demo, "dead" simply means disabled-everywhere; the
stale_days knob is the seam for real projects (default 30).

## File layout

```
flag-reaper/
├── demo-app/
│   ├── src/                       # TS Express shop (flags.ts, routes, app.ts)
│   ├── pyapp/                     # Python FastAPI shop (flags.py, main.py)
│   ├── tests/                     # TS tests (node --test)
│   ├── pyapp/tests/               # Python tests (pytest)
│   ├── seed_flags.py              # seeds the 6 flags into dev+prod via admin API; idempotent
│   └── package.json               # express, flagsmith, typescript, @types/node
├── reaper/
│   ├── __init__.py
│   ├── flagsmith_client.py
│   ├── classify.py
│   ├── coderefs.py
│   └── cli.py                     # `flag-reaper scan` / `flag-reaper reap <flag>`
├── codemod/
│   ├── __init__.py
│   ├── ts.py                      # reap_ts(source_text, code_name, inline_value) -> new_text
│   ├── py.py                      # reap_py(source_text, code_name, inline_value) -> new_text
│   └── tests/  (pytest: fixture files, before/after, idempotence, no-churn checks)
└── tests/                         # reaper unit tests (client mocked, classify pure, coderefs fixtures)
```

## Reap semantics (codemod done-definition)

- `reaper/cli.py reap <seeded_name>` for a **rolled_out** flag: replace every
  `flags["<codeName>"]` (TS) / `flags.get("<codeName>")` (Py) reference with the inlined
  `true`/`True`, then run the branch-collapser (dead else removed / early-return guard
  removed). Then disable the feature states in Flagsmith (admin API) and optionally
  archive the feature.
- For a **dead** flag: inline `false`/`False`, collapse the surviving branch, disable
  states (already off), archive the feature.
- **Done:** after reaping each of the 2 rolled-out + 1 dead flags, demo-app's TS+Python
  test suites are green AND `git diff` in demo-app shows ONLY the dead-branch removals
  and the inlining (no unrelated edits, no reformatting churn).

## Env for tests (values in .env, git-ignored)

`FLAGSMITH_HOST=http://localhost:8080`, `PROJECT_ID=1`, `DEV_API_KEY`, `PROD_API_KEY`,
`ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ORGANISATION_API_KEY`. Tests that hit the live API are
marked `@pytest.mark.live` and skipped by default; the hermetic suite must pass with no
Flagsmith running.
