#!/usr/bin/env bash
# Files on NTFS rewritten from WSL by the real writers, read by the native
# Windows build: the fleet hook's session file, the statusline's account
# reading, and a list written in place as an editor would. Each second text has
# the first one's length and is given its write time too, so only the change
# time or the file's id can tell them apart. Everything is in a scratch folder.
# usage: wslrewrite.sh <stage-name>   (a stage scripts/build-windows.sh --check has mirrored)
set -uo pipefail
name=${1:?stage name}
[[ $name =~ ^klepsydra-build-[A-Za-z0-9._]+$ ]] || { echo "bad stage: $name" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
# In a box from the start: isolate would start the script again in one, after the build and the reader.
[[ -f ${TEST_BOX:-/nowhere}/.test-box ]] || exec python3 -I "$repo/fleet/tests/box.py" --sigpipe=default bash "$here/${0##*/}" "$@"
# The Windows side first: isolate gives the rest another user and its own PATH.
# shellcheck disable=SC2016  # PowerShell source: $env: must reach pwsh unexpanded.
tools='$env:Path = "$env:USERPROFILE\.cargo\bin;" + $env:Path'
timeout 600 powershell.exe -NoProfile -Command "$tools; cd 'C:\Users\\$USER\\$name\src-tauri'; cargo build -q --release -p klepsydra-fleet --example rewritten; exit \$LASTEXITCODE" </dev/null || exit 1
exe=/mnt/c/Users/$USER/$name/src-tauri/target/release/examples/rewritten.exe
dir=$(mktemp -d "/mnt/c/Users/$USER/klepsydra-perf/wsl-rewrite.XXXXXX") || exit 2
windir=$(wslpath -w "$dir")
coproc READER { timeout 120 "$exe" "$windir"; }
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}" "${dir:?}"' EXIT
# shellcheck source=fleet/tests/isolate.sh
. "$repo/fleet/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
mkdir -p "$work/team"
printf '{"oauthAccount":{"accountUuid":"uuid-team","organizationType":"claude_team","organizationName":"Sample"}}\n' >"$work/team/.claude.json"

look() { # sets seen
  echo >&"${READER[1]}"
  IFS= read -r -t 20 seen <&"${READER[0]}" || { echo "the reader did not answer: $exe" >&2; exit 1; }
  seen=${seen%$'\r'}
}
part() { [[ $seen =~ (^|\ )$1=([^ ]*) ]] && printf '%s' "${BASH_REMATCH[2]}"; }

sid=11111111-2222-4333-8444-555555555555
common=(KLEPSYDRA_DIR="$dir" KLEPSYDRA_NOW=1788990000 TMUX= TMUX_PANE= WSL_DISTRO_NAME=)
write_session() { # TEXT
  jq -c --arg s "$sid" --arg p "$1" '.session_id = $s | .prompt = $p' "$repo/hooks/fixtures/user-prompt.json" |
    env "${common[@]}" KLEPSYDRA_PROC="$work/proc" KLEPSYDRA_PID=600 CLAUDE_CONFIG_DIR="$work/none" \
      bash "$repo/hooks/klepsydra-fleet.sh"
}
write_gauge() { # PERCENT
  jq -c --argjson p "$1" '.rate_limits.five_hour.used_percentage = $p' "$repo/statusline/fixtures/full.json" |
    env "${common[@]}" CLAUDE_CONFIG_DIR="$work/team" bash "$repo/statusline/klepsydra-statusline.sh" >/dev/null
}
write_list() { printf '%s\n' "$1" >"$dir/list.md"; } # in place
held() { exec 9<>"$dir/list.md" && printf '%s\n' "$1" >&9; } # and left open
file_of() {
  case $1 in
    session) echo "$dir/fleet/$sid.json" ;;
    gauge) echo "$dir/accounts/uuid-team/abc-123.json" ;;
    list) echo "$dir/list.md" ;;
  esac
}
bad=0
say() { # WHAT GOT WANT
  local v=ok
  [[ $2 == "$3" ]] || { v=FAIL; bad=1; }
  printf '%-4s %s: read %s\n' "$v" "$1" "$2"
}
size_time() { stat -c '%s bytes, written %y' "$1"; }

write_session aaaa; write_gauge 41; write_list aaaa
for k in session gauge list; do touch -d '2026-12-01 12:00:00' "$(file_of "$k")" || exit 1; done
look
sleep 3 # still for longer than the 2 s in which a file is read at every look
look; look; kept=$(part opened)
look; say "nothing changed, files opened since the last look" "$([[ $(part opened) == "$kept" ]] && echo none || echo some)" none
for k in session gauge list; do
  f=$(file_of "$k") first=aaaa second=bbbb
  [[ $k == gauge ]] && first=41 second=42
  say "$k, first text" "$(part "$k")" "$first"
  was=$(size_time "$f")
  "write_$k" "$second"
  touch -d '2026-12-01 12:00:00' "$f"
  say "$k, length and write time as before" "$(size_time "$f")" "$was"
  look; say "$k, second text at the next look" "$(part "$k")" "$second"
done
# Twice within one second, untouched otherwise: tried until both fall in one.
for _ in {1..20}; do
  while (( 10#$(date +%N) > 200000000 )); do sleep 0.02; done
  write_gauge 43; one=$(stat -c '%s %Y' "$(file_of gauge)"); look; mid=$(part gauge)
  write_gauge 44; two=$(stat -c '%s %Y' "$(file_of gauge)"); look
  [[ $one == "$two" ]] && break
done
say "gauge, two writes of one length in one second" "$([[ $one == "$two" ]] && echo yes || echo no)" yes
say "gauge, the first of them, then the second" "$mid $(part gauge)" "43 44"
sleep 3; look
held cccc
look; echo "     list, written in place and still held open: read $(part list)"
exec 9>&-
look; say "list, once its writer closed" "$(part list)" cccc
exit "$bad"
