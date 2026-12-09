# net_test_toy

A network simulation and BGP lab environment for building, testing, and visualizing network topologies with real routing protocols.

## Features

- **Multi-daemon BGP Support**: GoBGP, FRR, and ExaBGP containers
- **Visual Topology Builder**: Drag-and-drop network design with real-time updates
- **GRE Tunnels**: Point-to-point tunnels between containers
- **NetFlow Collection**: Traffic flow monitoring and visualization
- **RDMA Lab**: SoftRoCE fabric, SEND/WRITE/READ benchmarks, incast, impairment, counters, and tuning in the RDMA tab
- **External Connectivity**: Put lab nodes on the physical LAN (ipvlan, which works over Wi-Fi, or macvlan on a wired NIC)

## BGP topology and tools

Build a topology with routing daemons, test hosts, networks, and BGP sessions.
The example below connects FRR edge routers and a GoBGP core with two test hosts.

![BGP topology builder with FRR, GoBGP, and test hosts](docs/images/bgp-topology.png)

| Dashboard | BMP monitoring |
| --- | --- |
| ![Dashboard showing system health, BGP neighbors, and routes](docs/images/bgp-dashboard.png) | ![BMP route table and peer statistics](docs/images/bmp-monitor.png) |
| Arrange status and routing panes into a custom dashboard. | Inspect received prefixes, next hops, AS paths, and peer statistics. |

| NetFlow monitoring | Network testing |
| --- | --- |
| ![NetFlow traffic totals, protocol distribution, and top talkers](docs/images/netflow-monitor.png) | ![Network test configuration and streamed ping output](docs/images/network-testing.png) |
| Explore traffic volume, protocol mix, and top talkers. | Run ping, iperf, curl, and hping from lab hosts; a sample ping is shown. |

