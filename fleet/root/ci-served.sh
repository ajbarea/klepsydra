# shellcheck shell=bash
# ci-served.sh: ci-root.sh's checkout cases name it as BASH_ENV, so each bash of the paste reads it
# first. The paste and bootstrap.sh then run as they are, but what they download comes from $SERVED:
# files/ holds the tested commit as GitHub serves it, main.git the same files as main's one commit.
# bash looks for a function before a program, also under a full path. It only defines functions.
/usr/bin/curl() { # .. -o FILE .. URL: only this repo's own address is there, the rest is not found
  local url=${!#}
  while (($#)) && [[ $1 != -o ]]; do shift; done
  cp -- "$SERVED/files/${url#https://raw.githubusercontent.com/ajbarea/klepsydra/}" "$2"
}
curl() { /usr/bin/curl "$@"; }
/usr/local/sbin/fleet-guard-update() { # the installed file, with its own mode, reading main.git
  local real=/usr/local/sbin/fleet-guard-update copy=$SERVED/fleet-guard-update
  sed -e "s|^REPO = .*|REPO = \"file://$SERVED/main.git\"|" -e 's|^ALLOW = .*|ALLOW = "file"|' -- "$real" >"$copy" &&
    chmod --reference="$real" -- "$copy" &&
    "$copy" "$@"
}
