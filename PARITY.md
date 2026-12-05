# Parity of the two topology backends

Status of every row of the parity matrix (the design's section 1; the rows are explained in
[docs/containerlab.md](docs/containerlab.md)) on the lab host, run on 2026-12-05 against a live stack:

```bash
NTT_LIVE=1 NTT_BACKEND=docker       NTT_API=http://localhost:5010 pytest api-container/tests/live -k "not prototypes"
NTT_LIVE=1 NTT_BACKEND=containerlab NTT_API=http://localhost:5010 pytest api-container/tests/live -k "not prototypes"
NTT_LIVE=1 pytest api-container/tests/live/test_prototypes.py          # the backend on throwaway labs, no stack needed
```

| Run | Result |
| --- | --- |
| Docker backend (the baseline, run first) | 25 passed, 2 skipped (the two containerlab-only activate tests) |
| containerlab backend | 27 passed |
| Prototypes P1, P2, P3, P5 (repair), P8, P9, P12, P13 (10 cycles) | 7 passed |

Legend: **pass** = a live test passes on both backends (or on the one named), **delta** = the backends differ on purpose
and the test asserts each side, **unit** = covered by unit tests only, **manual** = looked at by hand, **not run** = no
test and no observation yet, **n/a** = unchanged code or out of scope.

The rows the Docker run did not satisfy as written were baseline behaviours, recorded as deltas rather than fixed:
the Docker path leaves a daemon with an address Docker chose on the management network (N-4) and does not record a
host's data-network membership when it is connected (so a restarted host comes back on the management network only, C-4).

## Rows

| Row | Result | Test or note |
| --- | --- | --- |
| N-1 create network | pass | `test_N1`; containerlab: the Linux bridge has the fixed `nb<hash>` name |
| N-2 delete network | pass | `test_N2` (refused with members). Needed a backend hook: members are not Docker endpoints |
| N-3 list networks | pass | `test_N3` |
| N-4 management network | pass, delta | `test_N4_management_address`: containerlab gives the database address; Docker gives one it chose. Names and the monitoring collector are reachable from nodes on both (`test_N4_M3_M4`) |
| N-5 external network | pass (ipvlan), unit (macvlan) | `test_external.py`: ipvlan over Wi-Fi attaches two nodes, they reach each other, and a recreated node gets the network back. **Observed from the owner's Mac** (same LAN): `ping 192.168.50.245`, a containerlab node on the ipvlan network, answered 3/3. macvlan is a containerlab link, covered by the renderer's golden/schema tests only: the host has no wired NIC and will not get one |
| N-6 attach/detach | pass | `test_N6_attach_and_detach_leave_other_nodes_alone`, `test_N6_N8_N10` |
| N-7 secondary IPs | pass | `test_N7` |
| N-8 address on a data network | pass, delta | `test_N6_N8_N10`; the database is the address authority |
| N-9 cleanup-ips | not run | unchanged code path |
| N-10 interface names | pass, delta | stable `ethN` from `endpoint_allocations` (unit tests) |
| C-1 daemon spec | pass, delta | `test_C1`: restart policy, `netstream.api_port`, `CONTAINER_API_URL` asserted per backend |
| C-2 host spec | pass, delta | `test_C2` |
| C-3 start | pass | `test_C3` (a running daemon is untouched) |
| C-4 stop | pass, delta | `test_C4`; containerlab restores the host's data address, Docker does not |
| C-5 delete, C-6 update | unit | `test_clab_backend` (`remove_node`), `test_broken_paths` (`update_daemon`); no live test |
| C-7 reset-networking | pass | used by `test_R1` (BGP sessions restored from the database) |
| C-8 list shapes | pass | `test_C8`, `test_N6_N8_N10` (data networks listed from the node) |
| C-9 exec | pass | `test_C9` |
| C-10 suggestions | pass | `test_C10` |
| C-11 sync | not run | the sync code only adds associations; it never removes the backend's |
| C-12 crash and reboot | pass (repair), not run (reboot) | `test_P5_C12`: an exited node and a node restarted by Docker (data links lost) are repaired by the next apply, which the 30-second loop runs. A host reboot was not tried |
| C-13 callbacks | pass | daemons reach `container-manager:5000` (manager log); asserted in `test_C1` |
| C-14 images | manual | `make build-images` built all images on the host; `netflow-tap` added to bake and compose |
| T-1 activate | pass, delta | `test_T1_activating_the_running_topology_changes_nothing`, `test_T1_force_recreate` (containerlab only; Docker always recreates) |
| T-2 stop | pass, delta | `test_T2`: containerlab removes the nodes (a stopped node cannot be re-wired), activate re-creates them |
| T-3 reset | pass | `test_T3` (the definition survives: the Q9 fix) |
| T-4 topology CRUD | pass | `test_T4` |
| T-5 unified nodes | n/a | unchanged |
| T-6 lab topology | unit | `test_lab_topology_lists_the_data_networks_the_backend_wired` |
| T-7 restore | unit | `restore_lab_from_db` works again (`test_restore_lab_from_db_recreates_what_is_missing`); no live test |
| T-8 persistence | pass | the live runs used the manager's own volume and migrations |
| T-9 missing UI endpoints | n/a | left absent on purpose |
| T-10 live edits leave others alone | pass | `test_T10`, `test_N6_attach_and_detach...`, `test_P3_apply_touches_only_what_changed` |
| O-1 GRE | pass | `test_O1` |
| O-2 GRE link model | n/a | database only |
| O-3 IPsec, O-4 IPsec links | not run | unchanged exec path; the host modules are in the playbook but not loaded yet |
| O-5 external nodes and the Pi | n/a | the Pi path is physical and needs a wired NIC |
| M-1 NetFlow export | not run | unchanged exec path |
| M-2 taps | pass | `test_M2` (both backends), `test_P8` (a sidecar node follows its target and leaves it alone) |
| M-3 BMP | not run | the monitoring service is on the management network as before; reachability asserted in `test_N4_M3_M4` |
| M-4 reachability | pass | `test_N4_M3_M4`, `test_M4` |
| M-5 names | pass | `test_N4_M3_M4` (the manager resolves a node's name) |
| M-6 proxies | pass | `test_M6` (HTTP proxy); WebSocket relays not run |
| M-7 services, M-8 NetKnight tests | not run | unchanged; the UI was not driven |
| R-1 BGP sessions | pass | `test_R1` (Established over the transit network on both backends) |
| R-2 to R-10 | not run | daemon-internal behaviour, independent of how containers are created |
| H-1 macOS | not run | needs a Mac with Docker Desktop on the Docker backend; nothing in the Docker path changed except as listed in the commits |
| H-2 make targets | manual | `make clab-doctor` ran on the host and reports exactly what the playbook still has to install; `make up` refuses to start the containerlab backend until it is satisfied |
| H-3 multi-host UI | n/a | unchanged |

## Not checked by hand

The UI against the live lab (topology page, BMP and NetFlow pages, the network-testing page) was not driven: no browser
session was available. The checks above go through the same HTTP API the UI calls.
