"""Unit tests for reaper.flagsmith_client — mocked transport, no live Flagsmith.

Covers: method shapes, Feature/Environment dataclass fields, the OSS free-plan
audit-log gap handling, and env-var based construction.
"""
import json
import os
import subprocess
import types
from datetime import datetime

import httpx
import pytest

from reaper import flagsmith_client
from reaper.flagsmith_client import (
    AUDIT_PSQL_SQL,
    AuditEntry,
    Environment,
    Feature,
    FlagsmithClient,
    audit_entries_from_postgres,
    snake_to_camel,
)


def snake(name: str) -> str:
    return snake_to_camel(name)


class FakeFlagsmith:
    """In-memory emulation of the verified OSS API shapes (notes/flagsmith_api.md)."""

    def __init__(self, envs=(("dev", "dev_key_1"), ("prod", "prod_key_1"))):
        self.features = {
            1: {"id": 1, "name": "new_checkout_flow", "type": "STANDARD",
                "default_enabled": True, "initial_value": "true",
                "created_date": "2026-11-25T17:15:10Z", "description": "checkout",
                "tags": ["core"], "multivariate_options": [], "is_archived": False,
                "uuid": "uuid-1", "project": 1},
            2: {"id": 2, "name": "beta_waitlist", "type": "STANDARD",
                "default_enabled": False, "initial_value": "false",
                "created_date": "2026-11-25T17:15:11Z", "description": "",
                "tags": [], "multivariate_options": [], "is_archived": True,
                "uuid": "uuid-2", "project": 1},
        }
        self.envs = {1: {"id": 1, "name": envs[0][0], "api_key": envs[0][1], "project": 1},
                     2: {"id": 2, "name": envs[1][0], "api_key": envs[1][1], "project": 1}}
        self.states = {0: {1: {}, 2: {}}, 1: {1: {}, 2: {}}}  # env_index -> fid -> state
        self.audit_results = []
        self.requests = []
        self.patched = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        q = request.url.query.decode()
        if path == "/api/v1/projects/1/features/":
            results = list(self.features.values())
            if "feature_page=2" in q:
                # page 2 of the paginator
                return httpx.Response(200, json={"count": 2, "next": None,
                                                 "previous": str(request.url),
                                                 "results": results[1:]})
            if "page_size=1" in q:
                return httpx.Response(200, json={"count": 2,
                                                  "next": str(request.url) + "&feature_page=2",
                                                  "previous": None, "results": results[:1]})
            return httpx.Response(200, json={"count": len(results), "next": None,
                                             "previous": None, "results": results})
        if path == "/api/v1/environments/":
            results = list(self.envs.values())
            return httpx.Response(200, json={"count": len(results), "next": None,
                                             "previous": None, "results": results})
        if path.startswith("/api/v1/environments/") and "/featurestates/" in path \
           and request.method == "GET":
            # path = /api/v1/environments/<env_key>/featurestates/  -> [4]
            env_key = path.split("/")[4]
            idx = 0 if env_key == self.envs[1]["api_key"] else 1
            results = []
            for fid, feat in self.features.items():
                s = self.states[idx][fid]
                results.append({
                    "id": fid + idx * 100, "feature_state_value": s.get("feature_state_value", False),
                    "multivariate_feature_state_values": [], "identity": None, "uuid": f"fs-{fid}-{idx}",
                    "enabled": s.get("enabled", False),
                    "live_from": s.get("live_from", "2026-11-25T17:15:10Z"),
                    "version": 1, "feature": fid, "environment": idx + 1,
                    "feature_segment": None, "change_request": None,
                })
            return httpx.Response(200, json={"count": len(results), "next": None,
                                             "previous": None, "results": results})
        if path == "/api/v1/projects/1/audit/":
            return httpx.Response(200, json={"count": len(self.audit_results), "next": None,
                                            "previous": None, "results": self.audit_results})
        if path.startswith("/api/v1/environments/") and "/featurestates/" in path \
           and request.method == "PATCH":
            parts = [p for p in path.split("/") if p]
            # parts: api, v1, environments, <env_key>, featurestates, <id>
            self.patched.append((parts[3], parts[5], json.loads(request.content.decode() or "{}")))
            fid = int(parts[5])
            idx = 0 if parts[3] == self.envs[1]["api_key"] else 1
            body = self.patched[-1][2]
            cur = self.states[idx][fid]
            cur.update(body)
            return httpx.Response(200, json={"id": fid, "enabled": cur.get("enabled", False),
                                             "feature_state_value": cur.get("feature_state_value"),
                                             "version": 1})
        return httpx.Response(404, json={"detail": "not found"})


