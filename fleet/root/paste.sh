#!/usr/bin/env bash
# paste.sh [--memory-only]: print the one line that installs the root helpers (#830), to paste into
# Windows PowerShell. It pins bootstrap.sh by commit and hash, both read from origin/main, so
# fetch first; it installs nothing itself. Clearing WSLENV and starting from an empty
# environment keep what a session set on the Windows side out of the root shell.
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
ref=${PASTE_REF:-origin/main}
[[ $# == 0 || ($# == 1 && $1 == --memory-only) ]] || { echo "usage: paste.sh [--memory-only]" >&2; exit 2; }
commit=$(git -C "$repo" rev-parse --verify "$ref^{commit}")
sum=$(git -C "$repo" show "$commit:fleet/root/bootstrap.sh" | sha256sum)
sum=${sum%% *}
url=https://raw.githubusercontent.com/ajbarea/klepsydra/$commit/fleet/root/bootstrap.sh
printf '%s\n' "\$env:WSLENV=''; C:\\Windows\\System32\\wsl.exe -u root -e /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin /bin/bash --noprofile --norc -euc 'cd /; umask 022; t=\$(mktemp -d); curl -q -fsSL --proto =https --retry 4 --max-time 60 --max-filesize 1000000 -o \$t/b $url; echo $sum \$t/b | sha256sum -c --quiet; /bin/bash --noprofile --norc \$t/b $commit${1:+ $1}; rm -r \$t'"
