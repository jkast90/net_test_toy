# Copied from kast-config v0.12.1 (sh/check-lib.sh).
# Update with scripts/sync-kast-config.sh; do not edit here.
# shellcheck shell=bash
# The check.sh library: a repo's checks by area, and which staged paths each
# area covers, declared once. Sourced by the repo's check.sh:
#
#   source .github/kast-config/check-lib.sh
#   area ui '^ui/'
#   area api '^api/'
#   area e2e            # no pattern: never run by the pre-commit hook
#   check_ui() { node_checks ui; }
#   check_api() { cargo_checks api; }
#   check_e2e() { ...; }
#   run_checks "$@"
#
# ./check.sh runs every area, ./check.sh ui api runs those, and
# ./check.sh --staged runs the areas whose pattern matches a staged path
# (what the pre-commit hook calls). Each area runs check_<area>, with any
# `-` in the name as `_`. Written for bash 3.2, macOS's /bin/bash.

_kc_areas=()
_kc_patterns=()

# area NAME [ERE]: registers an area, in run order. The pattern is matched
# against repo-relative staged paths.
area() {
  _kc_areas+=("$1")
  _kc_patterns+=("${2:-}")
}

# A missing tool is a skip locally and a failure in CI.
skip() {
  if [ -n "${CI:-}" ]; then
    echo "$1" >&2
    exit 1
  fi
  echo "  skipped: $1"
  return 1
}

# need COMMAND [HINT]: true when COMMAND is installed, else skip.
need() {
  command -v "$1" >/dev/null && return 0
  skip "$1 not installed${2:+ ($2)}"
}

# need_dir DIR HINT: true when DIR exists, else skip.
need_dir() {
  [ -d "$1" ] && return 0
  skip "$1 missing ($2)"
}

# in_dir DIR COMMAND...: runs COMMAND in DIR, in a subshell.
in_dir() {
  local dir=$1
  shift
  (cd "$dir" && "$@")
}

# check_lint_script DIR: fails unless DIR/package.json's lint script passes
# --max-warnings 0 (or =0) to every eslint it runs. A warning is a failure.
check_lint_script() {
  # shellcheck disable=SC2016 # the ${} are the script's own template literals
  node -e '
    const { readFileSync } = require("node:fs");
    const { basename, join } = require("node:path");
    const file = join(process.argv[1], "package.json");
    const lint = JSON.parse(readFileSync(file, "utf8")).scripts?.lint;
    const fail = (why) => {
      console.error(`${file}: ${why}. Lint fails on any warning: pass --max-warnings 0 to every eslint.`);
      process.exit(1);
    };
    if (!lint) fail("no lint script");
    const runs = lint.split(/&&|\|\||[;|&]/).map((c) => c.trim().split(/\s+/));
    const eslints = runs.map((words) => words.slice(words.findIndex((w) => basename(w) === "eslint")))
      .filter((words) => basename(words[0]) === "eslint");
    if (!eslints.length) fail(`the lint script runs no eslint: ${lint}`);
    const strict = (words) => words.some((w, i) => w === "--max-warnings=0" || (w === "--max-warnings" && words[i + 1] === "0"));
    const loose = eslints.filter((words) => !strict(words));
    if (loose.length) fail(`lint runs ${loose.map((w) => w.join(" ")).map((c) => `"${c}"`).join(", ")} without --max-warnings 0`);
  ' "$1"
}

