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
refused() { # WHAT WHY COMMAND..: it fails for that reason and changes no file
  local what=$1 why=$2 was rc=0
  shift 2
  was=$(state)
  "$@" 2>&1 | tee "$RUNNER_TEMP/refused" || rc=$?
  ((rc != 0)) || bad "$what was not refused"
  grep -q -- "$why" "$RUNNER_TEMP/refused" || bad "$what was refused for something else"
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

# The updater takes the guard from main. A pull request that changes which files the guard is made
# of is refused there, as it should be; then the guard comes from the pull request's own commits,
# through the same installed file with only its branch changed.
git fetch -q --depth 1 origin main
list() { git show "$1:fleet/root/fleet-guard-update" 2>/dev/null | grep -E '^(CODE|ENTRY) = ' || true; }
other=no
[[ -z $(list FETCH_HEAD) || $(list FETCH_HEAD) == "$(list HEAD)" ]] || other=yes
main_at() { git ls-remote origin refs/heads/main; }
started=$(main_at)
same() { # whether the files are as they were; a merge to main meanwhile is not this change's fault
  [[ $(state) == "$first" ]] && return
  [[ $(main_at) != "$started" ]] || return 1
  echo "main moved during this run"
  started=$(main_at) first=$(state)
}
update() {
  [[ $other == yes ]] || { sudo /usr/local/sbin/fleet-guard-update; return; }
  sudo /usr/bin/env -i PATH=/usr/bin:/bin /usr/bin/python3 -I -c 'import sys
src = open("/usr/local/sbin/fleet-guard-update").read()
up = {"__name__": "up"}
exec(compile(src, "fleet-guard-update", "exec"), up)
up["BRANCH"] = sys.argv[1]
sys.exit(up["main"]([]))' "${GITHUB_REF/%\/merge//head}"
}
paste() { # its output in $RUNNER_TEMP/out
  local rc=0
  root -euc "$body" 2>&1 | tee "$RUNNER_TEMP/out" || rc=$?
  if [[ $other == yes ]]; then
    { ((rc != 0)) && grep -qE "it needs a new paste|main does not follow" "$RUNNER_TEMP/out"; } || bad "a guard of other files than main's was not refused"
    update
    return
  fi
  ((rc == 0)) && [[ $(tail -1 "$RUNNER_TEMP/out") == "ALL DONE" ]] ||
    bad "the paste of $(grep -oE 'https://[^;]+' <<<"$body") did not end in ALL DONE (exit $rc): $(tail -1 "$RUNNER_TEMP/out")"
  grep -qxF -- "$(cat fleet/root/update-line.txt)" "$RUNNER_TEMP/out" || bad "the paste did not name the short command"
}

step "stopped half way: the files are in, the timer is not on"
rc=0
# shellcheck disable=SC2016 # root's own shell expands it
root -c 'source "$1/fleet/root/bootstrap.sh"; service() { echo "stopped at systemctl $1"; exit 9; }; main "$0"' "$commit" "$here" || rc=$?
((rc == 9)) || bad "the stop did not stop it (exit $rc)"
[[ -e /usr/local/sbin/wsl-defrag ]] || bad "it stopped before any file"
[[ ! -e /usr/local/lib/fleet-guard ]] || bad "it stopped too late"

step "the paste"
paste
first=$(state)

step "the paste again"
paste
same || bad "a second run left something else"
[[ -z $(sudo find "${files[@]}" \( ! -uid 0 -o -perm /022 -o -type l \)) ]] || bad "something is not root's alone"

step "the timer, and a real compaction and cache drop"
systemctl is-enabled wsl-defrag.timer
systemctl is-active wsl-defrag.timer
runs=$(systemctl show -P LastTriggerUSecMonotonic wsl-defrag.timer)
sleep 25
[[ $(systemctl show -P LastTriggerUSecMonotonic wsl-defrag.timer) != "$runs" ]] || bad "the timer does not fire"
[[ $(systemctl show -P Result wsl-defrag.service) == success ]] || bad "the timer's pass failed"
sudo systemctl stop wsl-defrag.timer
# In the unit itself, sandbox and all: only the two limits differ, so that any machine is short.
sudo mkdir /etc/systemd/system/wsl-defrag.service.d
printf '%s\n' '[Service]' 'ExecStart=' 'ExecStart=/bin/bash -c "source /usr/local/sbin/wsl-defrag; COMPACT_BELOW=99999999 DROP_BELOW=99999999; main"' |
  sudo tee /etc/systemd/system/wsl-defrag.service.d/ci.conf
sudo rm -f /run/wsl-defrag/last
sudo systemctl daemon-reload
sudo systemctl start wsl-defrag.service || bad "the forced pass failed"
sudo journalctl --sync
sudo journalctl -u wsl-defrag.service -o cat --no-pager | tee "$RUNNER_TEMP/pass"
grep -q 'after a cache drop' "$RUNNER_TEMP/pass" || bad "a pass that found too little did not compact and drop"
sudo rm /etc/systemd/system/wsl-defrag.service.d/ci.conf
sudo rmdir /etc/systemd/system/wsl-defrag.service.d
sudo systemctl daemon-reload
sudo systemctl start wsl-defrag.timer

step "a changed file"
# shellcheck disable=SC2016 # root's own shell expands it
refused "a changed file" "is not the file this paste names" root -c 'source "$1/fleet/root/bootstrap.sh"; eval "real_$(declare -f fetch)"; fetch() { real_fetch "$@" && echo "# x" >>"$2"; }; main "$0"' "$commit" "$here"

step "a link"
sudo mv /usr/local/sbin/wsl-defrag /usr/local/sbin/kept
sudo ln -s kept /usr/local/sbin/wsl-defrag
refused "a link" "wsl-defrag is a link" root -euc "$body"
sudo mv -fT /usr/local/sbin/kept /usr/local/sbin/wsl-defrag
sudo mv /usr/local/lib/fleet-guard /usr/local/lib/kept
sudo ln -s kept /usr/local/lib/fleet-guard
refused "a link to the guard" "fleet-guard is a link" update
sudo rm /usr/local/lib/fleet-guard
sudo mv -T /usr/local/lib/kept /usr/local/lib/fleet-guard

step "a wrong owner"
sudo chown nobody /etc/systemd/system/wsl-defrag.service
refused "a wrong owner" "wsl-defrag.service belongs to user" root -euc "$body"
sudo chown root /etc/systemd/system/wsl-defrag.service
sudo chown nobody /usr/local/lib/fleet-guard/fleet_guard.py
refused "a wrong owner in the guard" "fleet_guard.py belongs to user" update
sudo chown root /usr/local/lib/fleet-guard/fleet_guard.py
[[ $(state) == "$first" ]] || bad "the refusals left something else"

step "the short command"
update
same || bad "the short command left something else"
echo "all good"
