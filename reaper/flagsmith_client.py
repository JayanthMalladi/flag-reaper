"""Thin httpx client for the self-hosted Flagsmith OSS REST API.

API surface is fixed by CONTRACT.md:

    FlagsmithClient(base_url, org_key=None, admin_token=None)
        .features()                    -> list[Feature]
        .feature_states(feature_id)    -> dict[env_key, bool]
        .environments(project_id)      -> list[Environment]
        .audit(project_id, limit=...)  -> list[AuditEntry]
        .patch_feature_state(env_key, fs_id, enabled=None, value=None)

Verified shapes (notes/flagsmith_api.md, Flagsmith 6.3.0):
  * admin REST auth: ``Authorization: Token *** (user login token).
  * environments are addressed by their ``api_key`` (not numeric id) in
    ``/api/v1/environments/{env_key}/...`` URLs.
  * feature-state rows carry ``enabled`` (bool) and reference the feature by
    integer ``feature`` id.
  * the free-plan audit endpoint returns ``{"count":0,"results":[]}`` even
    though rows exist in Postgres (0-day visibility window) — see
    :func:`audit_entries_from_postgres` for the documented DB fallback.

Environment variables (read by :meth:`FlagsmithClient.from_env`):
  * ``FLAGSMITH_HOST``  – base URL, e.g. ``http://localhost:8080``
    (the host-side port; the container listens on 8000 internally).
  * ``PROJECT_ID``      – Flagsmith project id (falls back to ``PROJECT_ENV``).
  * ``ADMIN_TOKEN``     – admin user token from ``POST /auth/login/``.
  * ``ORGANISATION_API_KEY`` / ``ORG_KEY`` – accepted as ``org_key``;
    NOTE: on the OSS build an org master key does NOT authenticate admin
    endpoints (verified 401) — keep the login token.
"""
from __future__ import annotations

import os
import subprocess
from typing import Any, Dict, List, Optional

import httpx

__all__ = [
    "FlagsmithClient", "Feature", "Environment", "AuditEntry",
    "snake_to_camel", "audit_entries_from_postgres", "AUDIT_PSQL_SQL",
    "audit_entries_from_dburl",
]

# --------------------------------------------------------------------- mapping

#: Seeded snake_case name -> camelCase code identifier (CONTRACT.md table).
_SEEDED_NAME_MAP: Dict[str, str] = {
    "new_checkout_flow": "newCheckoutFlow",
    "dark_mode": "darkMode",
    "legacy_discount_banner": "legacyDiscountBanner",
    "beta_waitlist": "betaWaitlist",
    "fast_shipping": "fastShipping",
    "loyalty_points": "loyaltyPoints",
}


def snake_to_camel(snake: str) -> str:
    """``new_checkout_flow`` -> ``newCheckoutFlow``.

    Falls back to the CONTRACT.md seeded-name mapping when available, so the
    demo's exact identifiers are reproduced even if a name drifts.
    """
    if snake in _SEEDED_NAME_MAP:
        return _SEEDED_NAME_MAP[snake]
    parts = snake.split("_")
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])


# ------------------------------------------------------------------ dataclasses

class Feature:
    """A Flagsmith feature as returned by ``GET /projects/{pid}/features/``."""

    __slots__ = ("id", "name", "default_enabled", "created_date", "tags",
                 "uuid", "project")

    def __init__(self, id: int, name: str, default_enabled: bool = False,
                 created_date: str = "", tags: Optional[List[str]] = None,
                 uuid: str = "", project: Optional[int] = None):
        self.id = id
        self.name = name
        self.default_enabled = default_enabled
        self.created_date = created_date
        self.tags = list(tags or [])
        self.uuid = uuid
        self.project = project

    @property
    def code_name(self) -> str:
        """camelCase code identifier used in demo-app source (CONTRACT.md).

        Derived from the seeded snake_case name via :func:`snake_to_camel`
        (the seeded mapping table fixes the demo's exact identifiers).
        """
        return snake_to_camel(self.name)

    @property
    def seeded_name(self) -> str:
        """The snake_case Flagsmith display name."""
        return self.name

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return (f"Feature(id={self.id}, name={self.name!r}, "
                f"code_name={self.code_name!r}, default_enabled={self.default_enabled})")


