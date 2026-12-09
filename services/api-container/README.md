# Container Management API

FastAPI manages BGP daemons, hosts, networks, GRE/IPsec links and topology state
in SQLite. It creates nodes through either the Docker SDK or containerlab and
applies routing, BMP and NetFlow configuration after wiring is ready.

## Source map

| Path | Responsibility |
| --- | --- |
| `core/container_api.py` | FastAPI application, lifecycle and route registration |
| `core/container_manager.py` | Manager facade |
| `routes/` | HTTP/WebSocket routes and request handling |
| `managers/` | Daemons, hosts, networking, topology and configuration operations |
| `backends/` | Docker implementation, containerlab renderer/runner and reconciliation |
| `repositories/` and `core/database.py` | SQLite state and migrations |
| `models/models.py` | Shared request models |

See [AGENTS.md](AGENTS.md) for development rules and
[containerlab behavior](../../docs/containerlab.md) for ownership and recovery.

## Running

From the repository root, use `make up` after building the images. It creates the
external management network and chooses containerlab on Linux, Docker elsewhere.
`TOPOLOGY_BACKEND=docker make up` explicitly selects the Docker fallback.
The manager is exposed at `http://localhost:5010` (container port 5000).

For a local Python development process, with Docker available:

```sh
python3 -m venv services/api-container/.venv
services/api-container/.venv/bin/python -m pip install -r services/api-container/requirements.txt
CONTAINER_DB_PATH="$PWD/services/api-container/container_manager.db" TOPOLOGY_BACKEND=docker \
  PYTHONPATH="$PWD/services" services/api-container/.venv/bin/python -m uvicorn api-container.core.container_api:app \
  --host 127.0.0.1 --port 5010 --reload
```

Compose stores SQLite at `/app/data/container_manager.db` in the
`container_manager_data` volume. `CONTAINER_DB_PATH` overrides that path.

## API entry points

The running application's `/docs` and `/openapi.json` are the complete contract;
these are common entry points, not a second complete API specification.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/info`, `/backends`, `/config` | Runtime/backend and discovery information |
| GET | `/topologies` | Saved topologies |
| POST / PATCH | `/topologies/{name}` | Create or edit a topology |
| POST | `/topologies/{name}/activate` | Apply the topology; switches the active lab |
| POST | `/topologies/{name}/stop` | Pause the topology, preserving its definition |
| DELETE | `/topologies/{name}` | Tear down the lab, then delete its rows |
| GET | `/topologies/{name}/details` | Topology state |
| GET / POST | `/daemons`, `/hosts` | List or create nodes |
| DELETE | `/daemons/{name}`, `/hosts/{name}` | Remove nodes and their definitions |
| GET / POST | `/networks` | List or create networks |
| POST | `/containers/{container_name}/networks/{network_name}/connect` | Attach a node |
| POST | `/containers/{container_name}/networks/{network_name}/disconnect` | Detach a node |
| GET / POST | `/containers/{container_name}/tunnels` | Low-level GRE tunnels |
| GET | `/gre-tunnels` | GRE links for UI discovery |
| GET / POST | `/topologies/{topology_name}/gre/links` | Topology GRE links |
| GET / POST | `/topologies/{topology_name}/ipsec/links` | Topology IPsec links |
| GET / POST | `/topologies/{topology_name}/bgp/sessions` | BGP sessions |
| POST | `/daemons/{name}/configure-bmp` | Configure and remember a BMP target |

Network membership, GRE/IPsec links and sessions have corresponding delete
routes in the live OpenAPI contract. Request models live alongside their routes
or in `models/models.py`; topology network creation uses query parameters.

## Lifecycle and recent fixes

Deleting an active topology first tears down its containers, networks and clab
state. If teardown fails, the endpoint returns an error and keeps the definition
for recovery. Deleting a daemon removes its running container too. Ordinary
teardown/pause preserves the topology definition; permanent deletion removes it.
Session deletion removes both stored peers and the daemon neighbor configuration.

Containerlab reconciles at startup and every 30 seconds. Re-created nodes receive
addresses, BGP update-source, GRE, routes, remembered BMP targets and NetFlow
configuration again; IPsec links are reapplied. NetFlow export uses short expiry
and polling intervals, including tap exporters. The UI discovers daemons through
each Container Manager's proxy rather than assuming browser access to node ports.

[backend parity record](../../docs/validation/backend-parity.md) records the dated live tests, reboot recovery and all
eight UI workflow steps. The RDMA agent is separate: these topology operations
do not create or delete its endpoints. See [RDMA](../../docs/rdma.md).

## Checks and access

Run `./check.sh api-container` from the repository root for Ruff, strict mypy
and pytest. The app needs Docker socket access and has no authentication;
keep it on a trusted lab path. Development CORS is permissive. Compose uses
source mounts and Uvicorn reload; local unit tests do not prove live networking.