def make_client(fake, **kw):
    c = FlagsmithClient("http://fake", admin_token="admin", **kw)
    c._http = httpx.Client(transport=httpx.MockTransport(fake.handler), base_url="http://fake")
    c._envs_by_id = None  # force a fresh env fetch
    return c


@pytest.fixture
def fake():
    return FakeFlagsmith()


# ---------------------------------------------------------------- constructor

def test_constructor_base_url_and_token():
    c = FlagsmithClient("http://flagsmith.local/", admin_token="tok")
    try:
        assert c.base_url == "http://flagsmith.local"
        assert c.admin_token == "tok"
        # lazy: the underlying httpx client is only created on first use
        assert c._http is None
    finally:
        c.close()


def test_features_returns_feature_dataclass_fields(fake):
    c = make_client(fake)
    try:
        feats = c.features()
        assert len(feats) == 2
        f = feats[0]
        assert isinstance(f, Feature)
        assert f.id == 1
        assert f.name == "new_checkout_flow"
        assert f.code_name == "newCheckoutFlow"
        assert f.default_enabled is True
        assert f.created_date == "2026-11-25T17:15:10Z"
        assert f.tags == ["core"]
        assert f.uuid == "uuid-1"
        assert f.project == 1
        # the 6-flag seeded names convert snake->camel via the mapping
        for c2, n in [("newCheckoutFlow", "new_checkout_flow"),
                      ("darkMode", "dark_mode"),
                      ("legacyDiscountBanner", "legacy_discount_banner"),
                      ("betaWaitlist", "beta_waitlist"),
                      ("fastShipping", "fast_shipping"),
                      ("loyaltyPoints", "loyalty_points")]:
            assert snake(n) == c2
    finally:
        c.close()


def test_features_pagination(fake):
    # page_size=1 forces the fake's 2-page paginator
    c = make_client(fake)
    try:
        feats = c.features(project_id=1, page_size=1)
        assert [f.id for f in feats] == [1, 2]
    finally:
        c.close()


def test_feature_states_returns_env_key_to_bool(fake):
    fake.states[0][1]["enabled"] = True  # dev env, feature 1
    fake.states[0][2]["enabled"] = True  # dev env, feature 2
    fake.states[1][1]["enabled"] = True  # prod env, feature 1
    fake.states[1][2]["enabled"] = False  # prod env, feature 2
    c = make_client(fake)
    try:
        assert c.feature_states(1) == {"dev_key_1": True, "prod_key_1": True}
        assert c.feature_states(2) == {"dev_key_1": True, "prod_key_1": False}
    finally:
        c.close()


def test_environments_returns_environment_dataclass(fake):
    c = make_client(fake)
    try:
        envs = c.environments(project_id=1)
        assert [e.id for e in envs] == [1, 2]
        e = envs[0]
        assert isinstance(e, Environment)
        assert e.name == "dev" and e.api_key == "dev_key_1" and e.project == 1
        assert all(isinstance(x, Environment) for x in envs)
    finally:
        c.close()


def test_audit_returns_entries_when_api_populated(fake):
    fake.audit_results = [
        {"id": 7, "created_date": "2026-11-25T18:00:00Z", "user": "admin",
         "project": 1, "environment": None, "description": "flag created"},
    ]
    c = make_client(fake)
    try:
        called = []
        orig = flagsmith_client._audit_db_helper
        flagsmith_client._audit_db_helper = lambda pid, limit=50: called.append(pid) or [AuditEntry(id=99)]
        try:
            entries = c.audit(project_id=1, limit=5)
        finally:
            flagsmith_client._audit_db_helper = orig
        assert len(entries) == 1
        e = entries[0]
        assert isinstance(e, AuditEntry)
        assert e.id == 7 and e.description == "flag created" and e.created_date == "2026-11-25T18:00:00Z"
        assert called == []  # populated API -> DB helper NOT invoked
    finally:
        c.close()


