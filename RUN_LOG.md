# RUN_LOG.md — Flag Reaper build ops log

## 2026-11-26 — build session (per task brief; HERMES_BUILD.md authored here since it was absent)

- [11:3x] Preflight: Flagsmith stack healthy on :8080 (flagsmith app v6.3.0, postgres, redis).
  Delegation pinned `claude-haiku-5-5` / `BroCode` (matches standing preference — no config change).
- [11:3x] `HERMES_BUILD.md` MISSING from repo → authored it from the task brief (order, TDD,
  done-definitions, fan-out). Flagged to user in report.
- [11:3x] Authored `CONTRACT.md` (shared 6-flag table, 3 patterns, provider-seam test pattern,
  reaper API surface, reap semantics, file layout). All subagents build against it.
- [11:3x] `uv venv .venv` + `uv pip install pytest fastapi uvicorn httpx psycopg2-binary`
  (all import OK) + `flagsmith` 6.7.0 (SDK importable in venv).
- [11:3x] Created scaffold: `reaper/__init__.py`, `codemod/__init__.py`, `tests/`,
  `reaper/tests/conftest.py` (self-contained SimpleNamespace fixtures — no import of modules
  under test, so the two reaper/tests writers stay independent), `pytest.ini`.
- [11:3x] Cleaned live Flagsmith: hard-deleted 2 leftover test features (flag-reaper-demo, arch-d).
  `demo-shop` project now has 0 features → ready to seed the 6.
- [11:3x] Fanning out 4 parallel subagents (demo-app; client+classify; coderefs; codemods).
- [13:1x] 4 subagents returned GREEN (demo-app 17ts+19py; reaper 31; codemod 44). I re-ran
  every suite myself — confirmed: reaper 31, codemod 44, demo-app 19 (py) + 17 (ts).
- [13:2x] Wrote `reaper/cli.py` (scan + reap) + `reaper/__main__.py` (serial glue; not
  fanned out because it depends on the other modules existing).
- [13:3x] Live seed: `seed_flags.py` needed 3 fixes (env key read via `api_key` not `key`;
  `initial_value` sent as string; per-env state PATCHed instead of POST-colliding with the
  auto-created default state). All 6 flags now seeded dev+prod per CONTRACT.
- [13:4x] `flag-reaper scan` → exactly the 6 CONTRACT classes (ROLLED_OUT ×2, DEAD,
  UNUSED refs=0, ACTIVE ×2). Done-def #2 MET.
- [14:0x] First reap revealed 2 real defects: (1) `cli.py` read_text/write_text translated
  the repo's CRLF endings → whole-file diff churn; (2) codemods only collapsed single-line
  canonical shapes, but demo-app uses multi-line blocks → dead branch scaffolding stayed.
- [14:3x] Fixed both (commit 460a258): byte-safe CLI writes + block-aware `ts.py`/`py.py`
  (single- AND multi-line if/else, ternary, early-return guard; idempotent, no rescan
  loop). 44 codemod tests still green.
- [14:5x] Reap rewrites test files too → corrupts the accessor tests. Split the migration:
  source files → codemod, test files → new `reaper/testprune.py` (drops the reaped flag's
  now-dead-branch route assertions + py param rows; leaves seam/accessor lines green;
  `.js` tests prune under the TS grammar). 7 testprune unit tests green. Demo tests:
  flattened 3 multi-line dict asserts to single lines; decoupled the shared `/price`
  route per flag (commit f89ee60).
- [15:0x] Verified the reap done-def #3: from pristine, reaping EACH of the 3 flags
  (new_checkout_flow, dark_mode legacy rolled-out/dead) individually leaves BOTH demo-app
  suites green (TS 17/17, PY 17/17) and `git diff` shows only the dead branch removed
  (surgical, no CRLF churn). Stacked 3-flag reap also green (PY 15 pass + 1 skip).
- [15:1x] Restored demo-app to pristine (committed baseline keeps all 6 flags so
  `flag-reaper scan` still prints 6 classes). Git clean. Final: 101 py + 17 ts green.
- [END] All 3 done-definitions MET and orchestrator-verified (no self-reported counts):
  (1) demo-app 6-flag TS+Py shop + both-branch test suite + idempotent seed_flags.py.
  (2) `flag-reaper scan` prints the right class for all 6 flags (live, against seeded API).
  (3) reaping each rolled-out/dead flag leaves demo-app tests green with a surgical
  git diff (only the dead branch removed). 4 commits on main.

## Step 6 — one-command `docker compose up` (Flagsmith + reaper-serve + 2 shops, auto-seed)
- [15:0x] Built the step-6 image files: `Dockerfile.reaper` (python:3.12-slim + git;
  serves `flag-reaper serve` on :8010), `Dockerfile.demo-ts` (node:22-alpine, `npm ci` +
  `tsc` build), `Dockerfile.demo-py` (python:3.12-slim, pip install + `python -m pyapp.run`),
  `.dockerignore` (keeps `.env`/secrets/build junk out of layers), `docker/entrypoint.sh`,
  `demo-app/pyapp/run.py` + `requirements.txt` (the py shop's live entrypoint, kept OUTSIDE
  the demo source tree so it adds zero flag refs).