class Environment:
    """A Flagsmith environment from ``GET /environments/?project={pid}``.

    Note: the environment's ``api_key`` (22 chars) is what keys the
    ``/api/v1/environments/{api_key}/featurestates/`` URLs (verified shape).
    """

    __slots__ = ("id", "name", "api_key", "project")

    def __init__(self, id: int, name: str, api_key: str = "",
                 project: Optional[int] = None):
        self.id = id
        self.name = name
        self.api_key = api_key
        self.project = project

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"Environment(id={self.id}, name={self.name!r}, project={self.project})"


class AuditEntry:
    """One row of the Flagsmith audit log (API shape or psql DB fallback)."""

    __slots__ = ("id", "created_date", "user", "project", "environment",
                 "description")

    def __init__(self, id: int, created_date: str = "", user: Optional[str] = None,
                 project: Optional[int] = None, environment: Optional[int] = None,
                 description: str = ""):
        self.id = id
        self.created_date = created_date
        self.user = user
        self.project = project
        self.environment = environment
        self.description = description

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return (f"AuditEntry(id={self.id}, created_date={self.created_date!r}, "
                f"description={self.description!r})")


# -------------------------------------------------------------- postgres helper

#: The documented-gap workaround, as a copy-pasteable shell command. The OSS
#: free-plan API always returns an empty audit list (0-day visibility window)
#: even though ``audit_auditlog`` rows exist in the DB; read them from the
#: compose postgres container instead (5432 is not exposed to the host).
AUDIT_PSQL_SQL = (
    "docker exec flag-reaper-postgres-1 psql -U postgres -d postgres -tAc "
    "'select id, to_char(created_date at time zone \\'UTC\\', \\'YYYY-MM-DD HH24:MI:SS\\'), "
    "coalesce(description, \\'\\') from audit_auditlog "
    "where project_id = {pid} order by id desc limit {limit};'"
)

_AUDIT_SELECT = (
    "select id, to_char(created_date at time zone 'UTC', 'YYYY-MM-DD HH24:MI:SS'), "
    "coalesce(description, '') from audit_auditlog "
    "where project_id = {pid} order by id desc limit {limit};"
)


