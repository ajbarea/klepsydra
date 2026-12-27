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
  elif text=$(grep -m 1 -E "^(FAILED: git [a-z-]+ failed: )?fatal: (unable to access|could not fetch)|^FAILED: GitHub gave no answer" "$1"); then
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
