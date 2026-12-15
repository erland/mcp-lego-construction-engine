#!/usr/bin/env bash
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
export ENGINE_IMAGE=$1
export SMOKE_ARCHIVE
SMOKE_ARCHIVE=$(realpath "$2")
export MCP_PUBLIC_ORIGIN=https://lego.example.org
export GOOGLE_CLIENT_ID=test-client GOOGLE_CLIENT_SECRET=local-test-value
export GOOGLE_ALLOWED_EMAILS=test@example.org
export MCP_OAUTH_REDIRECT_URIS=https://chatgpt.com/connector/oauth/smoke

work=$(mktemp -d)
cat > "$work/ports.yaml" <<'YAML'
services:
  engine:
    ports:
      - '127.0.0.1::8000'
YAML
cat > "$work/archive.yaml" <<'YAML'
services:
  engine:
    environment:
      LEGO_LDRAW_ARCHIVE: /fixture/complete.zip
    volumes:
      - ${SMOKE_ARCHIVE}:/fixture/complete.zip:ro
YAML
compose=(docker compose --project-name "construction-smoke-$$" -f "$root/compose.yaml" -f "$work/ports.yaml")
cleanup() {
  result=$?
  if (( result != 0 )); then "${compose[@]}" logs --no-color || true; fi
  "${compose[@]}" down --volumes || true
  rm -rf "$work"
}
trap cleanup EXIT

request=(curl --silent --show-error --max-time 3 --header 'Host: lego.example.org')
ready() {
  address=$("${compose[@]}" port engine 8000)
  local metadata=''
  for attempt in {1..30}; do
    if metadata=$("${request[@]}" --fail "http://$address/.well-known/oauth-protected-resource/mcp" 2>/dev/null); then
      break
    fi
    sleep 1
  done
  python3 -c 'import json, sys; assert json.loads(sys.argv[1])["resource"] == sys.argv[2] + "/mcp"' \
    "${metadata:?MCP discovery endpoint did not become ready}" "$MCP_PUBLIC_ORIGIN"
  test "$("${request[@]}" --output /dev/null --write-out '%{http_code}' "http://$address/mcp")" = 401
}

"${compose[@]}" -f "$work/archive.yaml" up --detach --pull never
ready
client_id=$("${request[@]}" --fail --header 'Content-Type: application/json' --data \
  '{"redirect_uris":["https://chatgpt.com/connector/oauth/smoke"],"grant_types":["authorization_code","refresh_token"],"response_types":["code"]}' \
  "http://$address/register" | python3 -c 'import json, sys; print(json.load(sys.stdin)["client_id"])')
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
