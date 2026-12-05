# Ansible Playbooks for External Tunnel Endpoints

Configure external devices (like a Raspberry Pi) as GRE tunnel endpoints for netstream topologies.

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

Sets up the Linux lab host (`lab_host` in `inventory.yml`, mini-pc.kast-dev.net)
declaratively, so nothing is installed there by hand: apt prerequisites,
Docker (installed only when missing, user in the `docker` group), containerlab
at `containerlab_version` from its apt repository with its kernel modules and
sysctls (`net.ipv4.ip_forward=1`, persisted), hadolint (pinned, checksum
verified), Node 26 through nvm with corepack enabled (Yarn 4; never npm
install here), and a fresh clone of this repo at `~/src/net_test_toy` (an
older clone is moved to `net_test_toy.old-<date>`, never deleted), with
`.env.local` and the dev certificates made. It ends by printing
`containerlab version`, `docker version` and `node -v`.

The user and password come from the environment, never from the repo:

```bash
set -a; . ~/secrets/mini-pc.env; set +a   # MINI_PC_USER, MINI_PC_PASSWORD
make lab-host                              # ansible-playbook -i ansible/inventory.yml ansible/lab-host.yml
```

`./check.sh ansible` runs `ansible-playbook --syntax-check` and `ansible-lint`
over the playbooks.

## The lab host

`lab-host.yml` sets up the Linux lab host (`make lab-host`; credentials from the environment, never the repo). It is
idempotent and installs, besides the tools the repo's checks use: the pinned containerlab `.deb` (checksum-verified and
held), the kernel modules and sysctls the lab uses (each listed with its reason in the playbook), the labs directory
(`~/ntt-labs`: under home because the snap Docker bind-mounts only paths there) and the
interface-wait wrapper the containerlab backend mounts into every node, the containerlab runner image, Node and
corepack for the UI, and a fast-forwarded clone of this repo at `~/src/net_test_toy` (a clone with another origin or a
diverged history is moved aside, never deleted). After it, `make clab-doctor` reports anything missing. See
[docs/containerlab.md](../docs/containerlab.md).
