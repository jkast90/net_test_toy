#!/bin/bash
# The repo's checks, by area. No arguments runs all of them; the pre-commit
# hook runs ./check.sh --staged; each CI workflow runs its own areas.
#
#   ./check.sh                  every area
#   ./check.sh api-container    one area
#   ./check.sh --staged         the areas whose paths are staged (the hook)
#   ./check.sh --list           the area names
#
# Nothing is skipped: a missing tool (hadolint, shellcheck, docker, the right
# Python) fails the check with how to install it.
set -euo pipefail
cd "$(dirname "$0")"
# shellcheck source=.github/kast-config/check-lib.sh
source .github/kast-config/check-lib.sh

PY_DEPS='^(pyproject\.toml|requirements-dev\.txt|\.python-version)$'

area ui '^(ui/|\.nvmrc$)'
area api-container "^(services/api-container/|$PY_DEPS)"
area api-monitoring "^(services/api-monitoring/|$PY_DEPS)"
area netstream-common "^(packages/netstream-common/|$PY_DEPS)"
area netknight "^(services/api-netknight/netknight/|services/api-netknight/pyproject\.toml|services/api-netknight/tests/|$PY_DEPS)"
area routing "^(services/api-routing/|images/frr-unified/flowspec_enforcer\.py|configs/|$PY_DEPS)"
area images '^(images/|services/api-[a-z]+/([Dd]ockerfile|\.dockerignore|entrypoint\.sh)|docker-compose(\.containerlab)?\.yml|docker-bake\.hcl|\.hadolint\.yaml)'
area shell '^(scripts/|build\.sh|install-hooks\.sh|check\.sh|Makefile|\.github/(hooks|kast-config)/)'
area ansible '^(ansible/|rdma/templates/)'
area rdma '^(rdma/|ansible/rdma-host\.yml|ui/src/rdma/types\.gen\.ts)'

fail() {
  echo "$1" >&2
  exit 1
}

# require COMMAND HINT: fails, with the install hint, when COMMAND is missing.
require() {
  command -v "$1" >/dev/null || fail "$1 is not installed ($2)"
}

