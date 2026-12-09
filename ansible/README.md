# Linux lab and tunnel provisioning

Provision the BGP/containerlab host, the optional RDMA runtime, or external GRE tunnel endpoints. Run the tunnel commands below from `ansible/`; run `make` targets from the repository root.

## Prerequisites

- Ansible installed on your control machine
- SSH access to target hosts
- sudo/root access on target hosts

## Quick Start

```bash
# Configure the Pi as a tunnel endpoint
ansible-playbook -i inventory.yml configure_tunnel_endpoint.yml

# With custom tunnel IPs
ansible-playbook -i inventory.yml configure_tunnel_endpoint.yml \
  -e tunnel_remote_ip=10.0.0.1 \
  -e tunnel_inner_ip=172.31.0.2

# Teardown the tunnel
ansible-playbook -i inventory.yml teardown_tunnel.yml
```

## Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `tunnel_name` | `gre-netstream` | Name of the GRE tunnel interface |
| `tunnel_local_ip` | `10.0.0.2` | Local IP for GRE outer header (Pi's eth0) |
| `tunnel_remote_ip` | `10.0.0.1` | Remote IP for GRE outer header (mini-pc dongle0) |
| `tunnel_inner_ip` | `172.31.0.2` | IP assigned to tunnel interface |
| `tunnel_inner_prefix` | `30` | Subnet prefix for tunnel network |
| `gre_key` | (none) | Optional GRE key for tunnel identification |

## Network Layout

```
┌─────────────────┐         GRE Tunnel          ┌─────────────────┐
│   mini-pc       │      172.31.0.0/30          │  Raspberry Pi   │
│                 │                              │                 │
│  ┌───────────┐  │                              │                 │
│  │ host1     │  │                              │                 │
│  │ container │──┼──────────────────────────────┼─────────────────│
│  │172.31.0.1 │  │     dongle0      eth0        │  172.31.0.2     │
│  └───────────┘  │     10.0.0.1 ── 10.0.0.2     │                 │
│                 │        (physical link)        │                 │
└─────────────────┘                              └─────────────────┘
```

## Lab host: `lab-host.yml`

Installs prerequisites and Docker only when missing, a pinned checksum-verified
containerlab `.deb`, kernel modules/sysctls, the runner image, Node 26 and
corepack. The checkout is fast-forwarded when possible; another origin or a
diverged history is moved aside rather than deleted. The lab directory defaults
to `~/ntt-labs`, compatible with the existing snap Docker host's bind mounts.
See [the playbook](lab-host.yml) for the authoritative versions and settings.

The user and password come from the environment, never from the repo:

```bash
set -a; . ~/secrets/mini-pc.env; set +a   # MINI_PC_USER, MINI_PC_PASSWORD
make lab-host                              # ansible-playbook -i ansible/inventory.yml ansible/lab-host.yml
```

`./check.sh ansible` runs `ansible-playbook --syntax-check` and `ansible-lint`
over the playbooks.

## Optional RDMA runtime: `rdma-host.yml`

`make rdma-provision` builds and installs the Go agent and CLI, endpoint image
sources, C examples and guarded lifecycle helpers. It requires an existing Ubuntu
Docker host in the `lab_host` inventory group. `RDMA_BACKEND=containerlab` selects
the experimental host-networked clab endpoints; Docker is the RDMA default,
independent of the BGP topology backend.

Provisioning loads `rdma_rxe`/`rdma_ucm` and sets host-wide `accept_local=1` and
`rp_filter=0`. It starts the agent, but fabric creation is explicit through
`sudo rdma-lab-up`. The agent defaults to loopback port 8080; configure the exact
trusted browser origins and the UI proxy's private access path. Stop the fabric
before changing endpoint count, subnet, bridge or payload directory.

[RDMA setup, ownership, live validation and teardown](../docs/rdma.md) covers the
commands and limitations. [BGP/containerlab setup](../docs/containerlab.md)
covers `make lab-host` and `make clab-doctor`; it has a separate ownership model.
