"""Tests for FlagsmithClient auth-refresh (401 -> re-login -> retry) and the
read-only --db-url audit adapter (hermetic: mock transport, no live API, no db).
"""
import httpx
import pytest

from reaper.flagsmith_client import FlagsmithClient, AuditEntry


# ---------------------------------------------------------------- 401 refresh

def _client_with_401_then_200(login):
    """Transport: first call -> 401, retry -> 200. Records auth headers seen."""
    calls = {"n": 0, "auth": []}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["auth"].append(request.headers.get("Authorization", ""))
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(401, json={"detail": "Given token isn't valid."})
        return httpx.Response(200, json={"results": [], "count": 0})

    c = FlagsmithClient("http://test/api/v1", admin_token="stale",
                        project_id=1, transport=httpx.MockTransport(handler))
    c.set_login(login)
    return c, calls


def test_401_triggers_login_refresh_and_retry():
    logins = {"n": 0}

    def login() -> str:
        logins["n"] += 1
        return f"fresh-{logins['n']}"

    c, calls = _client_with_401_then_200(login)
    data = c.features_raw()
    c.close()
    assert data == {"results": [], "count": 0}
    assert logins["n"] == 1
    assert calls["auth"][0] == "Token stale"
    assert calls["auth"][1] == "Token fresh-1"


def test_401_without_login_seam_does_not_retry():
    """No login seam installed -> the original 401 surfaces (no retry, no loop)."""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401, json={"detail": "nope"})

    c = FlagsmithClient("http://test/api/v1", admin_token="stale",
                        project_id=1, transport=httpx.MockTransport(handler))
    body = c.features_raw()          # raw access: the 401 body is returned as-is
    c.close()
    assert body == {"detail": "nope"}
    assert calls["n"] == 1  # no infinite retry loop, no invented credentials


def test_200_does_not_call_login():
    logins = {"n": 0}
    c = FlagsmithClient("http://test/api/v1", admin_token="good",
                        project_id=1,
                        transport=httpx.MockTransport(
                            lambda r: httpx.Response(200, json={"results": []})))
    c.set_login(lambda: logins.__setitem__("n", logins["n"] + 1) or "never")
    c.features_raw()
    c.close()
    assert logins["n"] == 0


# ---------------------------------------------------------------- db-url audit

def test_dburl_adapter_parses_rows_without_a_database(monkeypatch):
    """The parser is pure; prove it on fake rows (no live postgres needed)."""
    from reaper import flagsmith_client as fc

    fake_rows = [
        (11, "2026-11-20 09:00:00", "Updated feature state for feature dark_mode in environment dev"),
        (12, "2026-11-25 09:00:00", "Created feature beta_waitlist"),
    ]

    def fake_connect(db_url, options=None, connect_timeout=10):
        # assert the connection is opened read-only (options carries the GUC)
        assert options and "default_transaction_read_only=on" in options
        class _C:
            def __init__(self):
                self.closed = False
                self._cur = _Cur(fake_rows)
            def cursor(self):
                return self._cur
            def close(self):
                self.closed = True
        return _C()

    class _Cur:
        def __init__(self, rows):
            self._rows = list(rows)
        def execute(self, sql, params):
            assert "audit_auditlog" in sql and "project_id" in sql
            self._limit = params[1]
        def fetchmany(self, size):
            out, self._rows = self._rows[:size], self._rows[size:]
            return out

    monkeypatch.setattr(fc, "_dburl_connect", fake_connect)
    entries = fc.audit_entries_from_dburl("postgres://localhost:5432/postgres", 1, limit=50)
    assert [e.id for e in entries] == [11, 12]
    assert all(isinstance(e, AuditEntry) for e in entries)
    assert entries[0].created_date == "2026-11-20 09:00:00"


def test_dburl_adapter_is_best_effort_on_unavailable_db(monkeypatch):
    from reaper import flagsmith_client as fc

    def raise_(db_url, options=None, connect_timeout=10):
        raise RuntimeError("no such host (test)")

    monkeypatch.setattr(fc, "_dburl_connect", raise_)
    assert fc.audit_entries_from_dburl("postgres://nope:5432/x", 1) == []
