# Flag Reaper

Self-hosted **Flagsmith (open-source)** environment for the Flag Reaper
idea: a local feature-flag service you can point clients + tooling at.

Stack (via Docker Compose):
- `flagsmith/flagsmith:latest` (app v6.3.0) — API + web UI
- `postgres:15` — persistent data
- `redis:7` — cache / realtime

## Quick start

```bash
docker compose up -d          # starts the stack
python3 setup_flagsmith.py    # (idempotent) admin user + org + demo-shop project
                              #   + dev/prod envs; writes keys to .env (git-ignored)
```

UI:        http://localhost:8080
REST API:  http://localhost:8080/api/v1/
Swagger:   http://localhost:8080/api/v1/docs/

> The host port is `FLAGSMITH_PORT` (default **8080** because port 8000 was
> taken by another local app on this machine). Set `FLAGSMITH_PORT=8000` in
> `.env` or the environment to use 8000 instead. The container always listens
> on `:8000` internally.

## Files

| File | Purpose |
|---|---|
| `docker-compose.yml` | flagsmith + postgres + redis. `DATABASE_URL`/`REDIS_URL` (this image ignores `POSTGRES_*`), trust auth on the docker network (`POSTGRES_HOST_AUTH_METHOD: trust` — dev sandbox only), `DJANGO_ALLOWED_HOSTS` (the image does **not** read `ALLOWED_HOSTS`), admin registration enabled. |
| `setup_flagsmith.py` | Idempotent bootstrap: registers the admin (`ADMIN_EMAIL`/`ADMIN_PASSWORD`, else random), creates the org + `demo-shop` project + `dev`/`prod` environments, and writes all keys + ids into `.env` (never prints key values). |
| `.env.example` | Documents the `.env` shape (the real `.env` is git-ignored). |
| `notes/flagsmith_api.md` | **API reference**: exact paths/methods/example responses for listing features, per-environment feature states, audit log, tags, archive/delete — each curl-tested against the live instance. |
| `notes/api_tests.sh` | Re-runs every curl test in the notes (reads keys from `.env`, masks them in output). |

## Keys (in git-ignored `.env`)

- `ORGANISATION_API_KEY` — a Master API Key for the org.
- `DEV_API_KEY` / `PROD_API_KEY` — the environment API keys.
- `ADMIN_EMAIL` / `ADMIN_PASSWORD` — the created admin user.

Note on the OSS build (see `notes/flagsmith_api.md` §"Missing"): admin REST
auth works with the login token; the org master key is issued but does not
authenticate admin endpoints; the audit log API is empty on the free plan
(rows are written but the 0-day visibility window filters them out); the SDK
reads the env key from the `X-Environment-Key` header.
