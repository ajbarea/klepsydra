#!/usr/bin/env bash
# ci-root.sh: the root helpers' paste (#830) run for real, as root, on GitHub's throwaway runner:
# stopped half way, run, run again, then with a changed file, a link and a wrong owner, each refused.
# Never anywhere else: it stops at once unless it is on a GitHub-hosted runner (test_root.py holds
# that), and ci-gate.toml keeps it out of make pre-push. It does not show WSL's own systemd,
# wsl.exe or a machine short of large blocks.
if [[ ${GITHUB_ACTIONS:-} != true || ${RUNNER_ENVIRONMENT:-} != github-hosted ]] || grep -qi microsoft /proc/version; then
  echo "ci-root.sh runs as root: only on GitHub's hosted runner, never on a person's machine" >&2
  exit 3
fi
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
root() { sudo /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin /bin/bash --noprofile --norc "$@"; }
step() { echo "== $*"; }
bad() { echo "::error::$*"; exit 1; }
files=(/usr/local/sbin/wsl-defrag /usr/local/sbin/fleet-guard-update /etc/systemd/system/wsl-defrag.service /etc/systemd/system/wsl-defrag.timer
  /usr/local/lib/fleet-guard /etc/claude-code/managed-settings.d/50-fleet-guard.json)
state() { sudo find "${files[@]}" -printf '%p %y %U:%G %m\n' -type f -exec sha256sum '{}' ';'; }
refused() { # WHAT COMMAND..: it fails and changes no file
  local what=$1 was rc=0
  shift
  was=$(state)
  "$@" || rc=$?
  ((rc != 0)) || bad "$what was not refused"
  [[ $(state) == "$was" ]] || bad "$what: refused, but files changed"
}

# The runner image leaves some of /usr/local writable to all, which the install refuses.
sudo chmod go-w /usr/local /usr/local/sbin /usr/local/lib /etc /etc/systemd /etc/systemd/system
line=$(PASTE_REF=HEAD bash fleet/root/paste.sh)
body=${line#*"-euc '"}
body=${body%"'"}
[[ $body != "$line" && $body == cd* ]] || bad "cannot read the paste: $line"
commit=$(git rev-parse HEAD)
here=$PWD

step "stopped half way: the files are in, the timer is not on"
rc=0
# shellcheck disable=SC2016 # root's own shell expands it
root -c 'source "$1/fleet/root/bootstrap.sh"; service() { echo "stopped at systemctl $1"; exit 9; }; main "$0"' "$commit" "$here" || rc=$?
((rc == 9)) || bad "the stop did not stop it (exit $rc)"
[[ -e /usr/local/sbin/wsl-defrag ]] || bad "it stopped before any file"
[[ ! -e /usr/local/lib/fleet-guard ]] || bad "it stopped too late"

step "the paste"
root -euc "$body" | tee "$RUNNER_TEMP/out"
[[ $(tail -1 "$RUNNER_TEMP/out") == "ALL DONE" ]] || bad "the paste did not end in ALL DONE"
grep -qxF -- "$(cat fleet/root/update-line.txt)" "$RUNNER_TEMP/out" || bad "the paste did not name the short command"
first=$(state)

step "the paste again"
root -euc "$body"
[[ $(state) == "$first" ]] || bad "a second run left something else"
[[ -z $(sudo find "${files[@]}" \( ! -uid 0 -o -perm /022 -o -type l \)) ]] || bad "something is not root's alone"

step "the timer, and a real compaction and cache drop"
systemctl is-enabled wsl-defrag.timer
systemctl is-active wsl-defrag.timer
runs=$(systemctl show -P LastTriggerUSecMonotonic wsl-defrag.timer)
sleep 25
[[ $(systemctl show -P LastTriggerUSecMonotonic wsl-defrag.timer) != "$runs" ]] || bad "the timer does not fire"
[[ $(systemctl show -P Result wsl-defrag.service) == success ]] || bad "the timer's pass failed"
sudo systemctl stop wsl-defrag.timer
root -c 'source /usr/local/sbin/wsl-defrag; COMPACT_BELOW=99999999 DROP_BELOW=99999999; main' | tee "$RUNNER_TEMP/pass"
grep -q 'after a cache drop' "$RUNNER_TEMP/pass" || bad "a pass that found too little did not compact and drop"
sudo systemctl start wsl-defrag.timer

step "a changed file"
# shellcheck disable=SC2016 # root's own shell expands it
refused "a changed file" root -c 'source "$1/fleet/root/bootstrap.sh"; eval "real_$(declare -f fetch)"; fetch() { real_fetch "$@" && echo "# x" >>"$2"; }; main "$0"' "$commit" "$here"

step "a link"
sudo mv /usr/local/sbin/wsl-defrag /usr/local/sbin/kept
sudo ln -s kept /usr/local/sbin/wsl-defrag
refused "a link" root -euc "$body"
sudo mv -fT /usr/local/sbin/kept /usr/local/sbin/wsl-defrag
sudo mv /usr/local/lib/fleet-guard /usr/local/lib/kept
sudo ln -s kept /usr/local/lib/fleet-guard
refused "a link to the guard" sudo /usr/local/sbin/fleet-guard-update
sudo rm /usr/local/lib/fleet-guard
sudo mv -T /usr/local/lib/kept /usr/local/lib/fleet-guard

step "a wrong owner"
sudo chown nobody /etc/systemd/system/wsl-defrag.service
refused "a wrong owner" root -euc "$body"
sudo chown root /etc/systemd/system/wsl-defrag.service
sudo chown nobody /usr/local/lib/fleet-guard/fleet_guard.py
refused "a wrong owner in the guard" sudo /usr/local/sbin/fleet-guard-update
sudo chown root /usr/local/lib/fleet-guard/fleet_guard.py
[[ $(state) == "$first" ]] || bad "the refusals left something else"

step "the short command"
sudo /usr/local/sbin/fleet-guard-update
[[ $(state) == "$first" ]] || bad "the short command left something else"
echo "all good"
