#!/bin/bash
# Brings the lab host's clone up to date, or says it has to be replaced.
#
#   lab-repo-sync.sh URL DIR
#
# Prints "updated" or "current" and exits 0 when DIR is a clone of URL whose history is part of origin/main
# (fast-forwarded when behind). Exits 3 and prints "replace" when DIR is missing, is not a clone, has another origin
# or has diverged from origin/main; the caller then clones fresh and moves the old directory aside.
# Used by ansible/lab-host.yml (ansible-lint wants the git module for inline git commands).
set -euo pipefail

url=${1:?usage: lab-repo-sync.sh URL DIR}
dir=${2:?usage: lab-repo-sync.sh URL DIR}

replace() {
  echo replace
  exit 3
}

[ -d "$dir/.git" ] || replace
[ "$(git -C "$dir" remote get-url origin 2>/dev/null || true)" = "$url" ] || replace
git -C "$dir" fetch --quiet origin main
git -C "$dir" merge-base --is-ancestor HEAD origin/main || replace

before=$(git -C "$dir" rev-parse HEAD)
git -C "$dir" merge --quiet --ff-only origin/main
if [ "$before" = "$(git -C "$dir" rev-parse HEAD)" ]; then echo current; else echo updated; fi
