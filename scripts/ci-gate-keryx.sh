#!/usr/bin/env bash
# scripts/ci-gate-keryx.sh: make pre-push's fleet hook tests (#739) with keryx's main, as CI
# checks it out, not a local clone's possibly stale branch (KERYX_REPO, default ~/ajsoftworks/keryx).
set -euo pipefail
cd "$(dirname "$0")/.."
repo=${KERYX_REPO:-$HOME/ajsoftworks/keryx}
[[ -d $repo/.git ]] || { echo "needs a keryx clone at $repo (CI checks keryx out for the parity cases)"; exit 1; }
git -C "$repo" fetch -q origin main
t=$(mktemp -d)
trap 'rm -rf -- "${t:?}"' EXIT
git -C "$repo" archive origin/main src | tar -x -C "$t"
KERYX_SRC=$t/src bash hooks/test_fleet.sh
