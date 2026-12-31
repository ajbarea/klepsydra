#!/usr/bin/env bash
# Tests for the fleet's memory slices and OOM ranks. The first part needs
# nothing; the live part runs only where a systemd user manager answers: it
# starts two scopes the way launch.sh does, in a private pair of slices
# capped at a few hundred MB, each holding a claude stand-in, and checks that
# the cap's OOM kills their memory-hungry child while both stand-ins live and
# WSL keeps its margin; then the same with a child that is slow to die (#471).
# Run: make test-slice (it takes the heavy lock); SLICE_LIVE=0 runs only the first part, bare.
set -uo pipefail
# A fleet agent's own shell carries it, and it would rank the shells below that check for 0.
unset BASH_ENV

here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS SLICE_LIVE SLICE_LIVE_ONLY SLICE_LIVE_REPEAT || exit 2 # never this machine's own fleet
export FLEET_STATE="$work/state" KLEPSYDRA_DIR="$work/klepsydra" FLEET_LOG="$work/fleet.log" FLEET_SOCK="slice-test-$$"
mkdir -p "$FLEET_STATE" "$KLEPSYDRA_DIR/fleet"
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
# This machine's margin, from its own MemTotal and earlyoom config, for the live part.
live_margin=$(fleet_slice_margin "$(awk '$1 == "MemTotal:" { printf "%d", $2 / 1024 }' /proc/meminfo)")

pass=0 fail=0
check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
    if [[ -n ${GITHUB_ACTIONS:-} ]]; then
      printf '::error file=fleet/test_slice.sh,line=%s,title=slice test failed::%s (want: %s, got: %s)\n' "${BASH_LINENO[0]}" "$name" "$want" "$got"
    fi
  fi
}
units=""
cleanup() {
  local s
  # Stopping a slice stops every scope in it, so nothing the live part started outlives it.
  if [[ -n $units ]]; then
    for s in $units; do systemctl --user stop "$s" 2>/dev/null; done
    for s in $units; do rm -f -- "${XDG_RUNTIME_DIR:?}/systemd/user/${s:?}"; done
    systemctl --user daemon-reload 2>/dev/null
  fi
  if [[ -n ${XDG_RUNTIME_DIR:-} && -d $XDG_RUNTIME_DIR/systemd/user ]]; then
    rm -f -- "$XDG_RUNTIME_DIR/systemd/user"/k353test${$}*.slice 2>/dev/null || :
  fi
  keep_logs; rm -rf -- "${work:?}"
}
trap cleanup EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM

# Whether the kills in slice TOP (kernel_kills on stdin) are the kernel bug that
# kernel_loses_oom_victims names, and nothing of ours: the KIDS ranked children, and no
# other ranked process, were killed first, no ranked process was left, and at each stand-in's kill at
# least half of the last child's memory was still charged to the slice while no process
# in the kernel's list held it. Any other order (a rank swapped or missing) is not it.
kernel_lost_victim() { # TOP KIDS
  awk -v top="/$1/" -v kids="$2" -v page="$(($(getconf PAGESIZE) / 1024))" '
    /invoked oom-killer/ { held = used = ranked = mine = 0; next }
    match($0, /memory: usage [0-9]+kB/) { used = substr($0, RSTART + 14, RLENGTH - 16) + 0; next }
    /\] \[ *[0-9]+\]/ { sub(/^.*\] \[ *[0-9]+\] */, ""); held += $4 * page; if ($10 == 1000) ranked++; next }
    /oom-kill:/ { mine = index($0, top) > 0; next }
    /Killed process/ && mine {
      match($0, /anon-rss:[0-9]+/); anon = substr($0, RSTART + 9, RLENGTH - 9) + 0
      if ($0 ~ /oom_score_adj:1000$/) { killed++; last = anon; next }
      agents++
      if (killed != kids || ranked || used - held < last / 2) other = 1
    }
    END { exit !(agents && !other) }'
}

if [[ ${SLICE_LIVE_ONLY:-0} != 1 ]]; then
echo "sizes"
check "to_mib reads systemd's sizes" "$(to_mib 4G) $(to_mib 512M) $(to_mib 2048K) $(to_mib 1073741824)" "4096 512 2 1024"
check "to_mib refuses a size it cannot read" "$(to_mib 4g || echo no) $(to_mib '' || echo no) $(to_mib 1.5G || echo no)" "no no no"

