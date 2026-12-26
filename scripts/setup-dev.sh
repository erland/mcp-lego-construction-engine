#!/usr/bin/env bash
# What CI uses to run the tests: pinned FormBlocks and LDraw, and a virtualenv.
# Usage: bash scripts/setup-dev.sh [directory], by default .cache/dev
set -euo pipefail

repository=$(cd "$(dirname "$0")/.." && pwd)
destination=${1:-$repository/.cache/dev}
mkdir -p "$destination"
destination=$(cd "$destination" && pwd)

[ -d "$destination/formblocks/backend" ] || bash "$repository/scripts/fetch-formblocks.sh" "$destination"
[ -f "$destination/ldraw/LDConfig.ldr" ] || bash "$repository/scripts/fetch-test-ldraw.sh" "$destination"
[ -x "$destination/venv/bin/python" ] || python3 -m venv "$destination/venv"
"$destination/venv/bin/python" -m pip install -q -r "$repository/requirements.txt"

cat > "$destination/env.sh" <<ENV
export PYTHONPATH="$destination/formblocks/backend"
export LDRAW_ROOT="$destination/ldraw"
export PATH="$destination/venv/bin:\$PATH"
ENV
echo "Ready. Run:  source $destination/env.sh && python scripts/run-tests.py"
