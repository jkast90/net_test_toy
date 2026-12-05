# AGENTS.md: api-container

The container manager: a FastAPI service (`core/container_api.py`) that creates and wires the lab's daemon and host
containers, keeps the topology in SQLite, and applies BGP, GRE, IPsec, route and NetFlow configuration inside the
nodes. The root [AGENTS.md](../AGENTS.md) has the working agreements; this page covers what is specific here.

Check it with `./check.sh api-container` (ruff, mypy strict, pytest). The tests import the package through
`importlib.import_module("api-container....")` and need the `app_module` fixture first (the package has an import cycle
that only resolves when `core.container_api` is loaded first).

## The topology backend seam

`backends/` is how the lab's nodes are created and wired. Read [docs/containerlab.md](../docs/containerlab.md) first.

- `backends/base.py` is the `TopologyBackend` protocol. `DockerBackend` (`docker_backend.py`) is the original Docker SDK
  code, moved; `ContainerlabBackend` (`clab_backend.py`) renders the database into a containerlab topology
  (`clab_render.py`), runs containerlab through a runner container (`clab_runner.py`) and converges the lab.
- `TOPOLOGY_BACKEND=docker|containerlab` selects it (default `docker`); `create_backend` in `backends/__init__.py` reads
  the environment. `GET /info` reports it.
- The managers (`managers/`) keep the database logic and the in-container configuration. They reach the backend through
  `self.backend`: the topology level (`materialize`, `ensure_started`, `teardown`, `pause`) is implemented by both
  backends; the per-node hooks (`create_node`, `ensure_node`, `remove_node`, `attach`, `detach`, `sync_wiring`,
  `data_networks`, taps) return `None`/`False` for Docker, which means "use the manager's own Docker code". So the
  managers' Docker code is the Docker implementation of those operations: do not "clean it up" into the backend without
  the parity suite, and do not change what the Docker path does by editing the hook.
- `BaseManager.owns_wiring` is true when the backend attaches data networks; the connect/disconnect helpers then step aside.

### Rules that keep the two backends interchangeable

- **Structural fields stay stable.** Container name == node name, the `netstream.*` labels, the published API ports, the
  management network (`netstream_lab_builder_network`, `eth0`) and the REST/WebSocket surface are the same under both
  backends. Readers (the UI, the monitoring service, the proxies, `exec`) depend on them. A change to one is a change to
  both backends and to the parity suite.
- **Nothing that changes on a live edit goes in the rendered topology file.** containerlab recreates a node when its
  `cmd`, `exec`, `env`, `binds`, `ports`, image or capabilities change. Addresses, loopback, gateway, GRE, IPsec, BGP,
  routes and NetFlow are applied by exec after each apply, by the existing idempotent code. A new rendered field needs a
  test that proves an edit does not recreate nodes.
- **Render the whole desired topology.** `deploy` converges the lab to the file; a file with only the new node would
  delete everything else. The renderer is a pure function (`render(Snapshot)`) with a golden test and a schema check
  (`tests/data/clab.schema.json`).
- **The database is the truth.** Interface names (`endpoint_allocations`), bridge names and host API ports are allocated
  once and stored, so renders are stable. `desired_state` ('present'/'absent') says whether a definition should have a
  container; teardown keeps definitions (it never deletes rows).
- A behaviour difference between backends is a documented delta (docs/containerlab.md) with a test that asserts it.
- The containerlab version is pinned (`CLAB_VERSION`, `ansible/lab-host.yml`); raise it only after the live suite passes.

## Live tests

`tests/live/` needs the lab host and is skipped everywhere else (`NTT_LIVE=1`): `test_prototypes.py` drives the real
backend on a throwaway topology; `test_parity_core.py` and `test_external.py` run against a running stack and assert
independent evidence (Docker inspect, exec inside nodes). Run the parity suite on `NTT_BACKEND=docker` first (that is the
definition of parity), then on `containerlab`. See [PARITY.md](../PARITY.md).

## Known broken code that is still here

`api-netknight`'s `traffic_test_manager` is the only module under a `mypy` `ignore_errors` override (it is dead code
that imports a package this repo does not have). The `attr-defined` overrides for this area were removed by fixing the
code (tests: `tests/test_broken_paths.py`).