echo "the orchestrator's kept memory"
cgr="$work/cg" scope=/user.slice/user-1.slice/user@1.service/app.slice/fleet-heph-1.scope
mkdir -p "$cgr$scope" "$work/proc/4242"
printf 'anon 524288000\nfile 4294967296\nkernel 52428800\nshmem 10485760\nfile_mapped 1\n' >"$cgr$scope/memory.stat"
export FLEET_CGROUP_ROOT=$cgr FLEET_PROC="$work/proc"
check "anon, kernel and shmem count; page cache does not" "$(cgroup_kept_mib "$scope")" "560"
check "a cgroup with no memory.stat fails" "$(cgroup_kept_mib /nowhere || echo none)" "none"
printf '0::%s\n' "$scope" >"$work/proc/4242/cgroup"
check "a process's cgroup, from its /proc entry" "$(proc_cgroup 4242)" "$scope"
# The orchestrator's pid stands in for heph_pid's lookup (live_session, its fleet file).
heph=4242
heph_pid() { [[ -n $heph ]] && printf '%s' "$heph"; }
check "the live reading, not kept without record" "$(orch_mem_peak) $(cat "$FLEET_STATE/orchestrator.mem" 2>/dev/null || echo unkept)" "560 unkept"
today=$(date +%F)
check "and kept with it, as today's" "$(orch_mem_peak record) $(cat "$FLEET_STATE/orchestrator.mem")" "560 $today 560"
printf 'anon 104857600\nkernel 0\nshmem 0\n' >"$cgr$scope/memory.stat"
check "a lower reading keeps the peak" "$(orch_mem_peak record) $(cat "$FLEET_STATE/orchestrator.mem")" "560 $today 560"
printf 'anon 1073741824\nkernel 0\nshmem 0\n' >"$cgr$scope/memory.stat"
check "a higher one raises it" "$(orch_mem_peak record) $(cat "$FLEET_STATE/orchestrator.mem")" "1024 $today 1024"
heph=""
check "no live orchestrator: the kept peak" "$(orch_mem_peak)" "1024"
heph=4242; printf '0::/user.slice/user-1.slice/user@1.service/app.slice/app-tmux.slice/tmux-1.scope\n' >"$work/proc/4242/cgroup"
mkdir -p "$cgr/user.slice/user-1.slice/user@1.service/app.slice/app-tmux.slice/tmux-1.scope"
printf 'anon 9663676416\n' >"$cgr/user.slice/user-1.slice/user@1.service/app.slice/app-tmux.slice/tmux-1.scope/memory.stat"
check "a claude outside a fleet scope is never read (that cgroup holds the whole tmux server)" "$(orch_mem_peak record) $(cat "$FLEET_STATE/orchestrator.mem")" "1024 $today 1024"
rm -f "$FLEET_STATE/orchestrator.mem"; heph=""
check "neither: fails" "$(orch_mem_peak || echo none)" "none"
# A worker's scope (a stale orchestrator.pane), old days, the first format.
wscope=/user.slice/user-1.slice/user@1.service/fleet.slice/fleet-workers.slice/fleet-w-3.scope
mkdir -p "$cgr$wscope"; printf 'anon 9663676416\n' >"$cgr$wscope/memory.stat"
check "a worker's scope is never read as the orchestrator's" "$(orch_mem_peak record "$wscope" || echo none) $(cat "$FLEET_STATE/orchestrator.mem" 2>/dev/null || echo unkept)" "none unkept"
printf '2026-01-01 9000\n%s 300\n%s 200\n' "$(date -d '-6 days' +%F)" "$(date -d '-7 days' +%F)" >"$FLEET_STATE/orchestrator.mem"
check "days older than the window drop out, at the read and from the file" "$(orch_mem_peak record '') | $(cat "$FLEET_STATE/orchestrator.mem")" "300 | $(date -d '-6 days' +%F) 300"
printf '750\n' >"$FLEET_STATE/orchestrator.mem"
check "a bare number (the first format) counts as today's" "$(orch_mem_peak record '') $(cat "$FLEET_STATE/orchestrator.mem")" "750 $today 750"
rm -f "$FLEET_STATE/orchestrator.mem"
heph=4242; printf '0::%s\n' "$scope" >"$work/proc/4242/cgroup"
check "a cgroup given is read without the lookup" "$(heph=""; orch_mem_peak - "$scope")" "1024"
# A record that cannot take the lock (another doctor holds it past 5 s) writes nothing.
printf '%s 1024\n' "$(date +%F)" >"$FLEET_STATE/orchestrator.mem"
stat_was=$(<"$cgr$scope/memory.stat"); printf 'anon %s\n' $((2000 << 20)) >"$cgr$scope/memory.stat"
check "#353 review 5: a record that cannot take the lock writes nothing" \
  "$(flock "$FLEET_STATE/orchestrator.mem.lock" sleep 7 & sleep 0.5; orch_mem_peak record "$scope") | $(cat "$FLEET_STATE/orchestrator.mem")" "2000 | $(date +%F) 1024"
printf '%s\n' "$stat_was" >"$cgr$scope/memory.stat"; rm -f "$FLEET_STATE/orchestrator.mem"
check "an empty one means no live orchestrator" "$(orch_mem_peak - '' || echo none)" "none"
heph=""

echo "margin"
printf 'EARLYOOM_ARGS="-m 5 -s 100,100 -r 3600"\n' >"$work/earlyoom"
export FLEET_EARLYOOM_CONF="$work/earlyoom"
# 847 + 5% of 9948 (497) = 1344, up to 1536; 847 + 1600 = 2447, up to 2560.
check "WSL's own plus earlyoom's -m line, up to a whole 512 MiB" "$(fleet_slice_margin 9948) $(fleet_slice_margin 32000)" "1536 2560"
check "earlyoom's own default, 10%, with no -m" "$(FLEET_EARLYOOM_CONF=<(echo 'EARLYOOM_ARGS="-r 60"') fleet_slice_margin 9948)" "2048"
check "-m with no space, and a kill percent after it" "$(FLEET_EARLYOOM_CONF=<(echo 'EARLYOOM_ARGS="-s 1 -m3,2"') fleet_slice_margin 9948)" "1536"
check "a commented line is not read" "$(FLEET_EARLYOOM_CONF=<(echo '#EARLYOOM_ARGS="-m 50"') fleet_slice_margin 9948)" "2048"
check "no earlyoom config: WSL's own only" "$(FLEET_EARLYOOM_CONF=$work/none fleet_slice_margin 9948)" "1024"
check "earlyoom's own line, unrounded" "$(earlyoom_line_mib 9948) $(FLEET_EARLYOOM_CONF=$work/none earlyoom_line_mib 9948)" "497 0"
# earlyoom(1): -M is KiB, and with -m too the lower line is used.
check "-M alone: its KiB" "$(FLEET_EARLYOOM_CONF=<(echo 'EARLYOOM_ARGS="-M 1048576"') fleet_slice_margin 32000)" "2048"
check "-m and -M: the lower (-M here)" "$(FLEET_EARLYOOM_CONF=<(echo 'EARLYOOM_ARGS="-m 50 -M 1048576"') fleet_slice_margin 32000)" "2048"
check "-m and -M: the lower (-m here)" "$(FLEET_EARLYOOM_CONF=<(echo 'EARLYOOM_ARGS="-m 5 -M 2097152"') fleet_slice_margin 9948)" "1536"
check "the last EARLYOOM_ARGS line counts, as the shell reads it" "$(FLEET_EARLYOOM_CONF=<(printf 'EARLYOOM_ARGS="-m 50"\nEARLYOOM_ARGS="-m 2"\n') fleet_slice_margin 9948)" "1536"
check "an indented or exported line counts too" "$(FLEET_EARLYOOM_CONF=<(printf '  export EARLYOOM_ARGS="-m 2"\n') fleet_slice_margin 9948)" "1536"

