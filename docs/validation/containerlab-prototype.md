# containerlab spike: what the lab host showed

Experiments from the design's prototype list (P1 to P13), run by hand on the lab host (Ubuntu 24.04, Docker 29.10 from
the `docker.io` package, containerlab 0.83.0 through the runner image) before the backend was written, and then
repeated as the `live` tests in `services/api-container/tests/live/` (`test_prototypes.py`). Where a result changed the design,
the code says so.

| # | Question | Result |
| --- | --- | --- |
| P9 | Does the runner container work with Docker 29.10? | Yes, with changes. The image has no entrypoint (`Cmd` is `containerlab help`), so the command is `containerlab deploy ...`. `-v /var/lib/docker/containers` fails on this host (the daemon's data root is elsewhere); it is not needed, nor is `/etc/hosts` (containerlab then edits the runner's own file). The lab directory is mounted at the same absolute path. `destroy` leaves no netns symlink or bridge port behind. |
| P1 | Can `deploy` add a bridge node, nodes and links to a running lab without touching the others? | Yes. Adding a third node and its link left the first two containers' ids and start times unchanged; the bridge port appeared (`bridge link`), traffic passed, MTU 1500. A second `deploy` of an unchanged file prints "no changes". |
| P2 | Management network reuse with `prefix: ""` and static `mgmt-ipv4`? | Yes. `netstream_lab_builder_network` is reused as it is, nodes get their static addresses, `destroy --keep-mgmt-net` leaves the network (and the compose containers on it) alone. |
| P3 | Exact `deploy` semantics | Changing `env` of one node recreates only that node (`config drift: Env`). Changing only `labels` is silently not applied. `docker rm -f` of a node: the next `deploy` adds it back with its links. **A stopped (exited) node makes `deploy` fail** ("cannot be reconciled ... Stopped"); removing the exited container first lets `deploy` re-create it and re-add the link of any node that restarted. A node restarted by Docker has lost its data links. `--dry-run --format json` prints a JSON object on stdout: `dry-run`, `deployed-lab`, `added-nodes`, `deleted-nodes`, `recreated-nodes`, `started-nodes`, `added-links`, `deleted-endpoints`, `restarted-nodes`, and `node-change-reasons` when something is recreated; the log goes to stderr. |
| P4 | State of the data interfaces | Links come up with MTU 1500 (as rendered). Addresses are not set (`ipv4:` is not implemented for kind `linux`): the manager sets them by exec. |
| P5 | Lifecycle | `apply` does not start or re-wire a stopped node (see P3). The reconcile step therefore removes exited lab containers and then applies. A paused topology (`POST /topologies/{n}/stop`, Docker `stop`) resumes by the same path: the nodes are re-created, with the same names, addresses and ports. `containerlab stop/start` is not used (not supported for bridge nodes). |
| P6 | macvlan link | Not testable on this host: it has no wired NIC and macvlan does not work on Wi-Fi. The link rendering is covered by unit tests and the schema. See "External networks" in [containerlab.md](../containerlab.md). |
| P6' | ipvlan over Wi-Fi (the replacement for the external-network feature) | Works. A Docker ipvlan (L2) network on `wlp1s0` with the LAN's subnet gives a container a LAN address that another LAN device answers ping from. The host itself cannot reach its own ipvlan children (kernel rule). |
| P8 | Tap sidecar as a lab node (`network-mode: container:<target>`) | Works. The sidecar is added and removed by `deploy`; when the target is recreated the sidecar is recreated with it ("network-mode target recreated"); removing the sidecar leaves the target alone. The reference pages that call this unsupported are out of date for 0.83. |
| P10 | Names | With `prefix: ""` the container name is the node name, resolvable on the shared management network as before. |
| P12 | Concurrency | `deploy` calls are serialised per topology inside the manager (a lock) and an unchanged topology skips the runner. `test_P12` runs two applies at once: both finish without error and the lab converges (a third apply is a no-op). Killing the runner mid-apply was not tried; the next apply converges whatever state was left (that is how an exited node is repaired), and a failed apply records its error and is retried by the reconcile loop. |
| P13 | Soak | `test_P13` ran 10 add/remove cycles of a node (`NTT_SOAK_CYCLES`; the design asked for 50, not run): exactly the expected containers and one data link remain. |
| new | `docker network connect` on a node that has containerlab links | **Clashes**: Docker names the new interface `eth1` and the link already has it ("error renaming interface to eth1: file exists", leaving a stray veth). Fixed by passing the interface name explicitly (`driver_opt com.docker.network.endpoint.ifname`, Docker 28 and later), chosen by the same allocator that names the containerlab links. |
| new | Does Docker's attachment survive a recreate? | No: a recreated node loses networks Docker attached, which containerlab does not know. `deploy` does not touch them otherwise. The reconcile step re-attaches. |

Not run: P5's host reboot, P7's IPsec pair between two `frr-unified` nodes (GRE is in the parity suite; IPsec uses the
same exec path as on the Docker backend), the 50-cycle soak, and killing the runner mid-apply.

Other findings on the way:

* The management network's row has to exist for daemon and host rows to reference it (foreign key); the UI syncs it from
  Docker. The Docker backend's topology teardown used to remove that row's network and disconnect the manager from it
  (fixed).
* The Docker-run daemon image starts its API only after `pip install`; the parity suite repeats `reset-networking` until a
  BGP session establishes, as the UI does.
