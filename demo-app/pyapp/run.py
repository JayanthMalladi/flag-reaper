"""Live entrypoint for the Python demo shop: wire the real Flagsmith provider
from the environment, then serve the FastAPI app.

Mirrors demo-app/src/app.ts (the TS shop's provider wiring). This file
references ONLY the generic flag accessor (never a specific flag), so it adds
zero code refs to any flag — the reaper's classification of the 6 seeded flags
is unaffected by its presence.

Provider selection (pure, testable):
    NODE_ENV=dev  -> DEV_API_KEY ;  else PROD_API_KEY
    host = $FLAGSMITH_HOST (fallback $FLAGSMITH_URL, then http://localhost:8080)
    a key present  -> Flagsmith SDK provider
    no key         -> deterministic stub provider (all flags off)
"""
from __future__ import annotations

import os
from typing import Optional, Tuple

from pyapp.flags import (
    make_flagsmith_provider,
    make_stub_provider,
    set_provider,
)
from pyapp.main import create_app

__all__ = ["load_dotenv", "select_provider_mode", "build_provider", "main"]


def load_dotenv(path: Optional[str] = None) -> int:
    """Populate ``os.environ`` from a ``.env`` file, WITHOUT overriding keys
    that are already set (the orchestrator's env wins).

    This is how a demo-app container picks up the API keys that the
    ``bootstrap`` service wrote into the shared ``.env`` at its own startup —
    no flag-specific reference, so it adds zero refs to any flag. Returns the
    number of keys newly set. ``path`` defaults to ``$FLAG_REAPER_ENV_FILE``
    or ``./.env``.
    """
    p = path or os.environ.get("FLAG_REAPER_ENV_FILE") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    # A missing .env — or an empty dir Docker auto-created for the file-bind
    # in a fresh clone — reads as no keys (return 0).
    if not os.path.isfile(p):
        return 0
    set_count = 0
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v
            set_count += 1
    return set_count


def select_provider_mode() -> Tuple[str, Optional[str], Optional[str]]:
    """Pure decision: which provider to build, and its (host, key).

    Returns ('flagsmith', host, key) when a key is present, else
    ('stub', None, None). No SDK construction here, so it is network-free.
    """
    host = (os.environ.get("FLAGSMITH_HOST")
            or os.environ.get("FLAGSMITH_URL")
            or "http://localhost:8080")
    host = host.rstrip("/")
    env_name = os.environ.get("NODE_ENV", "dev")
    key = (os.environ.get("DEV_API_KEY") if env_name == "dev"
           else os.environ.get("PROD_API_KEY"))
    if key:
        return ("flagsmith", host, key)
    return ("stub", None, None)


def build_provider():
    """Build (and install) the provider selected by :func:`select_provider_mode`."""
    mode, host, key = select_provider_mode()
    if mode == "flagsmith":
        # key/host are non-None here (select_provider_mode only returns the
        # 'flagsmith' mode when a key is present).
        assert host is not None and key is not None
        return set_provider(make_flagsmith_provider(host, key)), mode
    return set_provider(make_stub_provider({})), mode


def main() -> None:
    from pyapp.flags import get_provider  # noqa: F401  (expose for tests)
    load_dotenv()          # pick up API keys the bootstrap service wrote into .env
    _, mode = build_provider()
    import uvicorn
    app = create_app()
    port = int(os.environ.get("PORT", "8091"))
    print(f"[flagsmith] py demo shop: provider={mode} port={port} "
          f"host={os.environ.get('FLAGSMITH_HOST', 'localhost:8080')}")
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")


if __name__ == "__main__":
    main()