echo "caps"
printf 'MemTotal:       10186856 kB\nMemAvailable:    5151140 kB\n' >"$work/meminfo"
export FLEET_MEMINFO="$work/meminfo"
printf '811\n' >"$FLEET_STATE/orchestrator.mem"
# 9948 MiB less the 1536 margin; less the orchestrator's 811 for the workers.
check "the fleet's cap and the workers', from MemTotal, the margin and the orchestrator's peak" "$(fleet_slice_caps)" "8412 7601 1536"
rm -f "$FLEET_STATE/orchestrator.mem"
check "no reading of the orchestrator: its scope's own cap stands in" "$(fleet_slice_caps) | $(MEM_MAX=3G fleet_slice_caps)" "8412 3292 1536 | 8412 5340 1536"
printf 'MemTotal:       1572864 kB\n' >"$work/meminfo"
check "nothing left for the workers: fails" "$(fleet_slice_caps || echo none)" "none"
printf 'MemTotal:       10186856 kB\n' >"$work/meminfo"; printf '0\n' >"$FLEET_STATE/orchestrator.mem"
check "#353 review 5: a kept 0 (a hand edit) is dropped, and the scope's own cap stands in" "$(fleet_slice_caps || echo none)" "8412 3292 1536"
printf '%s 99999999999999999999\n' "$(date +%F)" >"$FLEET_STATE/orchestrator.mem"
check "#353 review 5: so is a reading past MemTotal" "$(fleet_slice_caps || echo none)" "8412 3292 1536"
rm -f "$FLEET_STATE/orchestrator.mem"
check "a peak of 0 (all to the workers, no room for the orchestrator): fails" "$(MEM_MAX=0 fleet_slice_caps || echo none)" "none"
rm -f "$FLEET_STATE/orchestrator.mem"; printf 'MemTotal:       1572864 kB\n' >"$work/meminfo"
printf 'nothing\n' >"$work/meminfo"
check "no MemTotal: fails" "$(fleet_slice_caps || echo none)" "none"
check "#353 review 5: a MemTotal that is not a number, or under 1 MiB, fails" \
  "$(FLEET_MEMINFO=<(echo 'MemTotal: abc kB') mem_total_mib || echo none) $(FLEET_MEMINFO=<(echo 'MemTotal: 0 kB') mem_total_mib || echo none)" "none none"
unset FLEET_MEMINFO
check "a slice's unit holds only the hard cap (memory.high would freeze it, not kill)" "$(fleet_slice_unit 'w' 7601 | grep -E '^Memory')" $'MemoryAccounting=yes\nMemoryMax=7601M'

echo "scope options and OOM ranks"
check "a worker's scope goes in the workers' slice, and outlives an OOM kill in it" "$(fleet_slice_opts worker)" "--slice=fleet-workers.slice -p OOMPolicy=continue"
check "the orchestrator's in the fleet's" "$(fleet_slice_opts orchestrator)" "--slice=fleet.slice -p OOMPolicy=continue"
# shellcheck disable=SC2016 # $1 and the name are the inner shell's
check "the workers' slice nests in the fleet's by name" "$(env -u FLEET_WORKER_SLICE FLEET_SLICE=x.slice bash -c '. "$1"; echo "$FLEET_WORKER_SLICE"' _ "$here/lib.sh")" "x-workers.slice"
check "BASH_ENV names oom-tool.sh" "$(fleet_oom_env)" "BASH_ENV=$here/oom-tool.sh "
check "BASH_ENV even while the file is missing: bash skips it silently and ranks again once it is back" \
  "$(FLEET_OOM_TOOL=$work/none fleet_oom_env)| $(BASH_ENV=$work/none bash -c 'echo ran' 2>&1)" "BASH_ENV=$work/none | ran"
rank() { # the OOM rank of a shell started under BASH_ENV, from a caller at rank $1
  bash -c "echo $1 >/proc/self/oom_score_adj; $(fleet_oom_env)bash -c 'cat /proc/self/oom_score_adj'"
}
check "a shell under BASH_ENV ranks itself 1000" "$(rank 0)" "1000"
check "and so does a set -eu one" "$(BASH_ENV=$FLEET_OOM_TOOL bash -euc 'cat /proc/self/oom_score_adj')" "1000"
check "bash -x shows nothing of it" "$(BASH_ENV=$FLEET_OOM_TOOL bash -xc ':' 2>&1)" "+ :"
check "a script under it keeps its own arguments" "$(BASH_ENV=$FLEET_OOM_TOOL bash -c 'echo "$0 $*"' name a b)" "name a b"
check "run as a wrapper, it ranks the command it execs" "$(bash "$FLEET_OOM_TOOL" bash -c 'cat /proc/self/oom_score_adj')" "1000"
# The floor's shell drops a rank it inherited back to 0 (a tmux server started from a ranked shell).
floor_cmd="$(fleet_oom_floor)bash -c 'cat /proc/self/oom_score_adj'"
check "the floor takes claude back to 0 from an inherited 1000" "$(bash -c "echo 1000 >/proc/self/oom_score_adj; $floor_cmd")" "0"

