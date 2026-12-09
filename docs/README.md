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
| UI and static hosting | [UI README](../ui-net-test-toy/README.md) |
| Container manager | [API, database, and backend setup](../api-container/README.md) |
| Monitoring | [BMP and NetFlow API](../api-monitoring/README.md) |
| Routing daemons | [FRR, GoBGP, and ExaBGP APIs](../api-routing/README.md) |
| Host tools | [NetKnight API](../api-netknight/README.md) |
| Shared Python contracts | [netstream-common](../netstream-common/README.md) |
| RDMA runtime | [Source layout](../rdma/README.md) |
| Checks and contribution rules | [Working agreements](../AGENTS.md) |
| Browser tests and README images | [Playwright guide](../ui-net-test-toy/ui/e2e/README.md) |

## Validation records

[Backend parity](validation/backend-parity.md) records the December 5, 2026 live
checks and known backend differences. [Containerlab prototype observations](validation/containerlab-prototype.md)
record the earlier experiments that informed the backend design. These are dated
evidence, not instructions to provision a current lab; use the operating guides above.
RDMA's dated Linux validation remains next to its [verification instructions](rdma.md#verify-and-recover).

## Repository boundaries

- `api-container/` owns topology persistence and orchestration. Its schema is
  created in code; local SQLite files are runtime state, not source or fixtures.
  Compose keeps the database in the `container_manager_data` volume.
- `api-routing/` runs inside routing nodes; `api-monitoring/` collects BMP and
  NetFlow; `api-netknight/` runs tools inside test hosts.
- `ui-net-test-toy/ui/` is the React app. Its sibling `ssl/` holds the certificate
  helper. `rdma/` owns the separate Linux runtime used by the app's RDMA page.
- `docker_base/`, `netflow-tap/`, Compose, and Bake define lab images and services.
  `make build` owns image build ordering; `build.sh` delegates to it.
- `scripts/` and `ansible/` contain host setup and maintenance helpers.
- Generated protobuf files, RDMA wire types, vendored PyGoBGP, and copied
  `kast-config` tooling have separate owners. Follow their generation/sync paths.

The hyphenated service directory names are also deployed package paths. Keep
those paths stable when reorganizing internal modules.
