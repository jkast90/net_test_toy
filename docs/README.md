# Documentation guide

Start with the [project README](../README.md) for setup and the UI gallery.
Commands in these guides run from the repository root unless a guide says otherwise.

## Running labs

| Guide | Use it for |
| --- | --- |
| [Containerlab backend](containerlab.md) | BGP topology lifecycle, Docker/containerlab differences, external networks, and recovery |
| [RDMA workspace](rdma.md) | Optional Linux agent, SoftRoCE provisioning, experiments, cleanup, and verification |
| [Host provisioning](../ansible/README.md) | Preparing the Linux host and installing pinned dependencies |

## Working on the code

| Area | Entry point |
| --- | --- |
| UI and static hosting | [UI README](../ui/README.md) |
| Container manager | [API, database, and backend setup](../services/api-container/README.md) |
| Monitoring | [BMP and NetFlow API](../services/api-monitoring/README.md) |
| Routing daemons | [FRR, GoBGP, and ExaBGP APIs](../services/api-routing/README.md) |
| Host tools | [NetKnight API](../services/api-netknight/README.md) |
| Shared Python contracts | [netstream-common](../packages/netstream-common/README.md) |
| RDMA runtime | [Source layout](../rdma/README.md) |
| Checks and contribution rules | [Working agreements](../AGENTS.md) |
| Browser tests and README images | [Playwright guide](../ui/e2e/README.md) |

## Validation records

[Backend parity](validation/backend-parity.md) records the December 5, 2026 live
checks and known backend differences. [Containerlab prototype observations](validation/containerlab-prototype.md)
record the earlier experiments that informed the backend design. These are dated
evidence, not instructions to provision a current lab; use the operating guides above.
RDMA's dated Linux validation remains next to its [verification instructions](rdma.md#verify-and-recover).

## Repository layout

```text
ui/                         React app, browser tests, nginx configs, and SSL helper
services/
  api-container/            Topology persistence and orchestration
  api-monitoring/           BMP and NetFlow collectors
  api-routing/              FRR, GoBGP, and ExaBGP APIs
  api-netknight/            Host test tools
packages/netstream-common/ Shared Python models and interfaces
images/                     Base, daemon, host, and NetFlow tap images
rdma/                       Linux agent, endpoints, and fabric helpers
ansible/                    Host provisioning
scripts/                    Repository and lab maintenance helpers
docs/                       Operating guides, screenshots, and validation records
```

## Repository boundaries

- `services/api-container/` owns topology persistence and orchestration. Its schema is
  created in code; local SQLite files are runtime state, not source or fixtures.
  Compose keeps the database in the `container_manager_data` volume.
- `services/api-routing/` runs inside routing nodes; `services/api-monitoring/` collects BMP and
  NetFlow; `services/api-netknight/` runs tools inside test hosts.
- `ui/` is the React app. Its `ssl/` subdirectory holds the certificate
  helper. `rdma/` owns the separate Linux runtime used by the app's RDMA page.
- `images/`, `images/netflow-tap/`, Compose, and Bake define lab images and services.
  `make build` owns image build ordering; `build.sh` delegates to it.
- `scripts/` and `ansible/` contain host setup and maintenance helpers.
- Generated protobuf files, RDMA wire types, vendored PyGoBGP, and copied
  `kast-config` tooling have separate owners. Follow their generation/sync paths.

The service directories are grouped under `services/`, but their hyphenated
package names and `/app/api-*` paths inside containers remain stable.

## Updating an existing checkout

After pulling the layout change, use `ui/` for Yarn commands and
`services/api-*/` or `packages/netstream-common/` for Python environments.
Recreate Python virtual environments at their new paths; their installed scripts
and editable package references contain absolute paths. `./check.sh` creates the
new environments when absent.

Git moves source files only. Move any local `.env.local`, certificates, or SQLite
files from the old directories to the corresponding new location before removing
those old local directories. Compose's database volume, service names, published
ports, and paths inside containers are unchanged. Restart/recreate the development
stack when ready so its source bind mounts use the new checkout paths.
