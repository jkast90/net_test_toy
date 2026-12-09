# The containerlab topology backend

The container manager builds the lab (the BGP daemon and host containers and the networks between them) through a
**topology backend**. There are two:

| Backend | What it is | Where it runs |
| --- | --- | --- |
| `docker` (default on macOS) | The original code: containers and networks created with the Docker SDK. | Anywhere Docker runs: macOS, Linux, CI without privileges. |
| `containerlab` (default on Linux) | [containerlab](https://containerlab.dev) creates the containers and wires them; the manager keeps everything else. | Linux hosts (containerlab needs a Linux kernel). |

Pick one with `TOPOLOGY_BACKEND` on the `container-manager` service. `make up` chooses **containerlab on Linux** and
**docker elsewhere** (and refuses to start containerlab until `make clab-doctor` is satisfied); the service itself
defaults to `docker` when the variable is unset, so bare `uvicorn` runs and the unit tests never need a lab host. `GET /info` shows which one is running and, for
containerlab, the pinned version:

```json
{"name": "NetStream Container Management API", "version": "1.0", "description": "...", "backend": "containerlab", "clab_version": "0.83.0"}
```

```bash
make up                                 # Linux: containerlab (adds docker-compose.containerlab.yml); elsewhere: docker
TOPOLOGY_BACKEND=docker make up         # the rollback
make clab-doctor                        # checks the host (kernel modules, runner image, lab directory)
```

Rolling back is setting the variable back to `docker` and activating the topology again: the Docker backend ignores the
extra columns and recreates the containers from the same database.

The optional [RDMA workspace](rdma.md) has a separate agent and lifecycle. Its
`RDMA_BACKEND` setting does not change this manager backend, and its endpoints
are not owned by the topology database.

## What does not change

Lab nodes are ordinary Docker containers with the same images, names, `netstream.*` labels and published ports under
both backends. So everything that reads or reaches a node keeps working unchanged: `GET /daemons`, `/hosts`, `/config`,
exec, logs, the proxies, the monitoring links, the daemons' own APIs, and all the in-container configuration (GRE,
IPsec, BGP sessions, routes, NetFlow export, FlowSpec). Those still run as Docker `exec` and API calls from the
manager, after the nodes exist and are wired. The database, the REST surface and the UI are the same.

## How a change reaches the lab

1. The manager **renders the whole desired topology** from the database into
   `<NTT_LABS_DIR>/ntt_<topology>/ntt_<topology>.clab.yml` (`services/api-container/backends/clab_render.py`). The file is
   deterministic: an unchanged database gives identical bytes, and the manager then does not call containerlab at all.
2. It runs `containerlab deploy` against the running lab. Since containerlab 0.78 `deploy` **reconciles in place**: it
   adds and removes nodes and links, and recreates only nodes whose definition changed. Nodes you did not touch keep
   their container and start time. (Never render a partial topology: a node missing from the file is deleted.)
3. It **configures** what containerlab cannot: interface addresses are set by `ip addr replace` inside the node; the
   existing `reset_networking` code does the loopback, gateway, GRE, BGP, routes and NetFlow.

containerlab runs as a **short-lived privileged runner container** (`ghcr.io/srl-labs/clab:<pin>`, host PID and
network namespaces) started through the Docker socket the manager already has: no new root daemon and no containerlab
binary in the manager image. The lab directory is mounted at the same absolute path in the manager, the runner and on
the host, because bind sources in the topology file are host paths as the Docker daemon sees them.

Only what containerlab tracks and what does not change while a node runs goes into the file: image, environment,
labels, ports, capabilities, the entrypoint wrapper and the links. A change to any of those recreates that one node.
Addresses, loopback, gateway, GRE, IPsec, BGP and routes are never in the file, so editing them never restarts a node.
`labels` and `sysctls` changes are not applied by containerlab to an existing node (it does not track them): change
them by removing and re-creating the node.

### Networks

Each network stays a Docker network (IPAM, the host-side gateway address and `GET /networks` are unchanged) with a fixed
Linux bridge name (`nb<hash>`, set when the manager creates it; an existing network keeps its `br-<id>` name).
containerlab attaches nodes to that bridge with veth links. The topology's management network
(`netstream_lab_builder_network`) is containerlab's management network: reused as it is, never recreated or deleted,
`eth0` of every node. A node's interfaces on data networks are `eth1`..`ethN`, allocated once per attachment and
stored in `endpoint_allocations`; the bridge-side ends are `l<id>`.

Because the lab is converged to the database, a change made to the database of the **active** topology (for example
`POST /topologies/{t}/daemons/{d}/networks`, which is database-only) is applied to the running lab by the next
reconcile, within 30 seconds, instead of waiting for the next activate.

### Permanent deletion

