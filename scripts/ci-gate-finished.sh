#!/usr/bin/env bash
# scripts/ci-gate-finished.sh [--mutate]: fleet/test_finished.py against techne at the commit named
# here, in CI alone (ci-gate.toml, full = false). techne's hygiene.py decides what is finished, so
# moving the pin means running this again: --mutate also breaks each guard of both repos in a copy.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -I fleet/test_finished.py --may-run  # before anything is fetched
# git sets GIT_DIR for what an alias or `git rebase --exec` starts: the checkout below would then
# land in that repo.
own=$(git rev-parse --local-env-vars)
mapfile -t own <<<"$own"
unset "${own[@]}"
pin=436ea16ccd737dedfe6c478e5cc07d689f70d457  # ajbarea/techne main, #694
t=$(mktemp -d)
trap 'rm -rf -- "${t:?}"' EXIT
git init -q "$t/techne"
fetch() { git -C "$t/techne" fetch -q --depth 1 -- "${TECHNE_URL:-https://github.com/ajbarea/techne}" "$pin"; }
fetch || { sleep 10; fetch; } || { sleep 30; fetch; }
git -C "$t/techne" checkout -q --detach FETCH_HEAD
FLEET_TECHNE=$t/techne python3 -I fleet/test_finished.py
if [[ ${1:-} == --mutate ]]; then FLEET_TECHNE=$t/techne python3 -I fleet/test_finished.py --mutate; fi
