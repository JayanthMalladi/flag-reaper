# HERMES_BUILD.md — Flag Reaper build plan

Authoritative build spec for the **Flag Reaper** modules. This file was missing from
the repo; it was authored from the task brief on 2026-11-26. If a later `HERMES_BUILD.md`
supersedes it, that one wins.

Conventions carried from the hackathon-harness `HERMES.md` (adopted, not re-stated in full):
- **TDD:** write the test first, make it pass, then the smallest implementation.
- **Ops log:** every step lands in `RUN_LOG.md` (timestamped).
- **Phase gates:** build the modules in the listed order; don't over-run past the requested scope.
- **Commit discipline:** one logical commit per module; keys/`.env` never committed.
- **No fabricated results:** a "pass" only counts if a real test runner printed it.

## Modules, in build order

1. **`demo-app/`** — a small shop: Express+TypeScript (`demo-app/src`) + FastAPI+Python
   (`demo-app/pyapp`). Uses **6 flags** through the Flagsmith SDK surface
   (implementations call the SDK; tests inject a deterministic provider stub).
   - 2 **rolled-out** (enabled in dev *and* prod), 1 **dead** (disabled everywhere, still
     referenced in code), 1 **unused** (seeded but zero code references), 2 **active**
     (dev and prod differ).
   - Test suite covers **both branches of each flag**.
   - `seed_flags.py` seeds all 6 flags into **dev** and **prod** over the admin API.
   - **Backdate nothing:** the reaper reads the real audit log; the "stale" threshold is
     configurable (`STALE_DAYS`, default **0** for the demo).
2. **`reaper/flagsmith_client.py`** + **`reaper/classify.py`** — thin admin-API client and
   the pure classification rule.
3. **`reaper/coderefs.py`** — scans a source tree for references to a flag name.
4. **`codemod/ts.py`** + **`codemod/py.py`** — source rewrites for the three patterns
   used in demo-app (if/else, ternary, early-return).
5. **`reaper/cli.py` scan** — glue: client → coderefs → classify → print the class for
   every flag. **Done when `flag-reaper scan` prints the right class for all 6 flags.**

## Done-definitions

- **demo-app:** both TS and Python test suites green; `seed_flags.py` reports all 6 flags
  present in dev and prod; every flag has a test that toggles both branches.
- **client+classify:** unit tests pass (client mocked; classify is pure).
- **coderefs:** unit tests pass on a fixture tree; `scan_flag_refs(tree, name)` returns the
  correct count/paths for a present and an absent flag.
- **codemods:** applying the codemod to a rolled-out flag inlines the ON value and deletes
  the dead branch; applying it to a dead flag inlines OFF. **Done when reaping each
  rolled-out/dead flag leaves demo-app's tests green and `git diff` shows only the dead
  branch removed** (no unrelated churn).
- **cli scan:** prints exactly the 6 classes from the flag table in `CONTRACT.md`.

## Parallel fan-out (independent modules)

- `demo-app` (incl. seed script + test suite) — 1 subagent
- `client + classify` (+ their tests) — 1 subagent
- `coderefs` (+ its test) — 1 subagent
- `codemods ts + py` (+ unit tests on inline samples) — 1 subagent

`cli.py scan` and the final "reap leaves tests green + clean diff" verification are **serial
integration steps** (they depend on demo-app + client + classify + coderefs all existing),
done last.
