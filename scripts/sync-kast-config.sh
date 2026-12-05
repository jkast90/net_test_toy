#!/bin/bash
# Re-copies the check machinery this repo takes from kast-config into
# .github/, from a local kast-config checkout (at the release tag you want):
#
#   scripts/sync-kast-config.sh ~/src/kast-config
#
# This repo is public, so it contains its dependencies instead of installing
# the private @jkast90/kast-config package: check-lib.sh (the `area` machinery
# behind check.sh), format-staged and the pre-commit hook are copied, each
# with a two-line header, and the version goes in .github/kast-config/VERSION.
set -euo pipefail

src=${1:-}
[ -n "$src" ] && [ -d "$src/sh" ] || {
  echo "usage: $0 PATH_TO_KAST_CONFIG_CHECKOUT" >&2
  exit 1
}
cd "$(dirname "$0")/.."

tag=$(git -C "$src" describe --tags --exact-match 2>/dev/null) || {
  echo "$src is not at a release tag (git -C $src checkout vX.Y.Z)" >&2
  exit 1
}

# copy_file FROM TO: header after the shebang (or first line for a sourced lib).
copy_file() {
  local from=$1 to=$2 first
  first=$(head -1 "$src/$from")
  {
    case "$first" in
      '#!'*) echo "$first" ;;
    esac
    echo "# Copied from kast-config $tag ($from)."
    echo "# Update with scripts/sync-kast-config.sh; do not edit here."
    case "$first" in
      '#!'*) tail -n +2 "$src/$from" ;;
      *) cat "$src/$from" ;;
    esac
  } >"$to"
}

mkdir -p .github/kast-config .github/hooks
copy_file sh/check-lib.sh .github/kast-config/check-lib.sh
copy_file sh/format-staged .github/kast-config/format-staged
copy_file hooks/pre-commit .github/hooks/pre-commit
chmod +x .github/kast-config/format-staged .github/hooks/pre-commit
echo "${tag#v}" >.github/kast-config/VERSION
echo "Copied from kast-config $tag."
