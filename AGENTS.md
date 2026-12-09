# AGENTS.md: working agreements for agents on net_test_toy

net_test_toy is a network lab: BGP daemons (FRR, GoBGP, ExaBGP) in containers,
a FastAPI container manager, a monitoring API with a BMP server and a NetFlow
collector, and a React UI. Features and API documentation are in
[README.md](README.md).

The container manager builds the lab through a topology backend (`docker`, or `containerlab` on Linux hosts); read
[api-container/AGENTS.md](api-container/AGENTS.md) and [docs/containerlab.md](docs/containerlab.md) before touching
`api-container/`. The parity suite and its manual rows are in [backend parity record](docs/validation/backend-parity.md).

The UI is its own area: read [ui-net-test-toy/AGENTS.md](ui-net-test-toy/AGENTS.md)
before touching `ui-net-test-toy/`. This file covers everything else.

## Areas

`./check.sh` runs every area; `./check.sh <area>` one; `./check.sh --staged`
the areas whose paths are staged (what the pre-commit hook runs; enable it with
`./install-hooks.sh`). `make check` is the same as `./check.sh`. Nothing is
skipped: a missing tool fails the check and says how to install it.

| Area | What it checks |
| --- | --- |
| `ui` | `yarn install --immutable && yarn check` in `ui-net-test-toy/ui` |
| `api-container` | the container manager (`api-container/`): ruff, mypy, pytest |
| `api-monitoring` | the BMP server and NetFlow collector API: ruff, mypy, pytest |
| `netstream-common` | the shared pydantic models library: ruff, mypy, pytest |
| `netknight` | `api-netknight/` (the host-side test API): ruff, mypy, pytest |
| `routing` | `api-routing/` (ExaBGP handlers, FRR/GoBGP managers and configs) and `flowspec_enforcer.py` |
| `images` | hadolint over every Dockerfile, shellcheck over the images' scripts, `docker compose config -q`, `docker buildx bake --print` |
| `shell` | shellcheck over `scripts/`, `build.sh`, `check.sh`, the hook |
| `rdma` | Go vet/race tests, generated UI types, both runtime templates and containerlab schema, endpoint Dockerfile |
| `ansible` | `ansible-playbook --syntax-check` and `ansible-lint` over `ansible/*.yml` |

Python: 3.13 (`.python-version`), one `.venv` per service created by the check
(ignored by git). The Docker images run 3.15; ruff targets py311, the oldest Python the packages declare (`requires-python`), since the lab host may run them on its own Python.
Ruff (lint and format) and mypy (strict) are configured only in the root
`pyproject.toml`; a module too far from typed gets a commented per-module
override there, never an inline `type: ignore`. Tooling pins are in
`requirements-dev.txt`, each service's runtime pins in its `requirements.txt`
(or `pyproject.toml`). The hyphenated directories (`api-container`,
`api-routing`) are the deployed package names, so tests import them with
`importlib.import_module("api-container....")`.

Hosts: `make lab-host` runs [ansible/lab-host.yml](ansible/lab-host.yml) against
the Linux lab host; the credentials come from the environment
(`MINI_PC_USER`, `MINI_PC_PASSWORD`), never from the repo.

## This repo contains its dependencies

net_test_toy is public, so it uses no private packages, no private reusable
workflows and no org runner. What it takes from the family's kast-config is
copied into [.github/kast-config/](.github/kast-config/) (`check-lib.sh`,
`format-staged`, and the hook in `.github/hooks/pre-commit`), each file with a
two-line header naming its source, and the version is in
`.github/kast-config/VERSION`. Update them with
`scripts/sync-kast-config.sh PATH_TO_KAST_CONFIG_CHECKOUT` (at a release tag);
never hand-edit them. Workflows in `.github/workflows/` are inline and run on
`ubuntu-latest`; each job runs `./check.sh <area>`.

## Standing rules

- Zero warnings of any kind: lint, typecheck, tests, the build, Clippy-style
  linters, and the live browser console.
- No suppressions: no `# noqa`, `# type: ignore`, `# hadolint ignore`,
  `# shellcheck disable`, `eslint-disable` without `-- reason`. The few rules
  configured off are in `pyproject.toml` and `.hadolint.yaml` with their reason.
- Commit by explicit path after `git diff --cached`; never `--no-verify` (the
  pre-commit hook runs `./check.sh --staged`); no stash, branch switch or reset
  unless told; no AI attribution.
- **No secrets.** The repo is public. `.gitignore` refuses keys, certificates
  and `.env` files; `ui-net-test-toy/ssl/make-dev-certs.sh` writes local dev
  certificates, and `ui-net-test-toy/ui/.env.example` shows the settings.
- Yarn 4 through corepack for the UI; never `npm install` there.
- Nothing is deployed or built into images without the owner; `make setup` and
  `make up` need Docker and are not part of the checks.

## Optional RDMA runtime

`rdma/` owns the Linux Go agent/CLI, endpoint image, C examples and guarded host
helpers. Its UI is `ui-net-test-toy/ui/src/rdma/`; the wire types are generated
with `make rdma-types` and checked by `./check.sh rdma`. Read
[docs/rdma.md](docs/rdma.md) before provisioning or running active experiments.
`RDMA_BACKEND` is independent of the BGP `TOPOLOGY_BACKEND`; the manager database
and selected topology do not own RDMA endpoints. Preserve standalone/unowned
resources and stop the fabric before changing its identity or endpoint count.