echo "what lets the kernel kill an agent beside a dying job (#471)"
# A process killed while its memory map is read leaves the slice, but its memory stays counted
# until the read ends; the kernel sees no kill under way and takes an agent. The forced
# case below lost a stand-in in 9 of 12 runs beside a program that read the child's map
# without a pause, in 0 of 12 without it.
# The names we know such a read by: the /proc files, psutil's calls, pmap, and ps asked for PSS
# or USS (it reads smaps_rollup). A list, so a read by another name would pass.
map_words="smaps|numa_maps|pagemap|memory_(full_info|footprint|maps)|/maps\\b|[\"'](maps|pmap)[\"']"
map_words+='|\bpmap +[-0-9$"]|\bps\b.*\b(pss|uss)\b'
map_readers() { # DIR: the lines of its programs that read a memory map, comments and this test left out
  (cd "$1" && grep -rnIE --exclude-dir=target --exclude-dir=node_modules --exclude-dir=gen --exclude='*.md' --exclude='*.json' --exclude=test_slice.sh \
    "$map_words" \
    fleet hooks scripts statusline src src-tauri 2>/dev/null | grep -vE '^[^:]+:[0-9]+:[[:space:]]*(#|//)')
}
mkdir -p "$work/maps/fleet" "$work/maps/src-tauri/fleet/src"
# shellcheck disable=SC2016 # the samples' own text
printf '# smaps in a comment\ncat "/proc/$p/%s"\n' smaps_rollup >"$work/maps/fleet/fleet"
# shellcheck disable=SC2016
printf 'cat /proc/$p/%s\n%s -x "$p"\n' maps pmap >"$work/maps/fleet/a.sh"
printf 'p.%s()\n' memory_full_info memory_maps memory_footprint >"$work/maps/fleet/b.py"
printf 'run(["%s", "-x", pid])\nPath("/proc", pid, "%s")\n' pmap maps >"$work/maps/fleet/c.py"
printf 'ps -eo pid,%s,args\nps -o %s= -p 1\nps -eo pid,rss,args\n' pss uss >"$work/maps/fleet/d.sh"
printf 'read("/proc/1/%s")\n' smaps numa_maps pagemap >"$work/maps/src-tauri/fleet/src/scan.rs"
check "a memory map reader is found in any kind of program, by each name we know; ps asked for RSS is not one" "$(map_readers "$work/maps" | cut -d: -f1,2 | sort | paste -sd' ')" \
  "fleet/a.sh:1 fleet/a.sh:2 fleet/b.py:1 fleet/b.py:2 fleet/b.py:3 fleet/c.py:1 fleet/c.py:2 fleet/d.sh:1 fleet/d.sh:2 fleet/fleet:2 src-tauri/fleet/src/scan.rs:1 src-tauri/fleet/src/scan.rs:2 src-tauri/fleet/src/scan.rs:3"
check "no fleet program reads a process's memory map" "$(map_readers "$here/..")" ""
kernels() { local k; for k in "$@"; do kernel_loses_oom_victims "$k" && printf 'bug ' || printf 'ok '; done; }
check "the kernels that lose a dying job, and the ones before and after" \
  "$(kernels 6.18.58.1-microsoft-standard-WSL2 6.18.99 6.19.8 6.19.9 7.0.0-1024-azure 7.0.0 7.1.12 7.3.9 7.3.10-1 7.4.0 7.4 8.0.1)" \
  "ok ok ok bug bug bug bug bug ok ok ok ok "
check "7.4's release candidates: the fix came with the fifth" \
  "$(kernels 7.4.0-rc1 7.4.0-rc4-next 7.4.0-070400rc3-generic 7.4.0-0.rc3.20.fc45.x86_64 7.4.0-rc5 7.4.0-rc10 7.4.0-070400rc5-generic)" "bug bug bug bug ok ok ok "