def test_audit_free_plan_gap_falls_back_to_postgres(fake):
    """OSS free-plan API returns empty results; client must fall back to the psql helper."""
    fake.audit_results = []  # the documented gap
    rows = [{"id": 41, "created_date": "2026-11-25 17:20:00",
             "description": "Feature created", "project_id": 1}]
    captured = {}

    def fake_helper(pid, limit=50):
        captured["pid"] = pid
        captured["limit"] = limit
        return [AuditEntry(id=r["id"], created_date=r["created_date"], description=r["description"])
                for r in rows]

    c = make_client(fake)
    try:
        orig = flagsmith_client._audit_db_helper
        flagsmith_client._audit_db_helper = fake_helper
        try:
            entries = c.audit(project_id=1, limit=7)
        finally:
            flagsmith_client._audit_db_helper = orig
        assert captured == {"pid": 1, "limit": 7}
        assert [e.id for e in entries] == [41]
        assert entries[0].description == "Feature created"
        # and the API call still happened (so populated results are preferred when present)
        assert any("/audit" in r.url.path for r in fake.requests)
    finally:
        c.close()


def test_audit_entry_fields():
    e = AuditEntry(id=1, created_date="2026-11-25T00:00:00Z", user="u",
                   project=1, environment=2, description="d")
    assert (e.id, e.created_date, e.user, e.project, e.environment, e.description) == \
        (1, "2026-11-25T00:00:00Z", "u", 1, 2, "d")


# ------------------------------------------------------------- postgres helper

def test_audit_entries_from_postgres_parses_psql_rows(fake, monkeypatch):
    class FakePopen:
        def __init__(self, cmd, **kw):
            self.cmd = cmd
            self.returncode = 0
            self.stdout = b"id|created|desc\n1|2026-11-25 17:20:00|created\n"
        def communicate(self, *a, **kw):
            return (self.stdout, b"")

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakePopen(a[0], **kw))
    rows = audit_entries_from_postgres(project_id=1, limit=3)
    assert len(rows) == 1
    assert isinstance(rows[0], AuditEntry)
    assert rows[0].id == 1 and rows[0].created_date == "2026-11-25 17:20:00"
    assert rows[0].description == "created"
    assert "audit_auditlog" in AUDIT_PSQL_SQL
    assert "flag-reaper-postgres-1" in AUDIT_PSQL_SQL


def test_audit_entries_from_postgres_returns_empty_on_missing_docker(monkeypatch):
    def boom(*a, **kw):
        raise FileNotFoundError("docker not found")
    monkeypatch.setattr(subprocess, "Popen", boom)
    assert audit_entries_from_postgres(project_id=1, limit=3) == []


# ------------------------------------------------------------------ patch state

def test_patch_feature_state_sends_env_key_and_payload(fake):
    fake.states[0][1]["enabled"] = False
    c = make_client(fake)
    try:
        out = c.patch_feature_state("dev_key_1", 1, enabled=True, value=False)
        assert fake.patched == [("dev_key_1", "1", {"enabled": True, "value": False})]
        assert out["enabled"] is True
    finally:
        c.close()


def test_patch_feature_state_partial_payloads(fake):
    c = make_client(fake)
    try:
        c.patch_feature_state("prod_key_1", 2, enabled=False)
        assert fake.patched[-1] == ("prod_key_1", "2", {"enabled": False})
        c.patch_feature_state("prod_key_1", 2, value="custom")
        assert fake.patched[-1] == ("prod_key_1", "2", {"value": "custom"})
    finally:
        c.close()


# ------------------------------------------------------------------- env vars

def test_from_env_reads_process_env(fake, monkeypatch):
    monkeypatch.setenv("FLAGSMITH_HOST", "http://flagsmith.local:8080")
    monkeypatch.setenv("PROJECT_ID", "42")
    monkeypatch.setenv("ADMIN_TOKEN", "envtok")
    c = flagsmith_client.FlagsmithClient.from_env(inject=fake)
    try:
        assert c.base_url == "http://flagsmith.local:8080"
        assert c.project_id == 42
        assert c.admin_token == "envtok"
    finally:
        c.close()


def test_from_env_project_env_var(monkeypatch):
    monkeypatch.delenv("FLAGSMITH_HOST", raising=False)
    monkeypatch.setenv("PROJECT_ENV", "1")
    c = flagsmith_client.FlagsmithClient.from_env()
    try:
        assert c.project_id == 1
    finally:
        c.close()
