"""Seed the 6 CONTRACT.md flags into the dev + prod environments.

Idempotent: safe to re-run. Ensures all 6 features exist in the project
(create if missing), then sets each feature's enabled state per environment
to the CONTRACT dev/prod defaults (create the state if missing, patch if
differing, leave untouched if already correct).

Secrets: reads ADMIN_EMAIL / ADMIN_PASSWORD / FLAGSMITH_HOST / PROJECT_ID
only from the git-ignored .env at the repo root. Prints only key lengths and
non-sensitive ids — never key or password values.

Stdlib only (urllib), mirroring setup_flagsmith.py conventions.

Run against the live API:
    .venv/Scripts/python.exe demo-app/seed_flags.py
Dry-run (no network; prints the full action plan for a fresh instance):
    .venv/Scripts/python.exe demo-app/seed_flags.py --dry-run
"""
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ENV_FILE = os.path.join(ROOT, ".env")

ENV_NAMES = ("dev", "prod")

# (code_name, seeded_name, dev_enabled, prod_enabled) — CONTRACT.md 6-flag table.
# This file is the ONLY place the unused flag (betaWaitlist) may be named;
# coderefs excludes seed_flags.py by filename.
FLAGS = [
    ("newCheckoutFlow", "new_checkout_flow", True, True),      # rolled_out
    ("darkMode", "dark_mode", True, True),                     # rolled_out
    ("legacyDiscountBanner", "legacy_discount_banner", False, False),  # dead
    ("betaWaitlist", "beta_waitlist", True, False),            # unused (zero refs)
    ("fastShipping", "fast_shipping", True, False),            # active
    ("loyaltyPoints", "loyalty_points", False, True),          # active
]


