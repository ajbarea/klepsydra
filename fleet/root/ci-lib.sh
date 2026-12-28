# shellcheck shell=bash
# ci-lib.sh: what ci-root.sh makes of the installer's output when it fails. test_root.py tests it.
said() { # OUT: on one line, the installer's own FAILED lines, with curl's for a download; else its last line
  local lines='^FAILED: '
  ! grep -q '^FAILED: could not download ' "$1" || lines='^(FAILED|curl): '
  { grep -E "$lines" "$1" || grep . "$1" | tail -1; } | awk '!seen[$0]++ { printf "%s%s", sep, $0; sep = " " } END { print "" }'
}
# shellcheck disable=SC2034 # ci-root.sh reads them
lost() { # OUT URL: sets FILE FROM STATUS to what GitHub did not serve (000: no answer); fails when it failed for another reason
  local text
  STATUS=000
  if text=$(grep -m 1 '^FAILED: could not download ' "$1"); then # bootstrap.sh's own download
    FILE=${text#FAILED: could not download } FROM=""
    FILE=${FILE%%. *}
    [[ $(grep '^curl: HTTP ' "$1" | tail -1) =~ ^curl:\ HTTP\ ([0-9]{3})\ from\ (.+)$ ]] || return 1
    STATUS=${BASH_REMATCH[1]} FROM=${BASH_REMATCH[2]}
  # The two "expected" lines: GitHub answered git's first request, then not a later one.
  elif text=$(grep -m 1 -E "^(FAILED: git [a-z-]+ failed: )?fatal: (unable to access|could not fetch|expected (flush after ref listing|'packfile'))|^FAILED: GitHub gave no answer" "$1"); then
    FILE="main's commits" FROM=https://github.com/ajbarea/klepsydra
    [[ ! $text =~ returned\ error:\ ([0-9]{3}) ]] || STATUS=${BASH_REMATCH[1]}
  elif text=$(grep . "$1" | tail -1) && [[ $text =~ ^curl:\ \([0-9]+\) ]]; then # the paste's download of bootstrap.sh
    [[ $text != "curl: (63)"* ]] || return 1 # it came, and was too large
    FILE=bootstrap.sh FROM=$2
    [[ ! $text =~ returned\ error:\ ([0-9]{3}) ]] || STATUS=${BASH_REMATCH[1]}
  else
    return 1
  fi
  [[ $STATUS == 000 || $STATUS == [45]* ]]
}
github_down() { # STATUS..: whether GitHub itself answered each time, and each time with a fault of its own
  (($#)) || return 1
  local s
  for s; do [[ $s == 5[0-9][0-9] ]] || return 1; done
}
# shellcheck disable=SC2154 # TRY sets log
tries() { # URL TRY: runs TRY, which leaves what it said in the file $log, until GitHub has served it all, three times at most
  # Fails with 1 when something else is wrong, with 3 when GitHub was down each time; WHAT then says so.
  local url=$1 try=$2 wait rc
  local statuses=()
  # GitHub's advice is to wait at least a minute, then longer each time, then give up
  # (docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api).
  for wait in 60 120 0; do
    rc=0
    "$try" || rc=$?
    ((rc)) || return 0
    lost "$log" "$url" || { WHAT="the paste of $url failed (exit $rc): $(said "$log")"; return 1; }
    statuses+=("$STATUS")
    WHAT="GitHub did not serve $FILE: HTTP $STATUS$([[ $STATUS != 000 ]] || echo " (no answer)") from $FROM"
    echo "try ${#statuses[@]}: $WHAT"
    ((!wait)) || sleep "$wait"
  done
  WHAT+=", at the last of ${#statuses[@]} tries (HTTP ${statuses[*]})"
  github_down "${statuses[@]}" || { WHAT+=". It said: $(said "$log")"; return 1; }
  # The fault is GitHub's own, so it holds up no pull request, but it never passes unseen.
  WHAT+=". Run this job again when githubstatus.com is clear. It said: $(said "$log")"
  return 3
}
