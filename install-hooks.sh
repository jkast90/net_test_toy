#!/bin/bash
# Points git at the tracked hooks in .github/hooks, so a hook change is a
# normal commit and every clone runs the same ones.
set -e
cd "$(dirname "$0")"

[ -d .git ] || { echo "Not a git repository."; exit 1; }

git config core.hooksPath .github/hooks
rm -f .git/hooks/pre-commit
echo "Git hooks now come from .github/hooks."
