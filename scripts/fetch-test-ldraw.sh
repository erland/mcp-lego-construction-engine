#!/usr/bin/env bash
set -euo pipefail

destination=$1
mkdir -p "$destination"
cd "$destination"
curl --fail --silent --show-error --location --retry 2 --max-time 120 \
  https://library.ldraw.org/library/updates/complete.zip -o complete.zip
sha256sum --check <<'HASHES'
5aa29ab0e89f8956922eb3ccee8bdc98b99c1b51f2766ca3419315b9ad210241  complete.zip
HASHES
unzip -q complete.zip