`DELETE /topologies/{name}` tears down the live lab before deleting its rows. A
teardown error leaves the definition available for recovery. Deleting a daemon
also removes its container; deleting BGP sessions removes stored peers and live
neighbors. Pause/teardown still preserve definitions for later activation.
The December 5 fixes and the eight-step live UI result are recorded in
[backend parity record](validation/backend-parity.md#full-reboot-2026-12-05).

### Surviving crashes and reboots

Docker's `restart: unless-stopped` re-attaches a restarted container's own networks, but a restarted containerlab node
loses its data links. Lab nodes therefore get `restart-policy: no`, and the manager **reconciles at boot and every 30
seconds**: it removes lab containers that exited (containerlab cannot reconcile a stopped node), then applies, which
re-creates them with their links, re-adds links a restarted node lost, and re-attaches networks Docker owns (below).

A node the reconcile re-creates or re-links comes back with what its image gives it and nothing else, so the reconcile
also names those nodes to the manager, which applies their configuration again: `reset_networking` for daemons and hosts
(addresses, GRE, BGP sessions with their update-source, routes, the remembered BMP session, NetFlow export) and the IPsec
links that end on them. The daemons' own restore at start uses the peer rows' ASN and address, so FRR sessions over a data
network come back without waiting for that.

## Differences from the Docker backend

Each is asserted by a test.

| Row | Difference |
| --- | --- |
| C-1 | Nodes also carry the label `netstream.api_port` (the Docker path never set it, though a reader needs it). |
| C-12 | `restart-policy: no` and the reconcile loop, instead of Docker's restart policy. |
| C-13 | Daemons get `CONTAINER_API_URL=http://container-manager:5000` (the default `host.docker.internal` does not resolve on Linux). |
| C-2 | The host loopback is applied by `ip addr replace` after start, not in the container command. |
| N-8, N-10 | Data-network addresses come from the database (first free address when none is given) and interface names are stable. |
| T-1 | Activating the running topology converges it and leaves unchanged nodes alone; `POST /topologies/{t}/activate?force_recreate=true` recreates every node. The Docker backend always recreates every node. |
| T-2 | A paused topology (`POST /topologies/{t}/stop`) has its nodes removed, because containerlab cannot re-wire a stopped node and the reconcile loop would restart it; definitions stay and activate re-creates the nodes with the same names, addresses and ports. |
| C-4 | A host's data-network membership is recorded when it is connected, so a restarted host gets its data address back (the Docker path records daemons only). |
| N-4 | A node's management address is the database address, set by containerlab. |
| M-2 | Taps on networks the lab wired are sidecar nodes of the lab (`network-mode: container:<target>`, recreated with their target). Taps on the management network keep using the Docker-run code. |

## External networks (the physical LAN)

An external network puts lab nodes on the physical LAN. Two drivers:

* **ipvlan (the Wi-Fi path, and the default on hosts without a wired NIC).** Wi-Fi allows one MAC per station, so
  macvlan cannot work there; ipvlan in L2 mode can. containerlab has no ipvlan link type, so the manager creates the
  Docker ipvlan network (`parent` = the Wi-Fi interface, the LAN's subnet and gateway) and attaches nodes with
  `docker network connect`, giving the interface the name taken from the same allocator as the containerlab links
  (without that, Docker's own `eth1` clashes with a containerlab link). containerlab does not know about these
  attachments and a recreated node loses them, so the reconcile step re-attaches them. The attachment is recorded in
  `daemon_networks`/`host_networks` and `endpoint_allocations` (`via = docker`).
  Create one with `POST /topologies/{t}/external_networks` (`"driver": "ipvlan", "parent_interface": "wlp1s0"`) and
  connect nodes with `POST /containers/{c}/networks/{n}/connect`. Give each node an unused LAN address.
  **The host itself cannot reach its own ipvlan children** (a kernel rule, the same as macvlan); other LAN devices can.
* **macvlan (a host with a wired NIC).** Rendered as a native containerlab link (`type: macvlan`, `host-interface`, bridge
  mode, MTU 1500) behind the existing `driver` field. This path is covered by unit tests and the topology schema; it is
  not exercised live because the lab host has no wired NIC.

The `bridge` driver is an ordinary lab network.

## Fallbacks kept in code

The Docker SDK paths that remain inside the containerlab backend are few and deliberate: creating and removing the
networks, the management-network `container_ip` change, ipvlan attachment, taps on the management network, and
`stop` for pausing. If containerlab misbehaves, `TOPOLOGY_BACKEND=docker` is the rollback.

## macOS

containerlab needs a Linux kernel, so macOS (Docker Desktop) keeps `TOPOLOGY_BACKEND=docker`. The compose override that
mounts the lab directory is only used with `TOPOLOGY_BACKEND=containerlab`.

## The lab host

`make lab-host` (`ansible/lab-host.yml`) sets up a Linux host: the pinned containerlab `.deb` (checksum-verified,
held), the kernel modules and sysctls, the labs directory (`~/ntt-labs`, the user's own) with the interface-wait
wrapper in its `support/`, and the runner image. The labs directory lives under the home, not `/srv`, because
Ubuntu's Docker is the snap, which can bind-mount only paths under home; `NTT_LABS_DIR` overrides it everywhere
(the play, compose, the doctor, `make`), and it must be the same absolute path on the host, in the manager and in
the runner. `make clab-doctor` reports what is missing. The version is pinned (0.83.0): `deploy`'s reconcile is
young, so upgrade by changing the pin after the live suite passes (`services/api-container/tests/live`,
[backend parity record](validation/backend-parity.md)).

## Operating it by hand

The host binary is installed for looking, not for changing a lab the manager owns:

```bash
containerlab inspect --all
containerlab inspect --name ntt_<topology> --format json
containerlab inspect interfaces --name ntt_<topology>
```

The manager's view of a lab: `NTT_LABS_DIR/ntt_<topology>/ntt_<topology>.clab.yml` is what it applied last, and
`clab_lab_state` in the database holds the hash, the last plan and the last error.

Not in scope here: link impairments, `containerlab capture` and `graph` (all available on the host), and a second lab
host.
