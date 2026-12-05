#!/usr/bin/env bash
# Re-copy the family's frontend presets from a local kast-config checkout.
#
#   scripts/sync-kast-config.sh /path/to/kast-config
#
# This repo is public and cannot install the private @jkast90/kast-config, so
# the presets it uses live in ui/kast-config/ as copies. Each carries a
# two-line header naming the version and path it came from. Check out the
# release tag you want in the kast-config clone first (git checkout v0.12.1);
# the version written to ui/kast-config/VERSION is that checkout's package.json.
# After a sync, run `npm install` (the presets' packages are devDependencies
# here, kept in step with kast-config's `dependencies`) and `npm run check`.
set -euo pipefail

src="${1:?usage: scripts/sync-kast-config.sh /path/to/kast-config}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dest="$here/kast-config"

[ -f "$src/package.json" ] && [ -f "$src/eslint/index.js" ] || {
  echo "error: $src is not a kast-config checkout" >&2
  exit 1
}

version="$(node -p "require('$src/package.json').version")"
tag="v$version"

# source path in kast-config -> path under ui/kast-config
files=(
  "eslint/index.js:eslint.js"
  "eslint/index.d.ts:eslint.d.ts"
  "tsconfig/base.json:tsconfig/base.json"
  "tsconfig/react.json:tsconfig/react.json"
  "tsconfig/e2e.json:tsconfig/e2e.json"
  "vitest/index.js:vitest.js"
  "vitest/index.d.ts:vitest.d.ts"
)

rm -rf "$dest"
mkdir -p "$dest/tsconfig"
for pair in "${files[@]}"; do
  from="${pair%%:*}"
  to="${pair#*:}"
  {
    echo "// copied from kast-config $tag: $from"
    echo "// update with scripts/sync-kast-config.sh"
    cat "$src/$from"
  } >"$dest/$to"
done
# prettier takes a config as JSON only without comments, so the module form carries the two-line header.
{
  echo "// copied from kast-config $tag: prettier/index.json"
  echo "// update with scripts/sync-kast-config.sh"
  echo "export default $(cat "$src/prettier/index.json");"
} >"$dest/prettier.js"
printf '%s\n' "$tag" >"$dest/VERSION"
echo "copied $((${#files[@]} + 1)) files from kast-config $tag into ${dest#"$here"/}"
