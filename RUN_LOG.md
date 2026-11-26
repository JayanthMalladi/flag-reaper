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

## Known OSS gaps / caveats (carried into the report)
- Flagsmith OSS free-plan: `GET /audit/audit/` is API-present but returns 0 rows
  (`audit_log_visibility_days` defaults to 0); `reaper/flagsmith_client.py` handles this
  with a clearly-marked `audit_entries_from_postgres` psql fallback (not invoked in unit
  tests).
- Host port 8080 (container listens on 8000) — 8000 is taken by the user's to-do app.
- `reap` archives the feature but does NOT disable its live state: inlining hardcodes the
  surviving value, so the live state must keep matching what the reaped code now always
  does. `--keep` (default in the demo) skips even the archive; `--dry-run` writes nothing.