- [15:1x] Made `setup_flagsmith.py` + `demo-app/seed_flags.py` docker-compatible and
  OSS-build-tolerant: `host()` prefers `$FLAGSMITH_HOST` (in-network `http://flagsmith:8000`)
  over the host `.env`; a shape-tolerant `results()` helper hides the bare-list vs
  `{"results":[…]}` envelope difference; `save_env` preserves existing non-empty keys and
  the in-network host. Bootstrap is admin-LOGIN-first (the OSS build's `POST
  /accounts/register/` returns 405; only the Web-UI-created first admin works via API).
- [15:2x] `docker/entrypoint.sh` first used the dash-unsupported `${!key}` indirect form and
  crash-looped both python-slim (dash) and node-alpine (busybox ash). Rewrote POSIX-safe:
  a `sh -n` check under dash + an `eval "_frset=\${$key+x}"` "is it set?" test. Verified the
  precedence (compose-provided env vars WIN; `.env` fills only the unset API-key gaps).
- [15:3x] First real Flagsmith-SDK starts surfaced two genuine bugs (the hermetic suites use
  the stub provider, so only Docker catches them). Fixed both, test-first:
  - Name-casing: demo source looks flags up by the camelCase CODE name
    (`flags["newCheckoutFlow"]`) but Flagsmith stores each feature under its snake_case
    SEEDED name (`new_checkout_flow`) and BOTH SDKs match exactly on the seeded name.
    Added a pure, generic camel->snake bridge (`toFeatureName` in `src/flags.ts`,
    `to_feature_name` in `pyapp/flags.py`) inside the production providers only (the stub
    stays keyed on the raw code name). Proven live: `hasFeature("new_checkout_flow")` ->
    true, `hasFeature("newCheckoutFlow")` -> false.
  - py API root: the py SDK builds `environment_flags_url = urljoin(api_url, "flags/")` and
    its default is `https://edge.api.flagsmith.com/api/v1/` — it needs the root INCLUDING
    `/api/v1`. `run.py` was passing the bare host root, so it fetched the SPA HTML. Added
    `api_root()` (idempotent) to normalize it; the py SDK kwarg is also
    `environment_refresh_interval_seconds` (not `refresh_flag_interval`).
  - The TS provider also needed Node's global `fetch` passed to `init()` (the SDK's default
    transport is `XMLHttpRequest`, undefined in Node) and `app.ts` now `await`s the provider's
    `ready` promise (8s timeout guard) before the first request, so responses reflect LIVE
    values, not the `false` fallback.
- [15:4x] Regression I introduced + caught: the new name-bridge tests named the UNUSED flag
  (`betaWaitlist`/`beta_waitlist`) as test vectors; the reaper scans the demo test dirs, so
  `beta_waitlist` went refs=4 -> ACTIVE (must stay refs=0 -> UNUSED per CONTRACT). Rewrote
  both test files to use SYNTHETIC names only, so no seeded flag is referenced. Confirmed
  live in Docker: `beta_waitlist` -> UNUSED refs=0 again.
- [15:5x] `docker compose up` brings up the whole stack and it works end-to-end:
  Flagsmith (healthy, :8080 host / :8000 in-network) + postgres + redis + `seed` (bootstrap:
  login -> org -> project demo-shop -> dev/prod -> 6 flags -> write keys to `.env`,
  exit 0) + `reaper` (serve report :8010; `/api/flags` live-classifies all 6) + `demo-app-ts`
  (:3000) + `demo-app-py` (:8091). Both shops serve LIVE dev values: `/checkout` -> new,
  `/theme` -> dark, `/shipping` -> 2-day, banner off (dead), loyalty off (dev). Classification
  is CONTRACT-correct in Docker: ROLLED_OUT x2, DEAD, UNUSED (beta refs=0), ACTIVE x2.
  Tests: reaper 76, py demo 32 (27 shop + 5 name-bridge), TS demo 20 (17 shop + 3 name-bridge)
  — all green. `.env` (secrets) is gitignored and NOT committed.
- [END step 6] One-command `docker compose up` done-def MET: Flagsmith + reaper-serve +
  both demo shops come up, seed runs automatically, and every flag class is correct.

## Known OSS gaps / caveats (carried into the report)
- Flagsmith OSS free-plan: `GET /audit/audit/` is API-present but returns 0 rows
  (`audit_log_visibility_days` defaults to 0); `reaper/flagsmith_client.py` handles this
  with a clearly-marked `audit_entries_from_postgres` psql fallback (not invoked in unit
  tests).
- Host port 8080 (container listens on 8000) — 8000 is taken by the user's to-do app.
- `reap` archives the feature but does NOT disable its live state: inlining hardcodes the
  surviving value, so the live state must keep matching what the reaped code now always
  does. `--keep` (default in the demo) skips even the archive; `--dry-run` writes nothing.
