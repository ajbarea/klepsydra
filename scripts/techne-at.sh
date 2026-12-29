# shellcheck shell=bash
# scripts/techne-at.sh, sourced: `techne_at COMMIT DIR` puts ajbarea/techne at COMMIT into DIR, a
# new folder. For checks that run techne's own scripts: each names the commit it was tested with.
techne_at() ( # a subshell: what it unsets stays set for the caller
  # git sets GIT_DIR for what an alias or `git rebase --exec` starts: the checkout below would then
  # land in that repo.
  own=$(git rev-parse --local-env-vars) || return
  mapfile -t own <<<"$own"
  unset "${own[@]}"
  fetch() { git -C "$2" fetch -q --depth 1 -- "${TECHNE_URL:-https://github.com/ajbarea/techne}" "$1"; }
  git init -q "$2" || return
  fetch "$@" || { sleep 10; fetch "$@"; } || { sleep 30; fetch "$@"; } || return
  git -C "$2" checkout -q --detach FETCH_HEAD
)
