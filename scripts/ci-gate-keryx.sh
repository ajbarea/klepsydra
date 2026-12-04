#!/usr/bin/env bash
# scripts/ci-gate-keryx.sh: make pre-push's fleet hook tests (#739) on keryx's main as CI checks
# it out: a shallow clone of ajbarea/keryx (KERYX_URL) in a temp folder, so no local clone's
# branch or refs are read or written, and two runs at once share nothing.
set -euo pipefail
cd "$(dirname "$0")/.."
t=$(mktemp -d)
trap 'rm -rf -- "${t:?}"' EXIT
git clone -q --depth 1 --branch main -- "${KERYX_URL:-https://github.com/ajbarea/keryx}" "$t/keryx"
KERYX_SRC=$t/keryx/src bash -c "${KERYX_CHECK:-bash hooks/test_fleet.sh}"