check "a release it cannot read is not called broken" "$(kernels junk 7)" "ok ok "
# What the kernel said in a run that failed so (CI run 51661395357, cut to the lines and fields read).
cat >"$work/kills" <<'EOF'
[  665.857379] python3 invoked oom-killer: oom_score_adj=1000
[  665.857516] memory: usage 307200kB, limit 307200kB, failcnt 766
[  665.857690] [  pid  ]   uid  tgid total_vm      rss rss_anon rss_file rss_shmem pgtables_bytes swapents oom_score_adj name
[  665.857793] [ 116979]  1001 116979    33298    10757     8971     1786         0   303104    20453             0 python3
[  665.857801] [ 116989]  1001 116989    32915    30564    28960     1604         0   294912        0          1000 python3
[  665.857812] [ 116983]  1001 116983    33298    10759     8982     1777         0   303104    20442             0 python3
[  665.857818] [ 116988]  1001 116988    35476    30965    29342     1623         0   315392        0          1000 python3
[  665.857823] oom-kill:oom_memcg=/u/k353test116404_1.slice/k353test116404_1-workers.slice
[  665.857854] Memory cgroup out of memory: Killed process 116988 (python3) total-vm:141904kB, anon-rss:117368kB, file-rss:6492kB, shmem-rss:0kB, UID:1001 pgtables:308kB oom_score_adj:1000
[  666.508090] python3 invoked oom-killer: oom_score_adj=1000
[  666.508229] memory: usage 307200kB, limit 307200kB, failcnt 827
[  666.508405] [  pid  ]   uid  tgid total_vm      rss rss_anon rss_file rss_shmem pgtables_bytes swapents oom_score_adj name
[  666.508408] [ 116979]  1001 116979    33298    10757     8971     1786         0   303104    20453             0 python3
[  666.508414] [ 116989]  1001 116989    63647    60028    58424     1604         0   536576        0          1000 python3
[  666.508419] [ 116983]  1001 116983    33298    10721     8944     1777         0   303104    20480             0 python3
[  666.508423] oom-kill:oom_memcg=/u/k353test116404_1.slice/k353test116404_1-workers.slice
[  666.508444] Memory cgroup out of memory: Killed process 116989 (python3) total-vm:254588kB, anon-rss:233696kB, file-rss:6416kB, shmem-rss:0kB, UID:1001 pgtables:524kB oom_score_adj:1000
[  666.514739] python3 invoked oom-killer: oom_score_adj=0
[  666.514936] memory: usage 307200kB, limit 307200kB, failcnt 1065
[  666.515156] [  pid  ]   uid  tgid total_vm      rss rss_anon rss_file rss_shmem pgtables_bytes swapents oom_score_adj name
[  666.515161] [ 116979]  1001 116979    33298    10757     8971     1786         0   303104    20453             0 python3
[  666.515168] [ 116983]  1001 116983    33298    10721     8944     1777         0   303104    20480             0 python3
[  666.515174] oom-kill:oom_memcg=/u/k353test116404_1.slice/k353test116404_1-workers.slice
[  666.515205] Memory cgroup out of memory: Killed process 116979 (python3) total-vm:133192kB, anon-rss:35884kB, file-rss:7144kB, shmem-rss:0kB, UID:1001 pgtables:296kB oom_score_adj:0
[  666.515885] python3 invoked oom-killer: oom_score_adj=0
[  666.516060] memory: usage 307200kB, limit 307200kB, failcnt 1100
[  666.516272] [  pid  ]   uid  tgid total_vm      rss rss_anon rss_file rss_shmem pgtables_bytes swapents oom_score_adj name
[  666.516276] [ 116983]  1001 116983    33298    10721     8944     1777         0   303104    20480             0 python3
[  666.516282] oom-kill:oom_memcg=/u/k353test116404_1.slice/k353test116404_1-workers.slice
[  666.516304] Memory cgroup out of memory: Killed process 116983 (python3) total-vm:133192kB, anon-rss:35776kB, file-rss:7108kB, shmem-rss:0kB, UID:1001 pgtables:296kB oom_score_adj:0
EOF
lost() { kernel_lost_victim k353test116404_1.slice "${1:-2}" && echo bug || echo no; }
check "a real failed run reads as the kernel's bug" "$(lost <"$work/kills")" "bug"
check "not when a child had not been killed yet" "$(lost 3 <"$work/kills")" "no"
check "not when more ranked processes were killed than the children (a stand-in at 1000)" "$(lost 1 <"$work/kills")" "no"
check "not when the kills were in another slice" "$(sed 's/k353test116404_1/k353test9_1/g' "$work/kills" | lost)" "no"
check "not when no stand-in was killed" "$(sed '/python3 invoked oom-killer: oom_score_adj=0$/,$d' "$work/kills" | lost)" "no"
check "not with the ranks removed (every process at 0)" "$(sed -E 's/(oom_score_adj[:=])1000$/\10/; s/ 1000 python3$/ 0 python3/' "$work/kills" | lost)" "no"
check "not with the ranks swapped" "$(sed -E 's/adj:1000$/adj:x/; s/adj:0$/adj:1000/; s/adj:x$/adj:0/; s/ 1000 python3$/ x python3/; s/ 0 python3$/ 1000 python3/; s/ x python3$/ 0 python3/' "$work/kills" | lost)" "no"
check "not when the child's memory had been given back (the slice held what its processes did)" \
  "$(awk '/invoked/ { n++ } n > 2 { sub(/usage 307200kB/, "usage 95000kB") } 1' "$work/kills" | lost)" "no"
check "not when a ranked process was still there to take" \
  "$(awk '/invoked/ { n++ } { print } n > 2 && /total_vm/ { print "[  666.5] [ 116990]  1001 116990 100 100 100 0 0 1 0 1000 python3" }' "$work/kills" | lost)" "no"
fi

echo "live: two scopes in a capped slice"
kernel_log() { dmesg 2>/dev/null || sudo -n dmesg 2>/dev/null; }
# The kernel's log since KERNEL_AT, only the lines about memory kills.
kernel_kills() {
  kernel_log | awk -F'[][]' -v since="$kernel_at" '$2 + 0 > since + 0' |
    grep -E 'invoked oom-killer|memory: usage|swap: usage|oom-kill:|oom_reaper|Killed process|\] \[ *[0-9]+\]|total_vm'
}
# Why the live part cannot run here, or nothing.
live_blocked() {
  if [[ ${SLICE_LIVE:-1} == 0 ]]; then
    echo "SLICE_LIVE=0"
  elif ! command -v systemd-run >/dev/null || ! systemctl --user show-environment >/dev/null 2>&1; then
    echo "no systemd user manager"
  elif [[ -z ${XDG_RUNTIME_DIR:-} || ! -d $XDG_RUNTIME_DIR ]]; then
    echo "no XDG_RUNTIME_DIR for a runtime unit"
  elif ! command -v python3 >/dev/null; then
    echo "no python3"
  elif (( $(awk '/^MemAvailable:/ { printf "%d", $2 / 1024 }' /proc/meminfo) < live_margin + 1024 )); then
    echo "under $((live_margin + 1024)) MiB available"
  fi
}

