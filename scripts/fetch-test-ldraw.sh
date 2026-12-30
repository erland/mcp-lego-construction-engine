#!/usr/bin/env bash
set -euo pipefail

destination=$1
mkdir -p "$destination"
cd "$destination"
# Our own copy of the official archive: LDraw replaces its file at each release.
url=https://github.com/erland/mcp-lego-construction-engine/releases/download/ldraw-2026-12/complete.zip
expected=ea08ea22ee337f6a6f4175e79c739fea64d68f971e8802dae465e20d626837df
# Try again if something else than the pinned file arrives, and say what came.
for attempt in 1 2 3; do
  curl --fail --silent --show-error --location --retry 2 --max-time 120 \
    --dump-header headers.txt "$url" -o complete.zip
  if echo "$expected  complete.zip" | sha256sum --check; then
    break
  fi
  echo "Attempt $attempt got $(wc -c < complete.zip) bytes, sha256 $(sha256sum complete.zip | cut -d' ' -f1)" >&2
  grep -iE '^(HTTP/|content-type|content-length|last-modified|cf-cache-status)' headers.txt >&2 || true
  [ "$attempt" -lt 3 ] || exit 1
  sleep $((attempt * 15))
done
rm headers.txt
unzip -q complete.zip
