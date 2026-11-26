"""Generic flag accessor for the py demo-app.

`flags` exposes ONLY a generic ``.get(name)`` surface — it must NOT name
individual flags, so the unused flag appears nowhere in this file. Code refs use the canonical form: ``flags.get("<codeName>")``.
"""
from __future__ import annotations

import threading
from typing import Dict, Optional

__all__ = [
    "FlagProvider",
    "make_stub_provider",
    "make_flagsmith_provider",
    "set_provider",
    "get_provider",
    "flags",
    "to_feature_name",
    "api_root",
]

import re


def to_feature_name(code_name: str) -> str:
    """camelCase CODE name -> snake_case SEEDED (feature) name.

    The demo source names flags by the camelCase code name
    (``flags.get("newCheckoutFlow")``) but Flagsmith stores each feature under
    its snake_case seeded name (``new_checkout_flow``) and the py SDK matches
    EXACTLY on that seeded name, so the production provider must bridge the
    two. This pure, generic transform names no flag, so the unused flag (zero
    code refs) is unaffected by its presence here.
    """
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", code_name)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    return s.lower()


def api_root(host: str) -> str:
    """Return the py SDK ``api_url`` (the core API root INCLUDING ``/api/v1/``).

    The py SDK's default is ``https://edge.api.flagsmith.com/api/v1/``; it builds
    ``environment_flags_url = urljoin(api_url, "flags/")``. A self-hosted host
    root (``http://flagsmith:8000``) must be extended to
    ``http://flagsmith:8000/api/v1/`` or the SDK fetches the SPA HTML at
    ``/flags/`` instead of the JSON at ``/api/v1/flags/``. Idempotent when the
    caller already passed the full root.
    """
    r = host.rstrip("/")
    if not r.endswith("/api/v1"):
        r += "/api/v1"
    return r + "/"


class FlagProvider:
    def enabled(self, name: str) -> bool:
        raise NotImplementedError


def make_stub_provider(values: Dict[str, bool]) -> FlagProvider:
    """Deterministic stub provider: tests inject fixed values, no network."""

    class _Stub(FlagProvider):
        def enabled(self, name: str) -> bool:
            return values.get(name) is True

    return _Stub()


def make_flagsmith_provider(api: str, environment_key: str) -> FlagProvider:
    """Production provider wrapping the Python flagsmith SDK.

    The SDK is imported lazily so importing this module (and the tests) works
    with no network and without the live Flagsmith running.
    ``api`` is the core API root, e.g. http://localhost:8080.

    Remote evaluation (the default): the SDK polls the Flagsmith API with the
    environment's *standard* key. Local evaluation (``enable_local_evaluation``)
    requires a *server* key that this demo doesn't provision, so we keep it
    False — the flags are fetched remotely and the provider's ``enabled()``
    reflects the live value.
    """
    from flagsmith import Flagsmith

    client = Flagsmith(
        environment_key=environment_key,
        api_url=api_root(api),
        enable_local_evaluation=False,
        environment_refresh_interval_seconds=60,
    )

    class _Flagsmith(FlagProvider):
        def enabled(self, name: str) -> bool:
            # Bridge the camelCase code name to the snake_case seeded name the
            # py SDK keys flags on, then query the live value.
            try:
                return client.get_environment_flags().is_feature_enabled(
                    to_feature_name(name)
                )
            except Exception:
                return False

    return _Flagsmith()


class _FlagProxy:
    """``flags.get("name")`` — the one canonical identifier form in Python."""

    def get(self, name: str, default: bool = False) -> bool:
        return get_provider().enabled(name) or default


_lock = threading.Lock()
_provider: FlagProvider = make_stub_provider({})
flags = _FlagProxy()


def set_provider(p: FlagProvider) -> None:
    global _provider
    with _lock:
        _provider = p


def get_provider() -> FlagProvider:
    with _lock:
        return _provider
