#!/usr/bin/env bash
# ci-root.sh checkout|GitHub: the root helpers' paste (#830) run for real, as root, on GitHub's
# throwaway runner. checkout: stopped half way, run, run again, then with a changed file, a link and
# a wrong owner, each refused; it reads every file from the tested commit (ci-served.sh) and cuts the
# runner off from GitHub first. GitHub: the paste as a person runs it, the one case that downloads.
# Never anywhere else: it stops at once unless it is on a GitHub-hosted runner (test_root.py holds
# that), and ci-gate.toml keeps it out of make pre-push. It does not show WSL's own systemd,
# wsl.exe or a machine short of large blocks.
if [[ ${GITHUB_ACTIONS:-} != true || ${RUNNER_ENVIRONMENT:-} != github-hosted ]] || grep -qi microsoft /proc/version; then
  echo "ci-root.sh runs as root: only on GitHub's hosted runner, never on a person's machine" >&2
  exit 3
fi
set -euo pipefail
[[ $# == 1 && ($1 == checkout || $1 == GitHub) ]] || { echo "usage: ci-root.sh checkout|GitHub" >&2; exit 2; }
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
source fleet/root/ci-lib.sh
out=$RUNNER_TEMP/out # what the installer last said
from=()              # checkout: where its bash finds the functions that stand in for the network
root() { sudo /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin "${from[@]}" /bin/bash --noprofile --norc "$@"; }
step() { echo "== $*"; }
bad() { echo "::error::${*//%/%25}"; exit 1; }
files=(/usr/local/sbin/wsl-defrag /usr/local/sbin/fleet-guard-update /etc/systemd/system/wsl-defrag.service /etc/systemd/system/wsl-defrag.timer
  /usr/local/lib/fleet-guard /etc/claude-code/managed-settings.d/50-fleet-guard.json)
state() { sudo find "${files[@]}" -printf '%p %y %U:%G %m\n' -type f -exec sha256sum '{}' ';'; }
refused() { # WHAT WHY COMMAND..: it fails for that reason and changes no file
  local what=$1 why=$2 was rc=0
  shift 2
  was=$(state)
  "$@" 2>&1 | tee "$out" || rc=$?
  ((rc != 0)) || bad "$what was not refused"
  grep -q -- "$why" "$out" || bad "$what was refused for something else (exit $rc): $(said "$out")"
  [[ $(state) == "$was" ]] || bad "$what: refused, but files changed"
}
alone() { [[ -z $(sudo find "${files[@]}" \( ! -uid 0 -o -perm /022 -o -type l \)) ]] || bad "something is not root's alone"; }

# The runner image leaves some of /usr/local writable to all, which the install refuses.
sudo chmod go-w /usr/local /usr/local/sbin /usr/local/lib /etc /etc/systemd /etc/systemd/system
line=$(PASTE_REF=HEAD bash fleet/root/paste.sh)
body=${line#*"-euc '"}
body=${body%"'"}
[[ $body != "$line" && $body == cd* ]] || bad "cannot read the paste: $line"
commit=$(git rev-parse HEAD)
url=$(grep -oE 'https://[^;]+' <<<"$body")
pasted() { # it ended well, and named the short command
  [[ $(tail -1 "$out") == "ALL DONE" ]] || bad "the paste of $url did not end in ALL DONE: $(said "$out")"
  grep -qxF -- "$(cat fleet/root/update-line.txt)" "$out" || bad "the paste did not name the short command"
}

if [[ $1 == GitHub ]]; then
  step "the paste, downloaded from GitHub"
  # GitHub's advice is to wait at least a minute, then longer each time, then give up
  # (docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api).
  statuses=()
  for wait in 60 120 0; do
    rc=0 log=$out
    root -euc "$body" 2>&1 | tee "$out" || rc=$?
    if ((rc == 0)) || grep -q "it needs a new paste" "$out"; then
      git fetch -q --depth 1 origin main 2>"$out.main" && break
      log=$out.main
    fi
    lost "$log" "$url" || bad "the paste of $url failed (exit $rc): $(said "$log")"
    statuses+=("$STATUS")
    what="GitHub did not serve $FILE: HTTP $STATUS$([[ $STATUS != 000 ]] || echo " (no answer)") from $FROM"
    echo "try ${#statuses[@]}: $what"
    ((wait)) || {
      what+=", at the last of ${#statuses[@]} tries (HTTP ${statuses[*]})"
      github_down "${statuses[@]}" || bad "$what. It said: $(said "$log")"
      # The fault is GitHub's own, so it holds up no pull request, but it never passes unseen.
      what+=". Run this job again when githubstatus.com is clear. It said: $(said "$log")"
      echo "::warning title=The root helpers' download is NOT checked::${what//%/%25}"
      exit 0
    }
    sleep "$wait"
  done
  # The updater takes the guard from main. A pull request that changes which files the guard is made
  # of is refused there, as it should be.
  list() { git show "$1:fleet/root/fleet-guard-update" 2>/dev/null | grep -E '^(CODE|ENTRY) = ' || true; }
  if [[ -z $(list FETCH_HEAD) || $(list FETCH_HEAD) == "$(list HEAD)" ]]; then
    ((rc == 0)) || bad "the paste of $url failed (exit $rc): $(said "$out")"
    pasted
    alone
  else
    ((rc != 0)) || bad "a guard of other files than main's was not refused"
  fi
  echo "all good"
  exit
fi

# The tested commit as GitHub would serve it, for ci-served.sh: its files under its own name, and
# main as one commit of them (the runner's checkout has no history to follow).
served=$RUNNER_TEMP/served
mkdir -p "$served/files/$commit"
git archive "$commit" fleet/root | tar -x -C "$served/files/$commit"
git init -q --bare "$served/main.git"
git -C "$served/main.git" config uploadpack.allowFilter true
git -C "$served/main.git" config uploadpack.allowAnySHA1InWant true
tip=$(git -c user.name=ci -c user.email=ci@example.com commit-tree -m "the tested commit" "$commit^{tree}")
git push -q "$served/main.git" "$tip:refs/heads/main"
sudo chown -R root:root "$served"
from=("SERVED=$served" "BASH_ENV=$PWD/fleet/root/ci-served.sh")
# A case that still wants the network fails here on every run, not in GitHub's next outage.
echo "0.0.0.0 github.com raw.githubusercontent.com codeload.github.com api.github.com" | sudo tee -a /etc/hosts
if curl -qs --max-time 20 -o /dev/null "$url"; then bad "the runner still reaches GitHub"; fi

update() { root -c /usr/local/sbin/fleet-guard-update; }
run_paste() { # what it said is in $out; a function named paste would hide the program
  local rc=0
  root -euc "$body" 2>&1 | tee "$out" || rc=$?
  ((rc == 0)) || bad "the paste failed (exit $rc): $(said "$out")"
  pasted
}

step "stopped half way: the files are in, the timer is not on"
rc=0
# shellcheck disable=SC2016 # root's own shell expands it
root -c 'source "$1/fleet/root/bootstrap.sh"; service() { echo "stopped at systemctl $1"; exit 9; }; main "$0"' "$commit" "$PWD" 2>&1 | tee "$out" || rc=$?
((rc == 9)) || bad "it did not get to where it was to be stopped (exit $rc): $(said "$out")"
[[ -e /usr/local/sbin/wsl-defrag ]] || bad "it stopped before any file"
[[ ! -e /usr/local/lib/fleet-guard ]] || bad "it stopped too late"

step "the paste"
run_paste
first=$(state)

step "the paste again"
run_paste
[[ $(state) == "$first" ]] || bad "a second run left something else"
alone

step "the timer, and a real compaction and cache drop"
systemctl is-enabled wsl-defrag.timer
systemctl is-active wsl-defrag.timer
sleep 5 # past the one run that a start brings (OnActiveSec), so that the next one is a repeat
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
refused "a changed file" "is not the file this paste names" root -c 'source "$1/fleet/root/bootstrap.sh"; eval "real_$(declare -f fetch)"; fetch() { real_fetch "$@" && echo "# x" >>"$2"; }; main "$0"' "$commit" "$PWD"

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
rc=0
update 2>&1 | tee "$out" || rc=$?
((rc == 0)) || bad "the short command failed (exit $rc): $(said "$out")"
[[ $(state) == "$first" ]] || bad "the short command left something else"
echo "all good"
