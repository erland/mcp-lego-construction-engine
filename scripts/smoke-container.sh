#!/usr/bin/env bash
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
export ENGINE_IMAGE=$1
# Exercise container startup without fetching third-party bulk data in CI.
export REBRICKABLE_AUTO_INIT=false
export MCP_PUBLIC_ORIGIN=https://lego.example.org
export GOOGLE_CLIENT_ID=test-client GOOGLE_CLIENT_SECRET=local-test-value
export GOOGLE_ALLOWED_EMAILS=test@example.org
export MCP_OAUTH_REDIRECT_URIS=https://chatgpt.com/connector/oauth/smoke

# Test fixture only. Production Compose must not define a PostgreSQL service.
work=$(mktemp -d)
project="construction-smoke-$$"
network="$project-net"
database="$project-db"
export PGHOST="$database" PGPORT=5432 PGUSER=lego_test PGPASSWORD=local-ci-only PGDATABASE=lego_test PGSSLMODE=disable
cat > "$work/ports.yaml" <<YAML
services:
  engine:
    ports:
      - '127.0.0.1::8000'
networks:
  default:
    name: $network
    external: true
YAML
compose=(docker compose --project-name "$project" -f "$root/compose.yaml" -f "$work/ports.yaml")
cleanup() {
  result=$?
  if (( result != 0 )); then "${compose[@]}" logs --no-color || true; fi
  "${compose[@]}" down --volumes || true
  docker rm -f "$database" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

# Production config must fail rather than fall back to process memory.
if PGHOST='' "${compose[@]}" config --quiet >/dev/null 2>&1; then
  echo 'Missing external database configuration was accepted' >&2
  exit 1
fi
test "$("${compose[@]}" config --services | sort | tr '\n' ' ')" = 'engine migrate '
docker network create "$network" >/dev/null
docker run --detach --name "$database" --network "$network" \
  -e POSTGRES_USER="$PGUSER" -e POSTGRES_PASSWORD="$PGPASSWORD" -e POSTGRES_DB="$PGDATABASE" \
  postgres:16 >/dev/null
for attempt in {1..60}; do
  if docker exec "$database" pg_isready -h 127.0.0.1 -U "$PGUSER" -d "$PGDATABASE" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
docker exec "$database" pg_isready -h 127.0.0.1 -U "$PGUSER" -d "$PGDATABASE" >/dev/null

# An invalid database for the migration blocks the engine even though its own settings are valid.
cat > "$work/broken.yaml" <<'YAML'
services:
  migrate:
    environment:
      PGDATABASE: lego_missing
YAML
if "${compose[@]}" -f "$work/broken.yaml" up --detach --pull never; then
  echo 'Migration failure did not block deployment' >&2
  exit 1
fi
test -z "$("${compose[@]}" ps --status running -q engine)"
"${compose[@]}" -f "$work/broken.yaml" down

request=(curl --silent --show-error --max-time 3 --header 'Host: lego.example.org')
ready() {
  address=$("${compose[@]}" port engine 8000)
  local metadata=''
  for attempt in {1..120}; do
    if metadata=$("${request[@]}" --fail "http://$address/.well-known/oauth-protected-resource/mcp" 2>/dev/null); then
      break
    fi
    sleep 1
  done
  python3 -c 'import json, sys; assert json.loads(sys.argv[1])["resource"] == sys.argv[2] + "/mcp"' \
    "${metadata:?MCP discovery endpoint did not become ready}" "$MCP_PUBLIC_ORIGIN"
  test "$("${request[@]}" --output /dev/null --write-out '%{http_code}' "http://$address/mcp")" = 401
  "${compose[@]}" logs migrate | grep -q 'Verified migrations: 1, 2, 3'
}

"${compose[@]}" up --detach --pull never
ready
client_id=$("${request[@]}" --fail --header 'Content-Type: application/json' --data \
  '{"redirect_uris":["https://chatgpt.com/connector/oauth/smoke"],"grant_types":["authorization_code","refresh_token"],"response_types":["code"]}' \
  "http://$address/register" | python3 -c 'import json, sys; print(json.load(sys.stdin)["client_id"])')
# Seed a test-only identity and issue a real session without contacting Google.
# The separate OAuth HTTP tests exercise the normal Google flow with a fake signer.
access=$("${compose[@]}" exec -T -e TEST_CLIENT_ID="$client_id" engine python - <<'PY'
import asyncio
import os
from pathlib import Path
from lego_engine.auth import Config, GoogleOAuth, SCOPE, SESSION_SECONDS
from lego_engine.oauth_store import PostgresOAuthStore
from lego_engine.postgres import PostgresModels
from time import time
config = Config.from_env()
oauth = GoogleOAuth(config, Path('/data/oauth'), postgres=PostgresOAuthStore(PostgresModels.from_env()))
token = asyncio.run(oauth.issue(os.environ['TEST_CLIENT_ID'], 'smoke-owner', 'test@example.org',
                                [SCOPE], int(time()) + SESSION_SECONDS))
print(token.access_token)
PY
)
mcp() {
  "${request[@]}" --fail --header "Authorization: Bearer $access" \
    --header 'Content-Type: application/json' --header 'Accept: application/json, text/event-stream' \
    --data "$1" "http://$address/mcp" | python3 -c 'import json, sys; r=json.load(sys.stdin)["result"]; assert not r.get("isError"), r; print(json.dumps(r["structuredContent"]))'
}
model_id=$(mcp '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"create_model","arguments":{"inventory":{"3023":1}}}}' \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["model_id"])')
mcp "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"build_step\",\"arguments\":{\"model_id\":\"$model_id\",\"expected_revision\":0,\"dry_run\":false,\"parts\":[{\"ref\":\"seed\",\"part_id\":\"3023\"}]}}}" >/dev/null
before=$(mcp "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"export_model\",\"arguments\":{\"model_id\":\"$model_id\",\"expected_revision\":1}}}")

# A nonexistent archive would fail startup if this redeploy tried to install again.
cat > "$work/reuse.yaml" <<'YAML'
services:
  engine:
    environment:
      LEGO_LDRAW_ARCHIVE: /archive-must-not-be-needed.zip
YAML
"${compose[@]}" -f "$work/reuse.yaml" up --detach --force-recreate --pull never
ready
"${request[@]}" --fail --get --dump-header "$work/response" --output /dev/null \
  --data-urlencode "client_id=$client_id" \
  --data-urlencode "redirect_uri=$MCP_OAUTH_REDIRECT_URIS" \
  --data 'response_type=code' --data 'code_challenge=k7AKBTk_k6RBwJE5JkfJik4QIbTzpnvcZETIucyjCSM' \
  "http://$address/authorize"
grep -qi "^location: $MCP_PUBLIC_ORIGIN/oauth/google/start?" "$work/response"
after=$(mcp "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"export_model\",\"arguments\":{\"model_id\":\"$model_id\",\"expected_revision\":1}}}")
test "$before" = "$after"
mcp '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_models","arguments":{}}}' \
  | python3 -c 'import json, sys; assert json.load(sys.stdin)["result"] == [{"model_id": sys.argv[1], "revision": 1, "piece_count": 1}]' "$model_id"
echo 'Verified external PostgreSQL, migration gate and authenticated model persistence across redeploy.'
