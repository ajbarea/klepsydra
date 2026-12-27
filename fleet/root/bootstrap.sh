#!/bin/bash
# bootstrap.sh COMMIT [--memory-only]: the one root paste of #830. Installs, root-owned, the WSL
# memory timer (#236) and fleet-guard-update, starts the timer, and runs the first guard update.
# --memory-only: the timer alone, for any WSL 2 machine (docs/wsl-memory.md).
# fleet/root/paste.sh prints the line to paste. It downloads this file at one commit, checks its
# hash, and runs it as root with an empty environment. This file then fetches the others at the
# same commit and checks each against the hash below before anything is installed or run.
# Every step can be repeated: stopped anywhere, the same paste run again ends the same way.
set -euo pipefail

PREFIX="" # the tests' scratch root
OWNER=0   # who owns every folder and file here; the tests' own user there
RAW=https://raw.githubusercontent.com/ajbarea/klepsydra
SBIN=/usr/local/sbin
UNITS=/etc/systemd/system
# test_root.py holds these to the files beside this one; `test_root.py --write` updates them.
SUMS="\
7ab8cd794ea9ffa17388e26d43a1cd3e4c748d24c16dc1911e2d12a62226a050  wsl-defrag
98b8e96d656f11614574419acc63857c023005c5fc7de08989803d3908c005ba  wsl-defrag.service
f44390ae4082f25446795fd9b0d0733d3c87bb8aee2e1b61a449094d387d7f6d  wsl-defrag.timer
0cd5742755175b2964e902c129920da9f8d9081d0ff10c4115b2464e7234ca6f  fleet-guard-update
00e3de1bf6cfbf29c0580d487a15afb4c2b6cfa65ce1b63004675bfff160af53  update-line.txt
"

LEFT="Nothing was changed." TOLD="" T=""
stop() { TOLD=1; echo "FAILED: $*. $LEFT The same paste can be run again." >&2; exit 1; }
ended() { # however it ends: a step that failed on its own is named too
  local rc=$?
  if [[ -n $T ]]; then rm -rf -- "${T:?}"; fi
  if ((rc != 0)) && [[ -z $TOLD ]]; then echo "FAILED: a step did not finish (exit $rc). $LEFT The same paste can be run again." >&2; fi
}
fetch() { # URL FILE: one that fails says its URL and its HTTP status (000: no answer)
  /usr/bin/curl -q -fsSL --proto '=https' --retry 4 --retry-all-errors --max-time 60 --max-filesize 1000000 \
    -w '%{onerror}%{stderr}curl: HTTP %{http_code} from %{url_effective}\n' -o "$2" -- "$1"
}
own() { # PATH f|d: refuse it, when it exists, unless it is root's alone and no link
  local o m
  [[ -L $1 ]] && stop "$1 is a link"
  [[ -e $1 ]] || return 0
  if [[ $2 == d ]]; then [[ -d $1 ]] || stop "$1 is not a folder"; else [[ -f $1 ]] || stop "$1 is not a plain file"; fi
  read -r o m < <(stat -c '%u %a' -- "$1")
  [[ $o == "$OWNER" ]] || stop "$1 belongs to user $o, not $OWNER"
  m=00$m
  [[ ${m: -2:1} != [2367] && ${m: -1} != [2367] ]] || stop "others may write $1 (mode ${m#00})"
  [[ $(ls -ld -- "$1") != ??????????+* ]] || stop "others may write $1 (it has an ACL)"
}
folder() { # PATH: it and each folder above it, made where missing
  local here=$PREFIX part parts
  own "${here:-/}" d
  IFS=/ read -ra parts <<<"${1#/}"
  for part in "${parts[@]}"; do
    here+=/$part
    own "$here" d
    [[ -d $here ]] || mkdir -m 0755 -- "$here"
  done
}
put() { # FILE DEST MODE: in one step, so no stop leaves half a file
  local new=$PREFIX$2.new
  own "$new" f
  rm -f -- "$new"
  install -m "$3" -T -- "$1" "$new"
  sync -- "$new"
  mv -fT -- "$new" "$PREFIX$2"
}
service() { systemctl "$@"; }

main() {
  local commit=${1:-} only=${2:-} t f
  trap ended EXIT
  umask 022
  cd /
  [[ $commit =~ ^[0-9a-f]{40}$ && ($# == 1 || ($# == 2 && $only == --memory-only)) ]] ||
    stop "usage: bootstrap.sh COMMIT [--memory-only]"
  [[ $EUID == "$OWNER" ]] || stop "this must run as root"
  [[ -d $PREFIX/run/systemd/system ]] ||
    stop "systemd is not running here: put systemd=true under [boot] in /etc/wsl.conf, then run wsl --shutdown"

  T=$(mktemp -d) t=$T
  local files=(wsl-defrag wsl-defrag.service wsl-defrag.timer)
  [[ -n $only ]] || files+=(fleet-guard-update update-line.txt)
  for f in "${files[@]}"; do
    fetch "$RAW/$commit/fleet/root/$f" "$t/$f" || stop "could not download $f"
  done
  for f in "${files[@]}"; do
    [[ -f $t/$f && ! -L $t/$f ]] || stop "$f is not a plain file"
    (cd "$t" && grep -E "^[0-9a-f]{64}  $f\$" <<<"$SUMS" | sha256sum -c --quiet --strict -) || stop "$f is not the file this paste names"
  done

  folder "$SBIN"
  folder "$UNITS"
  for f in "$SBIN/wsl-defrag" "$SBIN/fleet-guard-update" "$UNITS/wsl-defrag.service" "$UNITS/wsl-defrag.timer"; do
    own "$PREFIX$f" f
  done
  LEFT="Each file in place is whole."
  put "$t/wsl-defrag" "$SBIN/wsl-defrag" 0755
  put "$t/wsl-defrag.service" "$UNITS/wsl-defrag.service" 0644
  put "$t/wsl-defrag.timer" "$UNITS/wsl-defrag.timer" 0644
  [[ -n $only ]] || put "$t/fleet-guard-update" "$SBIN/fleet-guard-update" 0755
  service daemon-reload
  service enable --quiet wsl-defrag.timer
  service restart wsl-defrag.timer
  # A pass that was stopped makes the next ones wait, and fail meanwhile: this run starts afresh.
  rm -f -- "$PREFIX/run/wsl-defrag/last"
  service start wsl-defrag.service || stop "the memory check does not run: journalctl -u wsl-defrag.service says why"
  service is-active --quiet wsl-defrag.timer || stop "the memory timer is not running"
  echo "OK: the memory timer is running"
  [[ -n $only ]] && return
  "$PREFIX$SBIN/fleet-guard-update" || stop "the memory timer is in, the guard update is not"
  echo "After a guard change, from now on:"
  cat -- "$t/update-line.txt"
  echo "ALL DONE"
}
[[ ${BASH_SOURCE[0]:-$0} != "$0" ]] || main "$@"
