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
]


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
    Local evaluation caches flags in-process and refreshes in the background.
    """
    from flagsmith import Flagsmith

    client = Flagsmith(
        environment_key=environment_key,
        api_url=api,
        enable_local_evaluation=True,
    )

    class _Flagsmith(FlagProvider):
        def enabled(self, name: str) -> bool:
            try:
                return client.get_environment_flags().is_feature_enabled(name)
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