def load_env():
    d = {}
    # Fresh clone: a missing .env, or an empty dir Docker auto-created for the
    # file-bind, both read as empty.
    if os.path.isfile(ENV_FILE):
        for line in open(ENV_FILE, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip().strip('"').strip("'")
    return d


def plan_for_features(feat_ids, states):
    """Pure planner (unit-testable, no network).

    feat_ids: seeded_name -> feature id        ({} = fresh instance)
    states:   (env_name, seeded_name) -> state ({} = fresh instance)

    Returns the ordered list of actions the live run would take.
    """
    actions = []
    for code, seeded, dev, prod in FLAGS:
        if seeded not in feat_ids:
            actions.append(f"CREATE feature {seeded} (code={code})")
        for env_name, want in (("dev", dev), ("prod", prod)):
            st = states.get((env_name, seeded))
            if st is None:
                actions.append(f"CREATE state {seeded}@{env_name} enabled={want}")
            elif bool(st.get("enabled")) != want:
                actions.append(f"PATCH  state {seeded}@{env_name} enabled {str(bool(st.get('enabled')))} -> {want}")
    return actions


def ensure_state(api, env_name, fid, want, envs_by_name):
    """Ensure the feature ``fid``'s state in ``env_name`` is enabled=``want``.

    Robust to the auto-created default (disabled) state Flagsmith makes when a
    feature is created: locate the existing state by feature id (identity=None,
    the default state) and PATCH it; POST a new one only if truly absent.
    Returns a human-readable action label.
    """
    e = envs_by_name[env_name]
    ekey = e.get("api_key") or e["name"]
    eid = e["id"]
    rows = api.results(f"/api/v1/environments/{ekey}/featurestates/?page_size=200")
    mine = [r for r in rows if r.get("feature") == fid and r.get("identity") is None]
    if mine:
        st = mine[0]
        if bool(st.get("enabled")) != want:
            api.patch(f"/api/v1/environments/{ekey}/featurestates/{st['id']}/", {"enabled": want})
            return f"patched state {env_name} enabled -> {want}"
        return f"state {env_name} already enabled={want}"
    api.post(f"/api/v1/environments/{ekey}/featurestates/",
             {"feature": fid, "environment": eid, "enabled": want})
    return f"created state {env_name} enabled={want}"


class Api:
    def __init__(self, base, token=None):
        self.base = base
        self.token = token

    def _req(self, method, path, body=None):
        url = self.base + path
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Token " + self.token
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                b = r.read().decode()
                return json.loads(b) if b else {}
        except urllib.error.HTTPError as e:
            b = e.read().decode()
            raise RuntimeError(f"{method} {path} -> {e.code} {b[:300]}")

    def get(self, p):
        return self._req("GET", p)

    def post(self, p, b):
        return self._req("POST", p, b)

    def patch(self, p, b):
        return self._req("PATCH", p, b)

    def results(self, p):
        """GET p -> its rows, tolerating BOTH list shapes. Some OSS builds
        return a bare list, others the {"results": [...]} envelope — this
        hides the difference so the seed works on either."""
        d = self._req("GET", p)
        if isinstance(d, list):
            return d
        return (d or {}).get("results", []) if isinstance(d, dict) else []


def main(argv):
    dry = "--dry-run" in argv
    env = load_env()
    missing = [k for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD") if not env.get(k)]
    if missing:
        print(f".env missing required keys: {', '.join(missing)} ({ENV_FILE})")
        return 2

    admin_email = env["ADMIN_EMAIL"]
    admin_pw = env["ADMIN_PASSWORD"]
    # In-network (the docker seed service) FLAGSMITH_HOST is an env var pointing
    # at http://flagsmith:8000; the host .env value is http://localhost:8080.
    # The env var wins so the container can reach Flagsmith on the compose net.
    base = (os.environ.get("FLAGSMITH_HOST")
            or env.get("FLAGSMITH_HOST")
            or "http://localhost:8080").rstrip("/")
    project_id = env.get("PROJECT_ID") or "1"
    print(f"seed target: {base} project={project_id} admin={admin_email} "
          f"(password len={len(admin_pw)}, not printed)")

    if dry:
        # No network. Report the full plan assuming nothing exists yet;
        # on an already-seeded instance the live run would be a no-op.
        print("dry-run: actions on a fresh instance:")
        for a in plan_for_features({}, {}):
            print("  " + a)
        print("per-flag target states (CONTRACT):")
        for code, seeded, dev, prod in FLAGS:
            print(f"  {seeded:22s} dev={str(dev):5s} prod={prod}  [{code}]")
        print("dry-run ok: 0 API calls made")
        return 0

    api = Api(base)
    try:
        login = api.post("/api/v1/auth/login/", {"email": admin_email, "password": admin_pw})
    except RuntimeError as e:
        print(f"login failed: {e}")
        return 3
    token = login.get("key") or login.get("token")
    if not token:
        print("login did not return a token")
        return 3
    api.token = token
    print("login ok (admin token held in memory, not printed)")

    # environments: name -> (key, id)
    envs = api.results(f"/api/v1/environments/?project={project_id}&page_size=100")
    envs_by_name = {e["name"]: e for e in envs}
    missing_env = [n for n in ENV_NAMES if n not in envs_by_name]
    if missing_env:
        print(f"missing environments {missing_env}; run setup_flagsmith.py first")
        return 4

    def env_key(n):
        return envs_by_name[n].get("api_key") or envs_by_name[n]["name"]

    def env_id(n):
        return envs_by_name[n]["id"]

    # existing features
    feats = api.results(f"/api/v1/projects/{project_id}/features/?page_size=100")
    feat_id = {f["name"]: f["id"] for f in feats}
    fid_to_name = {v: k for k, v in feat_id.items()}

    # existing feature states per env
    states = {}
    for n in ENV_NAMES:
        for s in api.results(
            f"/api/v1/environments/{env_key(n)}/featurestates/?page_size=100"
        ):
            f = s.get("feature")
            name = f if isinstance(f, str) else fid_to_name.get(f)
            if name:
                states[(n, name)] = s

    # execute the plan: ensure each feature exists, then set its per-env state.
    for code, seeded, dev, prod in FLAGS:
        if seeded not in feat_id:
            created = api.post(
                f"/api/v1/projects/{project_id}/features/",
                {"name": seeded, "project": int(project_id), "initial_value": "false"},
            )
            feat_id[seeded] = created["id"]
            print(f"created feature {seeded} (id={created['id']})")
        else:
            print(f"feature {seeded} present (id={feat_id[seeded]})")
        fid = feat_id[seeded]
        for n, want in (("dev", dev), ("prod", prod)):
            print(f"  {seeded}: " + ensure_state(api, n, fid, want, envs_by_name))

    print("seeding complete: 6 features x 2 environments")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
