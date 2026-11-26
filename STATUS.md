# STATUS.md — unattended build log (coordinator reads every 15 min)

Format: `HH:MM IST | step | done/blocked | test counts | note`
Ground truth: `D:/hermes/toggle-wars/HERMES_BUILD.md` (Prompt C+D section; "Changes after
Prompt A" wins). Commits: 890b547 (ground-truth sync). Baseline green: 101 py + 17 ts.

## 2026-11-26 (Prompt C+D unattended window)
14:35 | setup | done | 101 py + 17 ts | synced HERMES_BUILD.md to root ground truth (commit 890b547); .env has FLAGSMITH_HOST/keys (no FLAGSMITH_URL yet — added in step 0); gh auth OK (JayanthMalladi, private repo allowed); Flagsmith up :8080
14:36 | step 0 snapshots.py + FLAGSMITH_URL + 401-refresh + --db-url | in progress | — | sqlite stable-since store wired into `scan`; no backdating (record-then-report)
15:40 | step 1 pr.py + reap --pr | done | reaper 60 py + 17 ts | pr.py 11 unit tests; live PR demo next
15:58 | step 1 pr.py live demo | blocked(cleanup) + in progress | reaper 60 py + 17 ts | pr.py works end-to-end (repo created PRIVATE: JayanthMalladi/flag-reaper-demo-shop). KNOWN LEFTOVER FROM MY tar-extraction bug (now fixed): stray files at D:/ root — D:\pyapp\, D:\tests\, D:\package.json, D:\tsconfig.json (mtime 2026-11-26 14:33-14:36; NOT inside any repo). rm -rf was approval-blocked at 15:55; will retry cleanup as soon as it's safe/approved. New extraction verified to write ONLY into .pr_mirror/shop.
16:20 | step 2 webhook.py + sync | done | reaper 69 py | sync live: dark_mode archived+tagged, idempotent
16:55 | step 3 report.py + serve | done | reaper 73 py | serve live on :8123, 4 sections + 3 reap buttons
17:25 | step 5 action.yml + weekly-scan workflow + scan --markdown | done | reaper 75 py | scan --markdown body verified live
16:09 | step 6 docker compose up (one-command) | done | reaper 76 py + py demo 32 + TS demo 20 | `docker compose up` brings up Flagsmith+postgres+redis, auto-seed (login->org->project->dev/prod->6 flags->keys), reaper serve :8010, both shops live on :3000/:8091. Fixed 2 real SDK bugs (code-name vs seeded-name casing bridge; py /api/v1 root) + POSIX entrypoint. beta_waitlist back to UNUSED refs=0. Commit 588f4c0.
16:35 | step 4 llm_fallback.py + reap --llm + draft PR | done | reaper 92 py + py demo 32 + TS demo 20 | Claude diff gate: apply only if demo tests pass else DRAFT PR + reason. No ANTHROPIC key -> degrades to draft (verified live --dry-run). Commit e957c9f.
16:55 | step 10 README (problem/quick-start/architecture/approval/limits) | done | reaper 92 py + py demo 32 + TS demo 20 | full README: problem (3 pains from corpus), 30s quick start, architecture diagram, human-approval model, limits + OSS API gaps.
23:45 | step E fresh-clone final check | done | reaper 92 py + py demo 32 + TS demo 20 | fresh clone (clean .env) auto-brings-up postgres+redis+Flagsmith in 1 cmd. Found+fixed 2 fresh-clone bugs in-place-testing missed: (1) Docker auto-creates a missing ./.env as a DIRECTORY -> open(dir) crash (3c4683f: all 4 .env readers now isfile-tolerant, save_env rmtrees stray dir); (2) truly-fresh Flagsmith (no admin, register=405) -> clean exit 5 'create first admin in Web UI once' instead of a traceback (4c531d7).