# py_venv DIR [PIP_ARG...]: DIR/.venv on the Python in .python-version, with
# the shared dev tools (requirements-dev.txt) and PIP_ARG... (a service's
# requirements). Reinstalls when any of those files change.
py_venv() {
  local dir=$1 want python stamp
  shift
  want=$(cat .python-version)
  python="python$want"
  require "$python" "install Python $want, e.g. brew install python@$want or apt install python$want-venv"
  if [ -x "$dir/.venv/bin/python" ] && [ "$("$dir/.venv/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')" != "$want" ]; then
    rm -rf "$dir/.venv"
  fi
  [ -x "$dir/.venv/bin/python" ] || "$python" -m venv "$dir/.venv"
  stamp=$(
    {
      cat requirements-dev.txt .python-version
      for arg in "$@"; do [ -f "$arg" ] && cat "$arg"; done
      [ -f "$dir/requirements.txt" ] && cat "$dir/requirements.txt"
      [ -f "$dir/pyproject.toml" ] && cat "$dir/pyproject.toml"
      echo "$*"
    } | shasum | cut -d' ' -f1
  )
  if [ "$(cat "$dir/.venv/.stamp" 2>/dev/null || true)" != "$stamp" ]; then
    "$dir/.venv/bin/python" -m pip install --quiet --disable-pip-version-check -r requirements-dev.txt "$@"
    echo "$stamp" >"$dir/.venv/.stamp"
  fi
}

# py_lint DIR: ruff lint and format check, with the root config.
py_lint() {
  "$1/.venv/bin/ruff" check --config pyproject.toml "$1"
  "$1/.venv/bin/ruff" format --check --config pyproject.toml "$1"
}

# py_mypy DIR TARGET...: mypy with the root config. DIR's directory name is
# not an importable name when it has a hyphen, so a temporary directory holds
# a symlink under the underscore name (api-container -> api_container) and
# is put on MYPYPATH; TARGET is then -p api_container, or files.
py_mypy() {
  local dir=$1 alias tmp status=0
  shift
  alias=${dir##*/}
  alias=${alias//-/_}
  tmp=$(mktemp -d)
  # Only a directory that is itself the package (it has an __init__.py) needs
  # the alias; netknight and netstream-common hold their package inside.
  [ -f "$dir/__init__.py" ] && ln -s "$PWD/$dir" "$tmp/$alias"
  MYPYPATH="$tmp:$PWD/$dir" "$dir/.venv/bin/mypy" --config-file pyproject.toml --cache-dir "$dir/.mypy_cache" "$@" || status=$?
  rm -rf "$tmp"
  return $status
}

# py_test DIR: pytest in DIR's venv, from the repo root so the tests find the
# root pyproject's pytest settings.
py_test() {
  "$1/.venv/bin/python" -m pytest -q "$1/tests"
}

# Yarn 4 through corepack (the UI's packageManager field); never npm here.
check_ui() {
  require yarn "corepack enable (Node 26 has no corepack: npm install -g corepack first)"
  in_dir ui yarn install --immutable
  in_dir ui yarn check
}

check_api_container() {
  py_venv services/api-container -r services/api-container/requirements.txt
  py_lint services/api-container
  py_mypy services/api-container -p api_container
  py_test services/api-container
}

check_api_monitoring() {
  py_venv services/api-monitoring -r services/api-monitoring/requirements.txt
  py_lint services/api-monitoring
  # Flat modules (run as `python3 main.py`): the service dir and the tests dir
  # are the import roots; __init__.py is a package marker with nothing to check.
  MYPYPATH="$PWD/services/api-monitoring:$PWD/services/api-monitoring/tests" services/api-monitoring/.venv/bin/mypy --config-file pyproject.toml \
    --cache-dir services/api-monitoring/.mypy_cache --explicit-package-bases \
    services/api-monitoring/bmp_server.py services/api-monitoring/main.py services/api-monitoring/netflow_collector.py \
    services/api-monitoring/unified_monitoring_api.py services/api-monitoring/tests
  py_test services/api-monitoring
}

check_netstream_common() {
  py_venv packages/netstream-common -e packages/netstream-common
  py_lint packages/netstream-common
  py_mypy packages/netstream-common packages/netstream-common/netstream_common packages/netstream-common/tests
  py_test packages/netstream-common
}

check_netknight() {
  py_venv services/api-netknight -e services/api-netknight
  py_lint services/api-netknight
  py_mypy services/api-netknight -p netknight
  py_test services/api-netknight
}

check_routing() {
  py_venv services/api-routing -r services/api-routing/requirements.txt
  py_lint services/api-routing
  # flowspec_enforcer.py ships in the frr image but is checked with this venv.
  services/api-routing/.venv/bin/ruff check --config pyproject.toml images/frr-unified/flowspec_enforcer.py
  services/api-routing/.venv/bin/ruff format --check --config pyproject.toml images/frr-unified/flowspec_enforcer.py
  # The vendored PyGoBGP library is not ours to type; --exclude keeps mypy from walking into it.
  py_mypy services/api-routing --exclude 'PyGoBGP/' -p api_routing
  py_mypy services/api-routing images/frr-unified/flowspec_enforcer.py
  py_test services/api-routing
}

# Dockerfiles and shell scripts are tracked files, so git finds them all.
dockerfiles() { git ls-files | grep -iE '(^|/)dockerfile$' | grep -v '^ui/'; }

check_images() {
  require hadolint "brew install hadolint, or https://github.com/hadolint/hadolint/releases"
  require shellcheck "brew install shellcheck, or apt install shellcheck"
  require docker "https://docs.docker.com/get-docker/"
  dockerfiles | xargs hadolint
  git ls-files 'images/*.sh' 'services/api-netknight/*.sh' | xargs shellcheck -x
  docker compose config -q
  docker compose -f docker-compose.yml -f docker-compose.containerlab.yml config -q
  docker buildx bake --print >/dev/null
}

check_shell() {
  require shellcheck "brew install shellcheck, or apt install shellcheck"
  git ls-files 'scripts/*.sh' 'build.sh' 'check.sh' 'install-hooks.sh' '.github/kast-config/*.sh' | xargs shellcheck -x
  shellcheck -x .github/hooks/pre-commit .github/kast-config/format-staged
}

check_ansible() {
  require ansible-playbook "pipx install ansible-core, or apt install ansible"
  require ansible-lint "pipx install ansible-lint, or apt install ansible-lint"
  require ansible-galaxy "it ships with ansible-core"
  # The collections the playbooks use, in the playbook-adjacent ansible/collections
  # directory that ansible and ansible-lint both discover on their own (ansible-core
  # alone has no community.general or ansible.posix; --force, because a bundled copy
  # elsewhere makes galaxy say "nothing to do" and install nothing here).
  # Named explicitly as well: on a fresh checkout (CI) galaxy warns that the -p path
  # is not configured, and ansible-lint, which installs requirements.yml into its own
  # cache, fails to load the modules until the collections are on the path.
  export ANSIBLE_COLLECTIONS_PATH="$PWD/ansible/collections"
  [ -d ansible/collections/ansible_collections/community/general ] && [ -d ansible/collections/ansible_collections/ansible/posix ] ||
    ansible-galaxy collection install -r ansible/requirements.yml -p ansible/collections --force >/dev/null
  local playbook
  for playbook in ansible/*.yml; do
    case "$playbook" in ansible/inventory.yml | ansible/requirements.yml) continue ;; esac
    ansible-playbook -i ansible/inventory.yml --syntax-check "$playbook"
  done
  ansible-lint ansible
}

check_rdma() {
  require go "install Go 1.25 or newer"
  require python3 "install Python 3"
  python3 -c "import jinja2, yaml, jsonschema" || fail "install RDMA check dependencies: python3 -m pip install -r rdma/tests/requirements.txt"
  require shellcheck "brew install shellcheck, or apt install shellcheck"
  require hadolint "brew install hadolint"
  in_dir rdma/api go vet ./...
  in_dir rdma/api go test -race ./...
  in_dir rdma/api go run ./cmd/tsgen -check
  python3 rdma/tests/check_templates.py
  hadolint rdma/files/Dockerfile
}

run_checks "$@"
