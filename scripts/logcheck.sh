#!/usr/bin/env bash
# scripts/logcheck.sh [--format github]: techne's logging standard, checked by its own logcheck.py
# at the commit named here; `make lint` and CI run it alike. fleet/applog.py is a copy of techne's
# logger, which logcheck compares: a pin that moves past a change of it needs the new copy too.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/techne-at.sh
pin=f0c08350166a6dc590cb0bba56511be0e3980734  # ajbarea/techne main
t=$(mktemp -d)
trap 'rm -rf -- "${t:?}"' EXIT
techne_at "$pin" "$t/techne"
python3 -I "$t/techne/plugins/techne/skills/logging/scripts/logcheck.py" "$@" .
