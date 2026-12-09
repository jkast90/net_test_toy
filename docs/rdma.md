# RDMA workspace

**net_test_toy is the maintained home for RDMA.** The standalone
[rdma_testing repository](https://github.com/jkast90/rdma_testing) was retired on
2026-12-08 and archived for historical reference. Use this guide for current setup
and [net_test_toy issues](https://github.com/jkast90/net_test_toy/issues) for bugs
and feature requests; future fixes are not backported to the standalone lab.

The **RDMA** navigation item opens the imported SoftRoCE lab inside net_test_toy.
It includes fabric inspection, two-sided and one-sided benchmarks, latency,
incast, continuous load, impairment, hardware counters, queue-pair failures,
ECN experiments, tuning, and the optional cEOS router view.

![Fabric and endpoint controls](images/rdma-fabric-dark.png)

![Streaming benchmark output and comparison](images/rdma-benchmarks-dark.png)

<details>
<summary>Light mode screenshots</summary>

![Fabric and endpoint controls in light mode](images/rdma-fabric-light.png)

![Streaming benchmark output and comparison in light mode](images/rdma-benchmarks-light.png)

</details>

These screenshots use **documentation fixtures**, labeled inside each image.
The pictured rates illustrate the UI; they are not measurements of this host.

The RDMA workspace, main navigation, footer, and menus share one light/dark
preference. Either theme control updates the whole page, and the choice survives
reloads. RDMA uses a slate/cyan palette; other routes retain the selected app
palette. Labels, status colors, controls, and keyboard focus are tuned for both
modes.

## Runtime boundary

```mermaid
flowchart LR
  UI[net_test_toy UI /rdma] -->|/api/rdma · HTTP and SSE| Proxy[UI server proxy]
  Proxy -->|/api| Agent[Linux RDMA Go agent]
  Agent -->|docker exec · verbs tools| Endpoints[RDMA endpoint containers]
  Agent -->|rdma · tc · sysfs| RXE[Host SoftRoCE devices]
  Endpoints --> RXE
  RXE --> Veth[Host veth pairs and RDMA bridge]
  Clab[Optional containerlab] -->|container lifecycle| Endpoints
```

This is one native UI with a specialized Linux agent. RDMA operations affect a
single dedicated RDMA fabric, **not the currently selected BGP topology**.
The container-manager database and its reconcile loop do not own these endpoints.
They carry `io.net-test-toy.rdma=owned`, not the BGP topology's `netstream.*` labels.
Changing the Container Manager selector does not change the RDMA agent target;
configure that server-side with `RDMA_API_URL`.

| RDMA backend | Owns containers | Owns RXE devices and links | Network namespace |
| --- | --- | --- | --- |
| `docker` (default) | RDMA helper via Docker | RDMA helper | Linux host |
| `containerlab` (experimental) | Pinned containerlab 0.83.0, lab `ntt_rdma` | RDMA helper | Linux host |

Containerlab's [host network mode](https://containerlab.dev/manual/nodes/#network-mode)
is usable here. It does not supply or emulate RDMA devices. The generated topology
therefore contains host-networked `linux` nodes, device/source binds, and no data
links. The kernel owns the RXE devices and the helper owns their bridge/veths.
The clab path uses privileged endpoint containers; the Docker path uses explicit
capabilities and device cgroup rules. Both use the same endpoint image with tini.

The source lab targets Ubuntu's 6.8 kernel. Its per-container RXE path is not
assumed to work; kernel support has evolved since then. The upstream
[RXE namespace patch discussion](https://www.mail-archive.com/linux-kselftest%40vger.kernel.org/msg24089.html)
explains the older socket-namespace constraint. Prove the actual installed kernel
before attempting an isolated namespace design. This integration deliberately
uses the source lab's host-namespace model under both backends.

SoftRoCE measures software RDMA behavior, not RNIC line rate, PFC, GPUDirect, or
DCQCN. ECN rules are restricted to the RDMA endpoint interfaces and removed
on rebuild/teardown; other interfaces are not marked. The congestion view explicitly reports that SoftRoCE does not implement
the hardware congestion reaction.

## Set up the optional Linux runtime

An existing Ubuntu Docker host is required. The playbook does not install or
replace Docker and does not activate a BGP topology. macOS needs a Linux host or
VM; Docker Desktop alone is not assumed to provide `rdma_rxe`.

Using the repository's existing inventory and credentials:

```sh
# amd64 lab host; build the agent, install prerequisites/helpers, start the agent
make rdma-provision

# Opt into containerlab after make lab-host has installed its pinned version
make rdma-provision RDMA_BACKEND=containerlab

# A different inventory or arm64 Linux VM
make rdma-provision RDMA_GOARCH=arm64 RDMA_INVENTORY=/path/to/inventory.yml
```

The inventory must contain a `lab_host` group. `RDMA_ANSIBLE_ARGS` passes extra
Ansible arguments (for example `--limit` or `-e`). Provisioning installs the
running kernel's extra modules, loads `rdma_rxe`/`rdma_ucm`, and sets
`net.ipv4.conf.all.accept_local=1` and `net.ipv4.conf.all.rp_filter=0` for local
RoCE traffic. These are host-wide settings. Payload files live under the login
user's `~/ntt-rdma`, suitable for the existing host's snap Docker bind paths.

On that Linux host, run explicitly:

```sh
sudo rdma-lab-doctor       # prerequisites only, read-only
sudo rdma-lab-up           # build/update endpoint image; create the fabric
sudo rdma-lab-smoke        # active, bounded SEND/WRITE/READ checks, with lab idle
sudo rdma-lab-status
```

Setup also sets `arp_ignore=1` on the RDMA bridge and endpoint interfaces.
With every endpoint IP in one host namespace, the default ARP behavior lets the
bridge answer for another interface's IP. That can resolve a peer to the bridge
MAC and stall verbs traffic after a rebuild. These settings affect only the
new RDMA interfaces; see the [kernel ARP settings](https://docs.kernel.org/networking/ip-sysctl.html#arp-ignore-integer).

The default is four endpoints on `10.55.0.0/24`, `rdma-a` through `rdma-d`, devices
`rxe_a` through `rxe_d`, and bridge `rdma-br0`. Ensure that subnet is unused.
Bring the fabric down **before changing** its endpoint count, subnet, bridge, or
payload directory. Endpoint count can be 2..26. Existing unowned containers,
links, or RXE devices cause an ownership error before cleanup; move or explicitly
retire the standalone lab before adopting its names. Do not relabel unrelated
resources to bypass the check.

The Go API runs as `ntt-rdma-api.service`. It defaults to `127.0.0.1:8080` and has
no authentication: keep it on a private lab path. For a local UI dev server,
forward the agent's port:

```sh
ssh -N -L 8080:127.0.0.1:8080 <lab-host>
# In another terminal, from ui-net-test-toy/ui:
RDMA_API_URL=http://127.0.0.1:8080 yarn dev
```

Browser requests are checked against an exact origin allowlist before any
mutation or CORS preflight. The defaults are `http://localhost:3000` and
`http://127.0.0.1:3000`. When using another UI hostname, port, or HTTPS, provision
with `RDMA_ANSIBLE_ARGS='-e rdma_api_origins=https://your-ui-host'` (comma-separated
origins are supported), or pass `-origins` when starting the agent manually.
The proxy forwards the browser's Origin; do not strip or replace it. Native CLI
requests without Origin remain supported. This protects the browser boundary;
it does not authenticate network clients, so the agent still needs a private path.

For the Compose UI, `RDMA_API_URL` defaults to `http://host.docker.internal:8080`
with the host-gateway mapping. A host-loopback listener is not reachable from
that Linux container. Set `rdma_api_address` to a reachable **private host
address** and `RDMA_API_URL` to the matching URL, or provide a tunnel reachable
from the UI container. The browser always calls its own `/api/rdma/` origin.
For static nginx hosting, edit the `/api/rdma/` upstream in the shipped nginx
config to reach the private agent; its default is `127.0.0.1:8080`. Buffering is
disabled and the read timeout permits SSE benchmark streams.

Benchmark results include optional host CPU deltas from `/proc/stat` and
bandwidth per busy core. A `busyPct` of 100 means one occupied core, not the
whole VM. Other host work contributes to these deltas; they are not per-process
CPU attribution.

## Experiment lifecycle

The CLI and every mutating shell helper perform the same ownership preflight as
the API. CLI overrides must match the installed helper configuration before a
mutation is allowed. The routed helper separately labels its router and records
ownership; it refuses existing unowned routed containers, devices, and links.

Benchmark cleanup is restricted to perftest's reserved `18xxx` ports, while
continuous load uses `19xxx`. The endpoint image explicitly installs `procps`
for process inspection and cleanup; setup rebuilds changed image layers. Starting/stopping one does not kill the other.
Failed or cancelled load startup and explicit stops use bounded cleanup that
survives caller cancellation; a queued stop starts that budget after acquiring
the operation lock. Benchmark shell helpers clean up on client failure and
interruption, including while the client is blocked.
Load status discovers current perftest processes inside the endpoint containers,
so CLI exit and agent restart do not lose the active-flow record. Failed reads
or incomplete flows are shown as unverified, rather than silently idle. Reported
load throughput is an estimate from device packet counters and includes other
traffic on the same device; use an isolated benchmark for a measurement.
`rdma-lab-load` delegates to the installed Go CLI; use `make rdma-provision`
to install both binaries and helpers.

The benchmark runner and its history stay mounted across RDMA workspace tabs.
All three experiment surfaces pause fabric polling during measurements.
Cancel stops the entire Fabric preset before its next mutation; a failed result
stays visible in the comparison/history while later steps are stopped. Tuning shows each
streamed point, with errors displayed as failures and gaps rather than zero-rate
measurements. Missing verbs-device inspection marks an endpoint degraded. Missing device
counters show unavailable, and an entirely failed tuning sweep keeps a finite
chart scale with no fabricated data points.

For the optional router, import a locally obtained cEOS tarball on the Linux host:

```sh
sudo docker import /path/to/ceos.tar ceosimage:4.35.1F
sudo rdma-lab-routed up
sudo rdma-lab-routed status
sudo rdma-lab-routed down
```

Use the configured `ceos_image` tag if overridden. These helpers create a separate
routed experiment; they do not adopt a BGP topology's router.

## Verify and recover

`rdma-lab-doctor` checks the Linux kernel modules, CM device, sysctls, local
Docker access, and the pinned clab version when selected. It does not declare
the fabric healthy merely because Docker or ICMP works.

`rdma-lab-up` checks device access using `ibv_devinfo` inside every endpoint.
`rdma-lab-smoke` runs 1,000 iterations with 64 KiB messages for SEND, WRITE, and
READ, each capped at 45 seconds. It requires a positive perftest result and
advancing RDMA **and veth transmit** counters on both endpoints. It cleans up
its benchmark processes even on failure. Run it with no other benchmark/load.

```sh
sudo rdma-lab-down          # only this RDMA fabric
# Then reprovision with RDMA_BACKEND=docker and run up/smoke for the fallback.
```

Teardown uses the last applied clab file even if the next provisioning selected
Docker, then removes owned devices, veths, bridge, and its bridge-specific
forwarding rule. It leaves the BGP lab, installed packages, agent service, and
host sysctls in place. To retire the agent, disable `ntt-rdma-api.service`.
Do not remove host sysctls without checking whether another lab relies on them.

## Initial live validation — 2026-12-08

An isolated two-endpoint trial ran in the existing ARM64 Lima VM (4 CPUs,
Ubuntu kernel `6.8.0-138-generic`, Docker `29.7.2`, containerlab `0.83.0`).
It used `ntt-rdma-a/b`, `rxe_ntt_a/b`, bridge `ntt-rdma-br`, and
`10.254.239.0/24`, leaving the standalone `rdma-a..d` containers untouched.
The endpoint image was built from this repository and both C verbs examples
compiled with `-Wall -Wextra`.

| Backend | SEND average | WRITE average | READ average | Proof |
| --- | ---: | ---: | ---: | --- |
| Docker | 3.25 Gb/s | 3.19 Gb/s | 2.57 Gb/s | 1,000 completed iterations, positive results, both RDMA and veth TX counters advance |
| Containerlab | 3.51 Gb/s | 3.22 Gb/s | 2.57 Gb/s | Same checks |

These are short **compatibility smoke runs**, not a backend performance comparison.
They validate host-networked SoftRoCE, not per-container RXE namespaces or real
RNICs. Initial duration-based SEND returned zero work, and a subsequent rebuild
exposed ARP flux; the final smoke check rejects zero work and the setup now
restricts ARP replies to the interface owning the IP.

The clab-to-Docker transition and final clab teardown succeeded. Final inspection
showed no trial containers, RXE devices, veths, bridge, or clab management network.
The original containers remained stopped. Live BGP topology integration, snap
Docker, multi-host RDMA, and the imported cEOS/congestion/chaos/tuning experiments
were not exercised in this trial. The browser screenshots remain fixture-backed.

## Post-review live validation — 2026-12-08

The corrected working tree was tested again on the ARM64 Lima VM with Ubuntu
kernel `6.8.0-138-generic`, Docker `29.7.2` and checksum-verified containerlab
`0.83.0`. Four endpoints used `10.254.239.0/24` and bridge `ntt-rdma-br`.
A temporary Docker daemon with separate storage/socket and disabled firewall
management kept the existing standalone containers intact. The image was built
from this checkout, including `procps`. A trial-only Docker launcher added
`--network host` to image builds because that daemon had no default bridge;
all other Docker operations, Go binaries and rendered helpers were unchanged.
The existing VM prerequisites were reused; this was not an Ansible provision run.

| Backend | SEND average | WRITE average | READ average |
| --- | ---: | ---: | ---: |
| Containerlab, four endpoints | 3.59 Gb/s | 3.26 Gb/s | 1.92 Gb/s |
| Docker, four endpoints | 3.36 Gb/s | 3.62 Gb/s | 3.01 Gb/s |

Each smoke result completed 1,000 iterations of 64 KiB messages and advanced
both endpoints' RDMA and veth transmit counters. These short compatibility
checks are not a backend performance comparison. A separate five-second API
SEND benchmark completed 21,284 iterations at 3.72 Gb/s.

The live cleanup checks passed:

- `ps`, `pkill` and verbs access work in the built image; both C examples compile.
- Help/invalid lifecycle arguments preserve container IDs. Up/down refuse a
  real unowned container before replacing or deleting it. An untrusted Origin
  receives HTTP 403 before load starts.
- Fresh CLI invocations and an agent restart rediscover both active load pairs
  with unchanged process IDs. Real READ traffic reports a positive receive rate.
- An iteration-bounded WRITE benchmark completes while all load PIDs survive;
  stopping load preserves both active benchmark PIDs.
- With the real benchmark client stopped by `SIGSTOP`, terminating its shell
  helper removes both perftest processes in 0.21 seconds. A stopped client
  container also produces a visible execution failure and cleans its server.
- Interrupting CLI load startup or disconnecting its HTTP caller cleans the
  detached server. Disconnecting a benchmark stream cleans both endpoints.
  Disconnecting load-stop after its first cleanup exec still removes all flows.
- A separate **26-endpoint containerlab** run starts **25 incast flows**. A
  concurrent stop waits **38.62 seconds** behind startup, then removes every
  process, exercising the fresh cleanup timeout after lock acquisition.
- Containerlab and Docker teardown remove trial containers, RXE devices, veths,
  bridge, clab management network, ownership state and clab host/SSH entries.
  Original container IDs/states, original Docker networks and firewall rules
  match the saved baseline; packet counters naturally advanced.

The temporary agent/daemon were stopped, trial storage removed, and the VM
returned to its initial stopped state. Raw logs are transient local evidence;
this dated summary records the observed result. The browser screenshots still
use labeled fixtures. Snap Docker provisioning, physical RNICs, multi-host RDMA,
cEOS routing, congestion, chaos injection and tuning sweeps were not revalidated
by this run. BGP UI/reboot results remain the separate December 5 record in
[backend parity record](validation/backend-parity.md).

## Screenshots and checks

From `ui-net-test-toy/ui`:

```sh
yarn e2e e2e/rdma.spec.ts
RDMA_SCREENSHOTS=1 yarn e2e e2e/rdma.spec.ts  # writes docs/images/rdma-*.png
```

The browser test covers navigation, a healthy fabric, streamed benchmark output,
run comparisons, and an unavailable agent. It serves fixture APIs and WebSockets;
it does not mutate a Linux lab. The successful workflow fails on browser console
warnings/errors. From the repository root, `make rdma-check` covers Go race tests,
the generated wire contract, both shell backends at 2/4/26 endpoints, the pinned
containerlab topology schema, and the Dockerfile. `./check.sh ui` covers the
shared frontend.