def audit_entries_from_postgres(project_id: int, limit: int = 50) -> List[AuditEntry]:
    """Read real audit rows straight out of Postgres (DOCUMENTED GAP WORKAROUND).

    Shells out to::

        docker exec flag-reaper-postgres-1 psql -U postgres -d postgres -tAc 'select ...'

    and parses the ``|``-separated rows into :class:`AuditEntry`.
    Best-effort: returns ``[]`` when docker/psql is unavailable (e.g. in
    hermetic unit tests) — it never raises, and unit tests do not invoke it
    (the monkeypatch seam is ``reaper.flagsmith_client._audit_db_helper``).
    """
    sql = _AUDIT_SELECT.format(pid=int(project_id), limit=int(limit))
    cmd = ["docker", "exec", "flag-reaper-postgres-1",
           "psql", "-U", "postgres", "-d", "postgres", "-tA", sql]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
        out, _ = proc.communicate(timeout=30)
    except (OSError, FileNotFoundError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0 or not out:
        return []
    entries: List[AuditEntry] = []
    for line in out.decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        cols = [c.strip() for c in line.split("|")]
        if len(cols) < 3:
            continue
        try:
            entries.append(AuditEntry(id=int(cols[0]), created_date=cols[1],
                                      description=cols[2], project=int(project_id)))
        except ValueError:
            continue
    return entries


# Module-level hook so tests can monkeypatch the DB fallback without touching
# docker (see reaper/tests/test_flagsmith_client.py).
_audit_db_helper = audit_entries_from_postgres


# ------------------------------------------------- read-only --db-url audit adapter

#: GUC string that forces the whole session read-only (the adapter never
#: writes; it only ever reads ``audit_auditlog``).
_DBURL_READONLY_OPTS = "options=-c%20default_transaction_read_only=on"

_DBURL_SELECT = (
    "select id, to_char(created_date at time zone 'UTC', 'YYYY-MM-DD HH24:MI:SS'), "
    "coalesce(description, '') from audit_auditlog "
    "where project_id = ? order by id desc limit ?"
)


def _dburl_connect(db_url: str, options: Optional[str] = None,
                   connect_timeout: int = 10):
    """Connect to the self-hosted Postgres READ-ONLY (psycopg2).

    The connection string carries the read-only GUC so the adapter cannot
    mutate Flagsmith data. ``connect_timeout`` bounds the wait. Returns a
    psycopg2 connection; raises when the DB is unreachable (callers treat
    that as best-effort []).
    """
    import psycopg2

    url = db_url
    if options:
        sep = "&" if "?" in url else "?"
        url = url + sep + options
    conn = psycopg2.connect(url, connect_timeout=connect_timeout)
    conn.autocommit = True
    return conn


def audit_entries_from_dburl(db_url: str, project_id: int,
                             limit: int = 50) -> List[AuditEntry]:
    """Read real audit rows directly from the self-hosted Postgres (READ-ONLY).

    The documented third source for "days since last change" (HERMES_BUILD.md
    "Changes after Prompt A", item 2.3): only self-hosters can do this, so it
    is behind the ``--db-url`` flag and opens a read-only connection
    (``default_transaction_read_only=on``). Best-effort: any connection or
    query error yields ``[]`` (never raises) so the CLI degrades gracefully.

    The connect function is the module-level seam ``_dburl_connect`` — unit
    tests monkeypatch it (no live postgres required).
    """
    try:
        conn = _dburl_connect(db_url, options=_DBURL_READONLY_OPTS)
    except Exception:
        return []
    try:
        cur = conn.cursor()
        cur.execute(_DBURL_SELECT, (int(project_id), int(limit)))
        out: List[AuditEntry] = []
        while True:
            rows = cur.fetchmany(200)
            if not rows:
                break
            for rid, ts, desc in rows:
                try:
                    out.append(AuditEntry(id=int(rid), created_date=str(ts or ""),
                                          description=str(desc or ""),
                                          project=int(project_id)))
                except (TypeError, ValueError):
                    continue
        return out
    except Exception:
        return []
    finally:
        try:
            conn.close()
        except Exception:
            pass


# ---------------------------------------------------------------------- client

class FlagsmithClient:
    """Minimal admin-API client. One httpx.Client per instance; call :meth:`close`."""

    def __init__(self, base_url: str, org_key: Optional[str] = None,
                 admin_token: Optional[str] = None, project_id: int = 1,
                 timeout: float = 20.0,
                 transport: Optional[httpx.BaseTransport] = None):
        self.base_url = base_url.rstrip("/")
        self.org_key = org_key
        self.admin_token = admin_token
        self.project_id = project_id
        self._http: Optional[httpx.Client] = None
        self._envs_by_id: Optional[Dict[int, Environment]] = None
        self._http_timeout = timeout
        self._transport = transport
        # Seam: a zero-arg callable returning a fresh admin token (e.g.
        # reaper.cli.login_token). When set, a 401 refreshes exactly once and
        # retries (HERMES_BUILD.md "Changes after Prompt A": refresh on 401).
        self._login_fn = None

    # -- lifecycle -------------------------------------------------------------

    def set_login(self, login_fn) -> "FlagsmithClient":
        """Install the token-refresh callback used on 401. Returns self."""
        self._login_fn = login_fn
        return self

    def _client(self) -> httpx.Client:
        if self._http is None:
            headers = ({"Authorization": f"Token {self.admin_token}"}
                       if self.admin_token else {})
            self._http = httpx.Client(base_url=self.base_url, headers=headers,
                                      timeout=self._http_timeout,
                                      transport=self._transport)
        return self._http

    def _request(self, method: str, path: str,
                 params: Optional[Dict[str, Any]] = None,
                 json_body: Optional[Any] = None, _retried: bool = False) -> httpx.Response:
        """Request with single-shot 401 token refresh (ground-truth auth rule).

        On a 401: if a login seam is installed, refresh the token (rebuilding
        the httpx client so the new Authorization header is used) and retry
        exactly once; a second 401 raises. Without the seam, the original 401
        raises (no retry loop, no invented credentials).
        """
        resp = self._client().request(method, path, params=params, json=json_body)
        if resp.status_code == 401 and not _retried and self._login_fn is not None:
            try:
                self.admin_token = self._login_fn()
            except Exception:
                resp.raise_for_status()  # surface the original 401
            if self._http is not None:
                self._http.close()
                self._http = None      # _client() rebuilds with the fresh token
            return self._request(method, path, params=params, json_body=json_body,
                                 _retried=True)
        return resp

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None

    # -- factory ----------------------------------------------------------------

    @classmethod
    def from_env(cls, **kw: Any) -> "FlagsmithClient":
        """Build a client from the .env values documented in CONTRACT.md.

        Base URL resolution (ground truth: FLAGSMITH_URL wins, never a
        hard-coded port): ``FLAGSMITH_URL`` > ``FLAGSMITH_HOST`` > default.
        ``inject`` and extra kwargs are a test seam and are ignored — tests
        replace the transport on the returned client.
        """
        kw.pop("inject", None)
        base_url = (os.environ.get("FLAGSMITH_URL")
                    or os.environ.get("FLAGSMITH_HOST")
                    or "http://localhost:8080")
        try:
            project_id = int(os.environ.get("PROJECT_ID") or os.environ.get("PROJECT_ENV") or 1)
        except ValueError:
            project_id = 1
        token = os.environ.get("ADMIN_TOKEN")
        org = os.environ.get("ORGANISATION_API_KEY") or os.environ.get("ORG_KEY")
        return cls(base_url, org_key=org, admin_token=token, project_id=project_id, **kw)

    # -- read endpoints -----------------------------------------------------------

    def _get_json(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        return self._request("GET", path, params=params).json()

    def features_raw(self, project_id: Optional[int] = None,
                     page_size: int = 100) -> dict:
        """GET /projects/{pid}/features/ -> the raw DRF list (first page).

        The 401-refresh seam is exercised on this call in the auth tests.
        """
        pid = project_id or self.project_id
        return self._request("GET", f"/api/v1/projects/{pid}/features/",
                             params={"page_size": page_size}).json()

    def _iter_results(self, path: str, params: Optional[Dict[str, Any]] = None) -> List[dict]:
        """Follow the DRF paginator (``next`` links) and return every result."""
        out: List[dict] = []
        url: Optional[str] = path
        p = params
        while url is not None:
            data = self._request("GET", url, params=p).json()
            out.extend(data.get("results", []))
            url = data.get("next")
            p = None
        return out

    # -- admin mutations (tags / archive; used by reap + webhook) ---------------

    def get_feature(self, feature_id: int, project_id: Optional[int] = None) -> dict:
        """GET /projects/{pid}/features/{fid}/ -> raw feature row."""
        pid = project_id or self.project_id
        return self._request("GET", f"/api/v1/projects/{pid}/features/{feature_id}/").json()

    def patch_feature(self, feature_id: int, payload: Dict[str, Any],
                      project_id: Optional[int] = None) -> dict:
        """PATCH /projects/{pid}/features/{fid}/ (e.g. {is_archived: true})."""
        pid = project_id or self.project_id
        resp = self._request("PATCH", f"/api/v1/projects/{pid}/features/{feature_id}/",
                             json_body=payload)
        resp.raise_for_status()
        return resp.json()

    def get_tags(self, project_id: Optional[int] = None) -> List[dict]:
        """GET /projects/{pid}/tags/ -> raw tag rows (field is ``label``)."""
        pid = project_id or self.project_id
        return self._iter_results(f"/api/v1/projects/{pid}/tags/", {"page_size": 200})

    def create_tag(self, label: str, color: str = "#6f42c1",
                   project_id: Optional[int] = None) -> dict:
        """POST /projects/{pid}/tags/ — the tag's field is ``label`` (not name)."""
        pid = project_id or self.project_id
        resp = self._request("POST", f"/api/v1/projects/{pid}/tags/",
                             json_body={"label": label, "color": color})
        resp.raise_for_status()
        return resp.json()

    def ensure_tag(self, label: str, project_id: Optional[int] = None) -> int:
        """Return a usable tag id: create ``label`` if the project lacks it."""
        for row in self.get_tags(project_id):
            if row.get("label") == label or row.get("name") == label:
                return int(row["id"])
        return int(self.create_tag(label, project_id=project_id)["id"])

    def features(self, project_id: Optional[int] = None,
                 page_size: int = 100) -> List[Feature]:
        """GET /projects/{pid}/features/ -> list[Feature] (paginated)."""
        pid = project_id or self.project_id
        items = self._iter_results(f"/api/v1/projects/{pid}/features/",
                                   {"page_size": page_size})
        return [Feature(id=it["id"], name=it.get("name", ""),
                       default_enabled=bool(it.get("default_enabled", False)),
                       created_date=it.get("created_date", ""),
                       tags=it.get("tags") or [],
                       uuid=it.get("uuid", ""),
                       project=it.get("project")) for it in items]

    def environments(self, project_id: Optional[int] = None) -> List[Environment]:
        """GET /environments/?project={pid} -> list[Environment] (keyed later by api_key)."""
        pid = project_id or self.project_id
        data = self._get_json("/api/v1/environments/", {"project": pid, "page_size": 100})
        envs = [Environment(id=it["id"], name=it.get("name", ""),
                            api_key=it.get("api_key", ""), project=pid)
                for it in data.get("results", [])]
        self._envs_by_id = {e.id: e for e in envs}
        return envs

    def feature_states(self, feature_id: int) -> Dict[str, bool]:
        """GET /environments/{env_key}/featurestates/ per env -> {env_key: enabled}."""
        if self._envs_by_id is None:
            self.environments()
        result: Dict[str, bool] = {}
        for env in (self._envs_by_id or {}).values():
            data = self._get_json(f"/api/v1/environments/{env.api_key}/featurestates/",
                                  {"page_size": 200})
            for it in data.get("results", []):
                if it.get("feature") == feature_id and it.get("identity") is None:
                    result[env.api_key] = bool(it.get("enabled", False))
        return result

    def audit(self, project_id: Optional[int] = None, limit: int = 50) -> List[AuditEntry]:
        """GET /projects/{pid}/audit/ with the documented free-plan DB fallback.

        The OSS free-plan API always returns empty results (0-day audit
        visibility window) even when ``audit_auditlog`` rows exist in
        Postgres. Strategy: read the API first; when it comes back empty,
        fall back to :func:`audit_entries_from_postgres` (a docker-exec psql
        helper, monkeypatchable via ``reaper.flagsmith_client._audit_db_helper``).
        """
        pid = project_id or self.project_id
        data = self._get_json(f"/api/v1/projects/{pid}/audit/",
                              {"page_size": limit, "limit": limit})
        results = data.get("results", [])
        if results:
            return [AuditEntry(id=r.get("id", 0), created_date=r.get("created_date", ""),
                               user=(r.get("user") or {}).get("email") if isinstance(r.get("user"), dict) else r.get("user"),
                               project=pid,
                               environment=r.get("environment"),
                               description=r.get("description", "")) for r in results]
        # Documented gap: OSS free plan returns [] even though DB rows exist.
        return _audit_db_helper(pid, limit=limit)

    def patch_feature_state(self, env_key: str, fs_id: int,
                            enabled: Optional[bool] = None,
                            value: Optional[Any] = None) -> dict:
        """PATCH /environments/{env_key}/featurestates/{fs_id}/ (used by `reap`)."""
        payload: Dict[str, Any] = {}
        if enabled is not None:
            payload["enabled"] = enabled
        if value is not None:
            payload["value"] = value
        resp = self._client().patch(
            f"/api/v1/environments/{env_key}/featurestates/{fs_id}/",
            json=payload)
        resp.raise_for_status()
        return resp.json()