*All gallery images use labeled documentation fixtures, including the test output.
They are previews of the UI, not evidence of a live lab run. Click an image to
view it at full size. [Regenerate the screenshots](ui-net-test-toy/ui/e2e/README.md#readme-screenshots).*

## RDMA workspace

Explore the fabric and run RDMA experiments directly from the **RDMA** tab.
The optional Linux agent supports Docker endpoints and an experimental containerlab
mode with host-networked SoftRoCE devices. [Setup and verification](docs/rdma.md).
The header, menus, and workspace follow one light/dark preference;
[both themes are pictured in the RDMA guide](docs/rdma.md#rdma-workspace).

![RDMA fabric with four SoftRoCE endpoints](docs/images/rdma-fabric-dark.png)

![RDMA benchmark results and run comparison](docs/images/rdma-benchmarks-dark.png)

*Screenshots use labeled documentation fixtures; the displayed numbers are not
measurements of a deployed lab.*

## Prerequisites

- Docker and Docker Compose
- Node.js 26 (`.nvmrc`) with Yarn 4 through corepack (for UI development; never `npm install` here)
- Python 3.13 (`.python-version`; for API development and the checks)
- `hadolint` and `shellcheck` (for `./check.sh images` and `shell`)

## Quick Start

### Option A: One-Command Setup (Recommended)

```bash
make setup
```

This builds the BGP lab images, creates the external management network, and
starts the main stack. On Linux, prepare the host with `make lab-host` and verify
`make clab-doctor` first. RDMA provisioning and fabric creation are separate,
explicit steps in [docs/rdma.md](docs/rdma.md).

### Option B: Step-by-Step

#### 1. Build Base Images

```bash
make build-base
```

This builds the foundational container images (python-base, bullseye-base).

#### 2. Build Application Images

```bash
make build-images
```

This builds the unified daemon images (FRR, GoBGP, ExaBGP) and host images.

#### 3. Start the Stack

```bash
make up  # creates the external management network and selects the host backend
```

#### 4. Access the UI

Open http://localhost:3000 in your browser.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        Browser UI                           │
│                    (React + TypeScript)                     │
│                      localhost:3000                         │
└─────────────────────────────────────────────────────────────┘
                              │
              ┌───────────────┴───────────────┐
              ▼                               ▼
┌─────────────────────────────┐  ┌─────────────────────────────┐
│   Container Manager API     │  │      Monitoring API         │
│     (FastAPI + Python)      │  │        (Python)             │
│       localhost:5010        │  │      localhost:5002         │
│  - Topology management      │  │  - BMP Server (:11019)      │
│  - Container orchestration  │  │  - NetFlow Collector (:2055)│
│  - BGP session management   │  │  - Route monitoring         │
└─────────────────────────────┘  └─────────────────────────────┘
              │                               │
              └───────────────┬───────────────┘
                              ▼
          ┌───────────────────┼───────────────────┐
          ▼                   ▼                   ▼
   ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
   │   GoBGP     │     │    FRR      │     │   ExaBGP    │
   │  Container  │◄───►│  Container  │◄───►│  Container  │
   │  (AS 65001) │     │  (AS 65002) │     │  (AS 65003) │
   └─────────────┘     └─────────────┘     └─────────────┘
         │                   │                   │
         └───────────────────┴───────────────────┘
                    Docker Networks
```

The container manager builds the lab through a **topology backend**: `docker` (the Docker SDK; runs
anywhere, including macOS, and is the default there) or `containerlab` (the default on Linux hosts; [containerlab](https://containerlab.dev) creates and wires the
nodes, the manager keeps everything else). Both produce the same containers (names, labels, ports), so the UI, the
monitoring service and the in-container configuration do not change. Select it with `TOPOLOGY_BACKEND`:

```bash
make up                                 # containerlab on Linux (`make lab-host` prepares the host, `make clab-doctor` checks it)
TOPOLOGY_BACKEND=docker make up         # the Docker SDK backend; the default elsewhere (macOS)
```

How it works, the differences, the fallbacks and macOS: [docs/containerlab.md](docs/containerlab.md). Test status of each
behaviour on each backend: [backend parity record](docs/validation/backend-parity.md).

## API Endpoints

### Topologies

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/topologies` | List all topologies |
| POST | `/topologies/{name}` | Create a topology |
| POST | `/topologies/{name}/activate` | Activate and deploy a topology |
| GET | `/topologies/{name}/details` | Get topology details |
| PATCH | `/topologies/{name}` | Edit topology metadata |
| POST | `/topologies/{name}/stop` | Pause while preserving its definition |
| DELETE | `/topologies/{name}` | Tear down the live lab, then delete its definition |

### Daemons

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/daemons` | List all BGP daemons |
| POST | `/daemons` | Create a new daemon |
| DELETE | `/daemons/{name}` | Remove the daemon container and its definition |

### BGP Sessions

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/topologies/{name}/bgp/sessions` | Create BGP session |
| GET | `/topologies/{name}/bgp/sessions` | List BGP sessions |
| DELETE | `/topologies/{name}/bgp/sessions/{id}` | Delete BGP session |

### Networks

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/topologies/{name}/networks` | Create a network |
| POST | `/topologies/{name}/external_networks` | Create external network (ipvlan or macvlan) |
| DELETE | `/topologies/{name}/networks/{network}` | Delete a network |

### GRE Tunnels

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/topologies/{name}/gre/links` | Create GRE link |
| GET | `/topologies/{name}/gre/links` | List GRE links |
| DELETE | `/topologies/{name}/gre/links/{id}` | Delete GRE link |

### Monitoring API (localhost:5002)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | API status and info |
| GET | `/bmp/peers` | List BMP peers |
| GET | `/bmp/routes` | Get BGP routes from BMP |
| GET | `/bmp/stats` | Current peer/route/prefix counts and recent message rate |
| GET | `/netflow/flows` | Get collected NetFlow data |

**Ports:**
- `5002` - Monitoring REST API
- `11019` - BMP Server (TCP) - point BGP daemons here for route monitoring
- `2055/udp` - NetFlow Collector - send NetFlow/IPFIX data here

## Creating a Lab

### Via UI

1. Navigate to the Topology Builder page
2. Click "Add Daemon" to create BGP routers
3. Click "Add Network" to create interconnecting networks
4. Connect daemons to networks
5. Create BGP sessions between daemons
6. Click "Activate" to deploy

### Via API

This example assumes a disposable lab with no other active topology: activating
one topology replaces the active lab. Run from a shell with access to the manager.
The live contract is available at `http://localhost:5010/docs`.

```bash
curl -fsS -X POST "http://localhost:5010/topologies/mylab"
curl -fsS -X POST "http://localhost:5010/topologies/mylab/activate"
curl -fsS -X POST "http://localhost:5010/topologies/mylab/networks?name=transit&subnet=10.0.1.0/24&gateway=10.0.1.1"

curl -fsS -X POST "http://localhost:5010/daemons" \
  -H "Content-Type: application/json" \
  -d '{"name":"router1","daemon_type":"gobgp","asn":65001,"router_id":"1.1.1.1"}'
curl -fsS -X POST "http://localhost:5010/daemons" \
  -H "Content-Type: application/json" \
  -d '{"name":"router2","daemon_type":"frr","asn":65002,"router_id":"2.2.2.2"}'

curl -fsS -X POST "http://localhost:5010/topologies/mylab/daemons/router1/networks?network_name=transit&ipv4=10.0.1.2&gateway=10.0.1.1"
curl -fsS -X POST "http://localhost:5010/topologies/mylab/daemons/router2/networks?network_name=transit&ipv4=10.0.1.3&gateway=10.0.1.1"
curl -fsS -X POST "http://localhost:5010/topologies/mylab/bgp/sessions" \
  -H "Content-Type: application/json" \
  -d '{"daemon1":"router1","daemon1_ip":"10.0.1.2","daemon1_asn":65001,"daemon2":"router2","daemon2_ip":"10.0.1.3","daemon2_asn":65002,"network":"transit"}'
curl -fsS -X POST "http://localhost:5010/topologies/mylab/activate"
```

Wait for the daemon APIs and BGP adjacency to converge; the dashboard shows the
neighbors. Containerlab also reconciles active definitions every 30 seconds.
The [live parity record](docs/validation/backend-parity.md) covers topology deletion, IPsec, BMP,
NetFlow, reboot recovery and the eight-step UI workflow from December 5.

## External Networks (physical LAN)

Connect containers to your physical network (Linux only):

```bash
# ipvlan: works over Wi-Fi (one MAC per station), and is what a laptop-style lab host needs
curl -X POST "http://localhost:5010/topologies/default/external_networks" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "external-lan",
    "subnet": "192.168.1.0/24",
    "gateway": "192.168.1.1",
    "driver": "ipvlan",
    "parent_interface": "wlan0"
  }'
# then connect a node to it with an unused address of that subnet
curl -X POST "http://localhost:5010/containers/host1/networks/external-lan/connect" \
  -H "Content-Type: application/json" -d '{"ipv4_address": "192.168.1.245"}'
```

Use `"driver": "macvlan"` with a wired `parent_interface` when the host has one. The lab host cannot reach its own
ipvlan or macvlan children (a kernel rule); other LAN devices can. With the containerlab backend, macvlan is a
containerlab link and ipvlan is attached by the manager: see [docs/containerlab.md](docs/containerlab.md#external-networks-the-physical-lan).

> Note: on macOS (Docker Desktop) use bridge networks instead.

## Repository guide

See the [documentation guide](docs/README.md) for component ownership, operating
guides, browser tests, and dated validation records. Local SQLite databases are
ignored runtime state; a fresh checkout initializes its schema from code.

## Development

### UI Development

```bash
cd ui-net-test-toy/ui
corepack enable   # Node 26 has no corepack: npm install -g corepack first
yarn install --immutable
yarn dev
```

### API Development

The container-manager mounts the local `api-container` directory, so changes are reflected immediately with hot-reload.

### Checks

```bash
./install-hooks.sh        # once: the pre-commit hook runs the checks for what you staged
./check.sh                # every area (or: make check)
./check.sh api-container  # one area: ui api-container api-monitoring netstream-common
                          #   netknight routing images shell ansible rdma
```

Each Python service gets its own `.venv` (created by the check, ignored by git).
Ruff and mypy are configured in the root `pyproject.toml`. See [AGENTS.md](AGENTS.md).

### Building Individual Images

```bash
# Build a base image
docker build -t python-base -f docker_base/python-base/dockerfile docker_base/python-base/

# Build a unified daemon image (from project root)
docker build -t gobgp-unified -f docker_base/gobgp-unified/dockerfile .
```

## Troubleshooting

### Container will not stop

Inspect the affected container and the host's Docker/AppArmor logs first:

```bash
docker inspect <container-name>
docker logs --tail 100 <container-name>
sudo journalctl -u docker --since '10 minutes ago'
sudo journalctl -k --since '10 minutes ago'
```

For snap Docker, use its service unit (`snap.docker.dockerd`) in the journal
command. For manager-owned nodes, use the topology/daemon API lifecycle so
container state and database definitions stay aligned. Do not manually remove
Docker's storage directories; that bypasses both owners and can corrupt state.

### Network creation fails

Check for conflicting subnets:
```bash
docker network ls
docker network inspect <network-name>
```

### BGP session not establishing

1. Check container connectivity:
   ```bash
   docker exec router1 ping <peer-ip>
   ```

2. Check BGP daemon logs:
   ```bash
   docker logs router1
   ```

3. Verify BGP configuration:
   ```bash
   # GoBGP
   docker exec router1 gobgp neighbor

   # FRR
   docker exec router1 vtysh -c "show bgp summary"
   ```

## License

See [LICENSE](LICENSE) (GNU General Public License v3).
