#!/usr/bin/env bash
# paste.sh [--memory-only]: print the one line that installs the root helpers (#830) the first time,
# to paste into Windows PowerShell. It pins origin/main's bootstrap.sh by commit and hash, in the
# words fleet-guard-update has for it, and installs nothing itself. Any session can change this file
# or what origin/main names, so whoever pastes compares the commit with GitHub's own page first;
# once fleet-guard-update is installed, that root-owned command prints the line instead.
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
[[ $# == 0 || ($# == 1 && $1 == --memory-only) ]] || { echo "usage: paste.sh [--memory-only]" >&2; exit 2; }
[[ -n ${PASTE_REF:-} ]] || git -C "$repo" fetch -q origin main
commit=$(git -C "$repo" rev-parse --verify "${PASTE_REF:-origin/main}^{commit}")
python3 -I - "$repo" "$commit" "${1:-}" <<'EOF'
import subprocess, sys
repo, sha, only = sys.argv[1:]
def show(name):
    return subprocess.run(["git", "-C", repo, "show", f"{sha}:fleet/root/{name}"], check=True, stdout=subprocess.PIPE).stdout
up = {"__name__": "up"}
exec(compile(show("fleet-guard-update"), "fleet-guard-update", "exec"), up)
print(up["paste_line"](sha, show("bootstrap.sh"), only))
EOF
echo "Before you paste it: $commit must be the newest commit on https://github.com/ajbarea/klepsydra/commits/main, and the rest the line in https://github.com/ajbarea/klepsydra/blob/main/docs/fleet-guard.md" >&2
