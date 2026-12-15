#!/usr/bin/env bash
set -euo pipefail

image=$1
ldraw=$(cd "$2" && pwd)
volume=$(docker volume create)
container=''
cleanup() {
  result=$?
  if [[ -n "$container" ]]; then
    if (( result != 0 )); then docker logs "$container" || true; fi
    docker rm -f "$container" >/dev/null || true
  fi
  docker volume rm "$volume" >/dev/null || true
}
trap cleanup EXIT

origin=https://lego.example.org
container=$(docker run --detach --publish 127.0.0.1::8000 \
  --mount "type=bind,source=$ldraw,target=/ldraw,readonly" \
  --mount "type=volume,source=$volume,target=/data" \
  --env MCP_PUBLIC_ORIGIN="$origin" \
  --env GOOGLE_CLIENT_ID=test-client \
  --env GOOGLE_CLIENT_SECRET=local-test-value \
  --env GOOGLE_ALLOWED_EMAILS=test@example.org \
  --env MCP_OAUTH_REDIRECT_URIS=https://chatgpt.com/connector/oauth/smoke \
  "$image")
address=$(docker port "$container" 8000/tcp)
request=(curl --silent --show-error --max-time 3 --header 'Host: lego.example.org')

for attempt in {1..20}; do
  if metadata=$("${request[@]}" --fail "http://$address/.well-known/oauth-protected-resource/mcp" 2>/dev/null); then
    break
  fi
  sleep 1
done
python3 -c 'import json, sys; assert json.loads(sys.argv[1])["resource"] == sys.argv[2] + "/mcp"' \
  "${metadata:?MCP discovery endpoint did not become ready}" "$origin"
status=$("${request[@]}" --output /dev/null --write-out '%{http_code}' "http://$address/mcp")
test "$status" = 401