# A pair of slices of this run's own (TOP and SUB), and its files, clean.
live_n=0
slices_up() {
  live_n=$((live_n + 1))
  rm -f -- "$work/standin"*.log "$work/scope"* "$work/stop" "$work/ready"*
  # Slice names without a dash of their own, so the pair nests only in each other.
  top=k353test${$}_${live_n}.slice sub=k353test${$}_${live_n}-workers.slice
  units="$sub $top"
  mkdir -p -- "$XDG_RUNTIME_DIR/systemd/user"
  # The workers' cap is tight on purpose: 2 stand-ins of 110M fill most of it.
  fleet_slice_unit "fleet test #353" 360 >"$XDG_RUNTIME_DIR/systemd/user/$top"
  fleet_slice_unit "fleet test #353 workers" 300 >"$XDG_RUNTIME_DIR/systemd/user/$sub"
  systemctl --user daemon-reload
  kernel_at=$(kernel_log | tail -1 | awk -F'[][]' '{ print $2 }')
}
slices_down() {
  local s
  for s in $units; do systemctl --user stop "$s" 2>/dev/null || :; done
  for s in $units; do rm -f -- "${XDG_RUNTIME_DIR:?}/systemd/user/${s:?}"; done
  systemctl --user daemon-reload 2>/dev/null || :
  units=""
}
# Starts stand-in I (python3 ARGS...) the way launch.sh starts a worker, and adds its pid to PIDS.
# Each scope's own cap (400M) is above what one scope can hold (110M + 250M),
# so only the slice's cap can kill: with it removed, the children finish.
# Started from a shell at rank 1000, as a tmux server started from a ranked shell would start them.
# Each scope may swap a fifth of its cap, the shipped ratio (MEM_SWAP 1G to MEM_MAX 5G):
# the slice's cap still kills before the deadline rather than swapping on.
standin() { # I ARGS...
  local i=$1 cmd; shift
  cmd="systemd-run --user --scope --quiet --collect --unit=k353test$$-$live_n-$i $(FLEET_SLICE=$top FLEET_WORKER_SLICE=$sub fleet_slice_opts worker) -p MemoryMax=400M -p MemorySwapMax=80M $(fleet_oom_floor)env $(fleet_oom_env)python3 $*"
  bash -c "echo 1000 >/proc/self/oom_score_adj; exec $cmd" >"$work/scope$i.out" 2>&1 &
  pids+=($!)
}
# Asks both stand-ins to end and gives them 10 s to say so; a scope still running then (a
# throttled one stalls rather than dies) is stopped, so the wait ends.
standins_down() {
  local i
  : >"$work/stop"
  for (( i = 0; i < 100; i++ )); do
    kill -0 "${pids[0]}" 2>/dev/null || kill -0 "${pids[1]}" 2>/dev/null || break
    sleep 0.1
  done
  for i in 1 2; do systemctl --user stop "k353test$$-$live_n-$i.scope" 2>/dev/null; done
  for i in "${pids[@]}"; do wait "$i" 2>/dev/null; done
}
# A field of the workers' slice's memory.events (or .local, which counts only the slice's own
# limit and OOM, not a scope's below it; memory.events counts kills anywhere in the slice).
# Never the root's, which an empty ControlGroup would name.
slice_event() { # FILE FIELD
  [[ $cg == */${top}/${sub} ]] && awk -v f="$2" '$1 == f { print $2 }' "/sys/fs/cgroup$cg/$1" 2>/dev/null
}
said() { sed 's/^ready .*/ready/' "$work/standin$1.log" 2>/dev/null | paste -sd' '; } # I

# Two children that grow past the cap: the kernel kills them, never a stand-in.
# Returns 3, with nothing judged, when the kernel's own bug spoiled the run: never when a
# stand-in ran at another rank than 0, which is a fault of ours.
live() {
  local fail_before=$fail i pids=() low=999999 a end alive=1 cg
  slices_up
  check "the slices load with the caps their units hold" \
    "$(systemctl --user show -p MemoryMax --value "$sub" "$top" | grep . | paste -sd' ')" "314572800 377487360"
  # A barrier synchronizes the stand-ins so both reach ready before either child
  # starts allocating, keeping both alive at rank 0 while the cap kills
  # only a rank-1000 child.
  for i in 1 2; do
    standin "$i" "$work/standin.py $work/standin$i.log $work/hungry.py $work/stop $work/ready$i $work/ready$((3 - i))"
  done
  # WSL's available memory, sampled while they run. A stand-in that was killed says nothing more.
  end=$((SECONDS + 60))
  while (( SECONDS < end )); do
    a=$(awk '/^MemAvailable:/ { printf "%d", $2 / 1024 }' /proc/meminfo)
    (( a < low )) && low=$a
    alive=0
    for i in 1 2; do grep -q '^child' "$work/standin$i.log" 2>/dev/null || ! kill -0 "${pids[$((i - 1))]}" 2>/dev/null || alive=1; done
    (( alive )) || break
    sleep 0.2
  done
  standins_down
  cg=$(systemctl --user show -p ControlGroup --value "$sub")
  if (( kernel_bug )) && [[ "$(said 1) | $(said 2)" == "ready rank 0"*" | ready rank 0"* ]] &&
    kernel_kills | kernel_lost_victim "$top" 2; then
    slices_down
    return 3
  fi
  check "both children ended before the deadline (none stalled)" "$alive" "0"
  for i in 1 2; do
    check "stand-in $i ran in the workers' slice, inside the fleet's" "$(sed -n 's/^ready //p' "$work/standin$i.log" 2>/dev/null)" "${cg:-(no cgroup for $sub)}/k353test$$-$live_n-$i.scope"
  done
  check "the workers' slice hit its own cap (memory.events.local max)" "$(( $(slice_event memory.events.local max) + 0 > 0 ))" "1"
  check "and went OOM itself (memory.events.local oom)" "$(( $(slice_event memory.events.local oom) + 0 > 0 ))" "1"
  check "which killed in the slice (memory.events oom_kill)" "$(( $(slice_event memory.events oom_kill) + 0 > 0 ))" "1"
  for i in 1 2; do
    check "stand-in $i, at rank 0, lived to the end; the cap killed its child (SIGKILL: -9)" "$(said "$i")" "ready rank 0 child -9 lived"
  done
  check "WSL's MemAvailable stayed above the margin (lowest ${low} MiB)" "$(( low > live_margin ))" "1"
  # Which process the kernel ended, what every process held then and what asked for the memory.
  if (( fail > fail_before )); then
    echo "  the kernel's own account of this run:"
    kernel_kills | tail -60 | sed 's/^/    /'
  fi
  slices_down
  return 0
}