# check_suppressions [--strict-tsconfig] DIR: fails on each suppression in
# DIR's tracked JS/TS source, as file:line: an eslint-disable, a /* eslint */
# comment turning a rule off or to a warning, or a /* global */ comment
# without `-- reason`; any @ts-ignore or @ts-nocheck; an @ts-expect-error
# without a reason. --strict-tsconfig also needs every tsconfig*.json in DIR, and those
# they reference, to resolve (tsc --showConfig) to strict with noImplicitAny.
check_suppressions() {
  local strict=
  if [ "$1" = --strict-tsconfig ]; then
    strict=1
    shift
  fi
  node - "$1" "$strict" <<'JS'
const { execFileSync } = require("node:child_process");
const { existsSync, readdirSync, readFileSync, statSync } = require("node:fs");
const { dirname, join, relative, resolve } = require("node:path");

const [dir, strict] = process.argv.slice(2);
const SOURCE = /\.(?:[cm]?[jt]sx?)$/;
const SKIP = new Set([
  "node_modules", "dist", "dist-e2e", ".e2e-dist", "build", "coverage", "deps", "playwright-report",
  "test-results", ".expo", "web-build", "generated", "__generated__",
]);
const COMMENT = String.raw`(?:\/\/|\/\*)\s*`;
const DISABLE = new RegExp(`${COMMENT}eslint-disable(?:-next-line|-line)?(?![\\w-])(.*)$`);
// Inline config, which eslint reads only from block comments: a rule turned
// off or down to a warning, and a declared global that silences no-undef.
const INLINE = /\/\*\s*eslint\s+(.*?)(?:\*\/|$)/;
const LOOSE = new Set(["off", "warn", "0", "1"]);
// Each top-level `rule: severity` or `rule: [severity, ...]` entry's severity.
const severities = (rules) => {
  const entries = [];
  let depth = 0, start = 0;
  for (let i = 0; i <= rules.length; i++) {
    const c = rules[i];
    if (c === "[" || c === "{") depth++;
    else if (c === "]" || c === "}") depth--;
    else if ((c === "," && depth === 0) || c === undefined) {
      entries.push(rules.slice(start, i));
      start = i + 1;
    }
  }
  return entries.map((e) => e.slice(e.indexOf(":") + 1).trim().replace(/^\[\s*/, "").split(/[\s,\]]/)[0].replace(/["']/g, ""));
};
const GLOBAL = /\/\*\s*globals?\s+(.*?)(?:\*\/|$)/;
const TS_ALWAYS = new RegExp(`${COMMENT}@ts-(ignore|nocheck)(?![\\w-])`);
const TS_EXPECT = new RegExp(`${COMMENT}@ts-expect-error(?![\\w-])(.*)$`);
const rest = (text) => text.replace(/\*\/.*$/, "").trim();

// A hook in a git worktree sets GIT_DIR, which would make git -C take dir
// for the top level.
const env = { ...process.env };
for (const name of ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"]) delete env[name];
const files = execFileSync("git", ["-C", dir, "ls-files", "-z", "--", "."], { encoding: "utf8", env })
  .split("\0")
  .filter((f) => SOURCE.test(f) && !f.split("/").some((part) => SKIP.has(part)) && !f.endsWith(".min.js"));

const problems = [];
for (const file of files) {
  const path = join(dir, file);
  if (!existsSync(path)) continue;
  readFileSync(path, "utf8").split("\n").forEach((line, i) => {
    const at = `${file}:${i + 1}`;
    const disable = DISABLE.exec(line);
    if (disable && !/--\s*\S/.test(rest(disable[1]))) problems.push(`${at}: eslint-disable without "-- reason"`);
    const inline = INLINE.exec(line);
    if (inline) {
      const [rules, reason = ""] = inline[1].split(/--(.*)/);
      if (severities(rules).some((sev) => LOOSE.has(sev)) && !reason.trim()) {
        problems.push(`${at}: an eslint comment turning a rule off or to a warning without "-- reason"`);
      }
    }
    const global = GLOBAL.exec(line);
    if (global && !/--\s*\S/.test(global[1])) problems.push(`${at}: a global comment without "-- reason"`);
    const always = TS_ALWAYS.exec(line);
    if (always) problems.push(`${at}: @ts-${always[1]}`);
    const expect = TS_EXPECT.exec(line);
    if (expect && !rest(expect[1]).replace(/^[:\-\s]+/, "")) problems.push(`${at}: @ts-expect-error without a reason`);
  });
}

if (strict) {
  let tsc;
  try {
    tsc = require.resolve("typescript/bin/tsc", { paths: [resolve(dir)] });
  } catch {
    problems.push(`${dir}: --strict-tsconfig needs typescript installed`);
  }
  const queue = readdirSync(dir).filter((f) => /^tsconfig.*\.json$/.test(f)).map((f) => resolve(dir, f));
  if (!queue.length) problems.push(`${dir}: --strict-tsconfig found no tsconfig*.json`);
  const seen = new Set();
  while (tsc && queue.length) {
    const config = queue.shift();
    if (seen.has(config)) continue;
    seen.add(config);
    const name = relative(dir, config);
    let shown;
    try {
      shown = JSON.parse(execFileSync(process.execPath, [tsc, "--showConfig", "-p", config], { encoding: "utf8", stdio: "pipe" }));
    } catch (e) {
      problems.push(`${name}: tsc --showConfig failed: ${(e.stdout || e.message).trim()}`);
      continue;
    }
    for (const ref of shown.references ?? []) {
      const target = resolve(dirname(config), ref.path);
      queue.push(existsSync(target) && statSync(target).isDirectory() ? join(target, "tsconfig.json") : target);
    }
    if (shown.references && !shown.files?.length) continue;
    const options = shown.compilerOptions ?? {};
    if (options.strict !== true) problems.push(`${name}: not strict: true`);
    if ((options.noImplicitAny ?? options.strict) !== true) problems.push(`${name}: noImplicitAny is off`);
  }
}

for (const p of problems) console.error(p);
if (problems.length) {
  console.error(`${problems.length} problem(s) in ${dir}: fix the code rather than suppress the check; an eslint-disable, eslint rule or global comment needs "-- reason".`);
  process.exit(1);
}
JS
}

# node_checks [--strict-tsconfig] DIR [SCRIPT...]: check_suppressions, then
# the package's scripts (default typecheck, lint, test), with pnpm when DIR
# has a pnpm lockfile, else npm. Lint first needs check_lint_script.
node_checks() {
  local strict=() dir pm=npm script
  if [ "$1" = --strict-tsconfig ]; then
    strict=(--strict-tsconfig)
    shift
  fi
  dir=$1
  shift
  [ -f "$dir/pnpm-lock.yaml" ] && pm=pnpm
  need_dir "$dir/node_modules" "cd $dir && $pm install" || return 0
  check_suppressions ${strict[@]+"${strict[@]}"} "$dir"
  [ $# -eq 0 ] && set -- typecheck lint test
  for script in "$@"; do
    [ "$script" = lint ] && check_lint_script "$dir"
    in_dir "$dir" "$pm" run "$script"
  done
}

# openapi_checks DIR [GEN_API_ARGS...]: the UI's generated API types match the
# committed OpenAPI document (`kast-config gen-api --check`, in DIR, which holds
# the app's node_modules). Where the spec and the types file are comes from
# gen-api, so an app passes nothing: the nearest api/openapi.json or
# api-rs/openapi.json up to the repo root and src/types/api.ts, or what
# package.json's "kastConfig": { "genApi": { "spec", "out" } } says; --spec and
# --out override both. Writes
# nothing and does not use git, so an untracked types file is stale, not
# missed. The API's own half, that the document matches the Rust code, is its
# spec test, which cargo_checks runs.
openapi_checks() {
  local dir=$1
  shift
  need_dir "$dir/node_modules" "cd $dir && npm install" || return 0
  in_dir "$dir" npx --no-install kast-config gen-api --check "$@"
}

# cargo_checks DIR...: fmt, clippy with warnings as errors, tests.
cargo_checks() {
  local dir
  need cargo || return 0
  for dir in "$@"; do
    (cd "$dir" && cargo fmt --check && cargo clippy --tests -- -D warnings && cargo test --quiet)
  done
}

# terraform_fmt DIR: terraform fmt -check -recursive.
terraform_fmt() {
  need terraform || return 0
  in_dir "$1" terraform fmt -check -recursive
}

# staged_paths: every staged path, deleted ones too (deleting a route file
# is a change to check), against the empty tree before the first commit.
staged_paths() {
  if git rev-parse --verify HEAD >/dev/null 2>&1; then
    git diff --cached --name-only --diff-filter=ACDMRT
  else
    git diff --cached --name-only --diff-filter=ACDMRT "$(git hash-object -t tree /dev/null)"
  fi
}

# areas_for_paths: reads paths on stdin, prints each area whose pattern
# matches one of them, in declaration order.
areas_for_paths() {
  local paths i
  paths=$(cat)
  [ -n "$paths" ] || return 0
  for i in "${!_kc_areas[@]}"; do
    [ -n "${_kc_patterns[$i]}" ] || continue
    if grep -qE -- "${_kc_patterns[$i]}" <<<"$paths"; then echo "${_kc_areas[$i]}"; fi
  done
}

_kc_known() {
  local a
  for a in "${_kc_areas[@]}"; do [ "$a" = "$1" ] && return 0; done
  return 1
}

# run_checks [--staged | --list | AREA...]
run_checks() {
  local selected=() a
  case "${1:-}" in
    --list)
      printf '%s\n' "${_kc_areas[@]}"
      return 0
      ;;
    --staged)
      while IFS= read -r a; do selected+=("$a"); done < <(staged_paths | areas_for_paths)
      [ ${#selected[@]} -eq 0 ] && return 0
      ;;
    "")
      selected=("${_kc_areas[@]}")
      ;;
    *)
      selected=("$@")
      ;;
  esac
  for a in "${selected[@]}"; do
    if ! _kc_known "$a"; then
      echo "unknown area: $a (${_kc_areas[*]})" >&2
      exit 1
    fi
  done
  for a in "${selected[@]}"; do
    echo "== $a"
    "check_${a//-/_}"
  done
}
