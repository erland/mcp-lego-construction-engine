#!/usr/bin/env bash
set -euo pipefail

destination=$1
mkdir -p "$destination"
cd "$destination"
url=https://library.ldraw.org/library/updates/complete.zip
expected=5aa29ab0e89f8956922eb3ccee8bdc98b99c1b51f2766ca3419315b9ad210241
# The download sometimes arrives as something else than the pinned file, so
# try again, and say what came instead to tell a new release from a bad copy.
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