# The same end made slow on purpose (#471): the one child dies at the lowest priority on a
# busy processor, so its memory comes back slowly, while both stand-ins, most of them in
# swap, read their memory back and ask for a little more. An agent whose runaway command was
# just killed on a busy PC is in this place. The kernel must make the stand-ins wait.
# It fails too when something of ours holds the dying child's memory, as heavy.sh's sampler
# did. On a kernel with the bug the result is printed, not judged: no setting of ours decides it.
# Returns 3, with nothing judged, when no stand-in asked in time.
# Without swap the child reaches the cap before the stand-ins are ready to ask: no such case.
forced_blocked() {
  (( $(awk '/^SwapFree:/ { printf "%d", $2 / 1024 }' /proc/meminfo) < 256 )) && echo "under 256 MiB of swap free"
}
forced_runs=0 forced_lived=0 forced_waited=0
forced() {
  local fail_before=$fail pids=() busy end cg asked killed got want="ready rank 0 child -9 lived | ready rank 0 lived"
  slices_up
  python3 "$work/busy.py" "$work/readygrown" "$work/stop" &
  busy=$!
  standin 1 "$work/reader.py $work/standin1.log $work/stop $work/readygrown $work/ready1 $work/ready2 $work/slow.py $work/readygrown"
  standin 2 "$work/reader.py $work/standin2.log $work/stop $work/readygrown $work/ready2 $work/ready1"
  end=$((SECONDS + 60))
  while (( SECONDS < end )) && kill -0 "${pids[0]}" 2>/dev/null && ! grep -q '^child' "$work/standin1.log" 2>/dev/null; do sleep 0.1; done
  standins_down
  wait "$busy"
  cg=$(systemctl --user show -p ControlGroup --value "$sub")
  asked=$(slice_event memory.events.local oom) killed=$(slice_event memory.events oom_kill)
  got="$(said 1) | $(said 2)"
  forced_runs=$((forced_runs + 1))
  [[ $got == "$want" ]] && forced_lived=$((forced_lived + 1))
  # More calls for a kill than kills: a stand-in did ask while the child was still dying.
  # Without one the child was gone too soon (2 runs of 60) and the run shows nothing.
  if (( ${asked:-0} > ${killed:-0} )); then
    forced_waited=$((forced_waited + 1))
  elif (( ! kernel_bug )) && [[ $got == "$want" ]]; then
    slices_down
    return 3
  fi
  if (( kernel_bug )); then
    echo "  skip the slow end: not judged on this kernel: $got (asked for a kill ${asked:-?} times, ${killed:-?} killed)"
    kernel_kills | kernel_lost_victim "$top" 1 && echo "       the kernel lost sight of the dying child, its known bug"
  else
    check "a slow end: both stand-ins outlive the child the cap killed, asking for memory meanwhile (${asked:-?} times, ${killed:-?} killed)" \
      "$got" "$want"
    if (( fail > fail_before )); then
      echo "  the kernel's own account of this run:"
      kernel_kills | tail -60 | sed 's/^/    /'
    fi
  fi
  slices_down
  return 0
}

