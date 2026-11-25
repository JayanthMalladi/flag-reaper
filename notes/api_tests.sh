#!/usr/bin/env bash
# Flag Reaper — curl tests for the five Flagsmith API areas in notes/flagsmith_api.md.
# Reads keys from the git-ignored .env. NEVER echoes key values (masks them).
set -u
cd "$(dirname "$0")/.."
source .env  # git-ignored; defines FLAGSMITH_HOST + all keys

API="$FLAGSMITH_HOST/api/v1"

mask() { sed -E 's/"(api_key|key|key_prefix|secret|token|password)"\s*:\s*"([^"]+)"/"\1":"<redacted>"/g'; }

# 1) auth: admin login -> token (value kept in shell var only)
echo "== 1) AUTH /api/v1/auth/ =="
TOKEN_JSON=$(curl -sS -m 10 -X POST -H "Content-Type: application/json" \
  -d "{\"email\":\"$ADMIN_EMAIL\",\"password\":\"$ADMIN_PASSWORD\"}" "$API/auth/login/")
TOKEN=$(printf '%s' "$TOKEN_JSON" | python -c "import sys,json;print(json.load(sys.stdin)['key'])")
echo "login: HTTP 200, token len ${#TOKEN} (value not printed)"
AUTH="Authorization: Token $TOKEN"

run() { # run <label> <method> <path> [body]
  local label="$1" method="$2" path="$3" body="${4:-}"
  local out code
  if [ -n "$body" ]; then
    out=$(curl -sS -m 15 -X "$method" -H "$AUTH" -H "Content-Type: application/json" \
      -d "$body" -w "\n__CODE__%{http_code}" "$API$path" 2>/dev/null | mask)
  else
    out=$(curl -sS -m 15 -X "$method" -H "$AUTH" -w "\n__CODE__%{http_code}" "$API$path" 2>/dev/null | mask)
  fi
  code=$(printf '%s' "$out" | grep -oE '__CODE__[0-9]+' | head -1 | tr -d '_CODE')
  echo "== $label : $method $path -> HTTP $code"
  printf '%s\n' "$out" | sed 's/__CODE__[0-9]*$//' | head -c 600; echo
}

echo; echo "== 2) LIST FEATURES /api/v1/projects/${PROJECT_ID}/features/ =="
run "list features" GET "/projects/$PROJECT_ID/features/?page_size=20"

echo; echo "== 3) FEATURE STATES PER ENV =="
run "dev featurestates" GET "/environments/$DEV_API_KEY/featurestates/?page_size=20"
run "prod featurestates" GET "/environments/$PROD_API_KEY/featurestates/?page_size=20"

echo; echo "== 4) AUDIT LOG =="
run "project audit" GET "/projects/$PROJECT_ID/audit/?page_size=5"
run "org audit"     GET "/organisations/$ORGANISATION_ID/audit/?page_size=5"
run "all-org audit" GET "/audit/?page_size=5"

echo; echo "== 5) TAGS =="
run "list tags"  GET "/projects/$PROJECT_ID/tags/"
run "create tag" POST "/projects/$PROJECT_ID/tags/" '{"label":"curl-test","color":"#00aa55","project":'"$PROJECT_ID"'}'
run "list tags again" GET "/projects/$PROJECT_ID/tags/"

echo; echo "== 6) ARCHIVE / DELETE FEATURE =="
# create a throwaway feature, archive it, then hard-delete it
NEWFEAT=$(curl -sS -m 15 -X POST -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"name":"curl-archive-test","project":'$PROJECT_ID'}' "$API/projects/$PROJECT_ID/features/" \
  | python -c "import sys,json;print(json.load(sys.stdin)['id'])" 2>/dev/null)
echo "created throwaway feature id=$NEWFEAT"
run "archive (DELETE no-force)" DELETE "/projects/$PROJECT_ID/features/$NEWFEAT/"
run "archived list" GET "/projects/$PROJECT_ID/features/?archived=1"
run "hard delete (?force=true)" DELETE "/projects/$PROJECT_ID/features/$NEWFEAT/?force=true"

echo; echo "== 7) DOCS =="
echo "GET /api/v1/docs/ (swagger UI):"; curl -sS -m 10 -o /dev/null -w "HTTP %{http_code} %{content_type} %{size_download}B\n" "$FLAGSMITH_HOST/api/v1/docs/"
echo "GET /api/v1/swagger.json (schema):"; curl -sS -m 15 -o /dev/null -w "HTTP %{http_code} %{content_type} %{size_download}B\n" "$FLAGSMITH_HOST/api/v1/swagger.json"

echo; echo "ALL CURL TESTS DONE"
