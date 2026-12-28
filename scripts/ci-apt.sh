#!/usr/bin/env bash
# scripts/ci-apt.sh COMMAND...: runs COMMAND, an apt-get install or one that starts some, as root on
# CI's throwaway runner, in three tries that each have a limit. An apt-get gets fresh lists first.
# apt leaves a mirror that fails, never one that is slow: Azure's once took 17 minutes for 69 MB
# that take 10 s (#1217). A second try on the same one was as slow, so after the first the runner's
# first mirror is out of its list, and what was fetched is kept.
# research(2026-12): man apt-transport-mirror; actions/runner-images configure-apt-sources.sh.
set -euo pipefail
(( $# )) || { echo "ci-apt: no command" >&2; exit 2; }
mirrors=${APT_MIRRORS:-/etc/apt/apt-mirrors.txt}
limits=(60 120 240)
for try in 1 2 3; do
  limit=${limits[try - 1]}
  # timeout runs as root, so a stopped try's apt-get goes with it; its dpkg, a session of its own,
  # ends a moment later, so the next try waits for dpkg's lock.
  # shellcheck disable=SC2016 # the inner shell's own $1 and $@
  if sudo env "PATH=$PATH" timeout -k 15 "$limit" bash -c \
    'until dpkg --configure -a; do sleep 1; done; { [[ $1 != apt-get ]] || apt-get update; } && "$@"' ci-apt "$@"; then
    exit 0
  fi
  echo "::warning::system packages: try $try of 3 failed or took over $limit s"
  if grep -qs 'priority:2' "$mirrors"; then sudo sed -i '/priority:1$/d' "$mirrors"; fi
done
exit 1
