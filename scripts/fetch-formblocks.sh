#!/usr/bin/env bash
# The pinned FormBlocks backend. The Dockerfile pins the same archive.
set -euo pipefail

destination=$1
mkdir -p "$destination"
cd "$destination"
curl --fail --silent --show-error --location --retry 2 --max-time 120 \
  https://codeload.github.com/nodemode-dev/formblocks/tar.gz/792ae9e274b6dd62220626e7ab301c2a181bffb2 \
  -o formblocks.tar.gz
sha256sum --check <<'HASHES'
c3013781866220a1a491c59f5c5eb9273be86c0c98b67910a702517d43e1907c  formblocks.tar.gz
HASHES
mkdir -p formblocks
tar -xzf formblocks.tar.gz --strip-components=1 -C formblocks