live_files() {
  # The stand-in: holds 110M (more than the child will at the cap), then starts the
  # hungry child through a shell, as claude's Bash tool does, and waits on it.
  cat >"$work/standin.py" <<'EOF'
import os, subprocess, sys, time
held = bytearray(110 << 20)
for i in range(0, len(held), 4096):
    held[i] = 1
cg = open("/proc/self/cgroup").read().strip().split("::", 1)[-1]
rank = open("/proc/self/oom_score_adj").read()
open(sys.argv[1], "w").write(f"ready {cg}\nrank {rank}")
open(sys.argv[4], "w").close()
for _ in range(600):
    if os.path.exists(sys.argv[5]):
        break
    time.sleep(0.05)
rc = subprocess.call(["/bin/bash", "-c", "exec python3 " + " ".join([sys.argv[2], sys.argv[4] + ".child", sys.argv[5] + ".child"])])
open(sys.argv[1], "a").write(f"child {rc}\n")
# A claude outlives its tool call: stay until the test says stop (at most a minute).
for _ in range(600):
    if os.path.exists(sys.argv[3]):
        break
    time.sleep(0.1)
open(sys.argv[1], "a").write("lived\n")
EOF
  # The child grows by 10M up to 250M, then stops on its own: with no cap at all
  # (the slice flag removed) the test still never holds more than about 720M.
  cat >"$work/hungry.py" <<'EOF'
import os, sys, time
open(sys.argv[1], "w").close()
for _ in range(600):
    if os.path.exists(sys.argv[2]):
        break
    time.sleep(0.01)
blocks = []
for _ in range(25):
    b = bytearray(10 << 20)
    for i in range(0, len(b), 4096):
        b[i] = 1
    blocks.append(b)
    time.sleep(0.05)
EOF
  # The forced case's stand-in: holds 90M, sits idle while the child's growth pushes it to
  # swap, then (GROWN exists) takes 40M more and reads all of it over and over, the child's
  # last moment included. It keeps off the child's processor. A child killed before it had
  # grown (7 runs of 12 on GitHub, when it held 230M) is told at once: that run shows nothing.
  cat >"$work/reader.py" <<'EOF'
import os, subprocess, sys, time
log, stop, grown, mine, other = sys.argv[1:6]
def use(held):
    for i in range(0, len(held), 4096):
        held[i] = 1
held = bytearray(90 << 20)
use(held)
open(log, "w").write("ready\nrank " + open("/proc/self/oom_score_adj").read())
open(mine, "w").close()
until = time.monotonic() + 60
while not os.path.exists(other) and time.monotonic() < until:
    time.sleep(0.01)
child = subprocess.Popen(["/bin/bash", "-c", "exec python3 " + " ".join(sys.argv[6:])]) if sys.argv[6:] else None
cpus = os.sched_getaffinity(0)
os.sched_setaffinity(0, cpus - {max(cpus)} or cpus)
while not os.path.exists(grown) and not os.path.exists(stop) and time.monotonic() < until:
    if child and child.poll() is not None:
        break
    time.sleep(0.01)
more = bytearray(40 << 20)
while not os.path.exists(stop) and time.monotonic() < until:
    use(more)
    use(held)
    if child and child.poll() is not None:
        open(log, "a").write(f"child {child.returncode}\n")
        child = None
open(log, "a").write("lived\n")
EOF
  # Its child: holds 210M, which leaves the slice no room for 80M more, in memory or in the
  # scopes' swap; then waits, on the processor busy.py fills, to be killed. SCHED_IDLE gives
  # it about 3 parts in 1,000 of that. The kernel's own reaper takes the memory after 2 s.
  cat >"$work/slow.py" <<'EOF'
import os, sys, time
os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
held = bytearray(210 << 20)
for i in range(0, len(held), 4096):
    held[i] = 1
os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))
open(sys.argv[1], "w").close()
time.sleep(60)
EOF
  # Fills the child's processor from GROWN for 4 s at most, outside the slices.
  cat >"$work/busy.py" <<'EOF'
import os, sys, time
os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
until = time.monotonic() + 60
while not os.path.exists(sys.argv[1]) and not os.path.exists(sys.argv[2]) and time.monotonic() < until:
    time.sleep(0.005)
until = min(until, time.monotonic() + 4)
while not os.path.exists(sys.argv[2]) and time.monotonic() < until:
    pass
EOF
}

repeat=${SLICE_LIVE_REPEAT:-1}
if [[ ! "$repeat" =~ ^[1-9][0-9]*$ ]]; then
  echo "SLICE_LIVE_REPEAT must be a positive integer, got '$repeat'" >&2
  exit 2
fi
live_runs=0 live_passed_runs=0 live_spoiled=0 kernel_bug=0
kernel_loses_oom_victims && kernel_bug=1
if why=$(live_blocked) && [[ -n $why ]]; then
  echo "  skip the live part: $why"
  echo "live runs: skipped"
else
  live_files
  (( kernel_bug )) && echo "  this kernel ($(uname -r)) can kill an agent beside a dying job (#471); a run it spoils so is run again"
  for (( r = 1; r <= repeat; r++ )); do
    (( repeat > 1 )) && echo "  run $r/$repeat:"
    fail_before=$fail rc=3
    for (( try = 1; try <= 4 && rc == 3; try++ )); do
      live; rc=$?
      (( rc == 3 )) && live_spoiled=$((live_spoiled + 1)) &&
        echo "       spoiled by the kernel's bug: it killed a stand-in while the dead child's memory was still counted"
    done
    (( rc == 3 )) && check "a run the kernel's bug did not spoil, in 4 tries" "none" "one"
    live_runs=$((live_runs + 1))
    (( fail == fail_before )) && live_passed_runs=$((live_passed_runs + 1))
    why=$(forced_blocked)
    [[ -n $why ]] && { echo "  a slow end: skipped ($why)"; continue; }
    rc=3
    for (( try = 1; try <= 4 && rc == 3; try++ )); do forced; rc=$?; done
    (( rc == 3 )) && check "a slow end: a stand-in asks for memory while the child is dying, in 4 tries" "none" "one"
  done
  if (( repeat > 1 || ${SLICE_LIVE_ONLY:-0} == 1 )); then
    echo "live runs: $live_passed_runs/$live_runs passed, $live_spoiled more spoiled by the kernel's bug"
    echo "slow-end runs: both stand-ins lived in $forced_lived/$forced_runs; one asked for memory meanwhile in $forced_waited"
  fi
fi

echo
echo "pass=$pass fail=$fail"
(( fail == 0 ))
