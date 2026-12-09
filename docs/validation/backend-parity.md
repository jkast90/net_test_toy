# Parity of the two topology backends

Status of every row of the parity matrix (the design's section 1; the rows are explained in
[docs/containerlab.md](../containerlab.md)) on the lab host, run on 2026-12-05 against a live stack:

```bash
NTT_LIVE=1 NTT_BACKEND=docker       NTT_API=http://localhost:5010 pytest services/api-container/tests/live -k "not prototypes"
NTT_LIVE=1 NTT_BACKEND=containerlab NTT_API=http://localhost:5010 pytest services/api-container/tests/live -k "not prototypes"
NTT_LIVE=1 pytest services/api-container/tests/live/test_prototypes.py          # the backend on throwaway labs, no stack needed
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
| C-12 crash and reboot | pass (repair); reboot: partial (2026-12-05, by hand) | `test_P5_C12`: an exited node and a node restarted by Docker (data links lost) are repaired by the next apply, which the 30-second loop runs. **Host reboot of mini-pc with an active topology:** the compose stack came back by itself (restart policies), the manager's boot reconcile removed the exited nodes and re-created them with their data links and addresses 8 s after the manager started; GoBGP to FRR re-established on its own; **an FRR to FRR session over a data network did not** (see Findings, F-5). Timings below |
| C-13 callbacks | pass | daemons reach `container-manager:5000` (manager log); asserted in `test_C1` |
| C-14 images | manual | `make build-images` built all images on the host; `netflow-tap` added to bake and compose |
| T-1 activate | pass, delta | `test_T1_activating_the_running_topology_changes_nothing`, `test_T1_force_recreate` (containerlab only; Docker always recreates) |
| T-2 stop | pass, delta; manual 2026-12-05: pass | `test_T2`: containerlab removes the nodes (a stopped node cannot be re-wired), activate re-creates them. By hand: `POST /topologies/labcheck/stop` returned in 2 s, `docker ps -a` and `containerlab inspect --all` showed no lab nodes and no tap; `POST .../activate` returned in 27 s with all nodes and the tap back, same addresses, and the FRR/GoBGP sessions Established within about a minute (activate also reports six `bgp_peer` errors, F-4) |
| T-3 reset | pass | `test_T3` (the definition survives: the Q9 fix) |
| T-4 topology CRUD | pass | `test_T4` |
| T-5 unified nodes | n/a | unchanged |
| T-6 lab topology | unit | `test_lab_topology_lists_the_data_networks_the_backend_wired` |
| T-7 restore | unit | `restore_lab_from_db` works again (`test_restore_lab_from_db_recreates_what_is_missing`); no live test |
| T-8 persistence | pass | the live runs used the manager's own volume and migrations |
| T-9 missing UI endpoints | n/a, except `bmp/stats` | left absent on purpose, except `GET /bmp/stats`, which the BMP page calls: implemented in 2b600b2 from the BMP server's state (`total_peers`, `active_peers`, `total_routes`, `total_prefixes`, `messages_per_second` over the last 60 s, `last_update`: the fields of the UI's `BMPStats`, which the statistics pane shows one card each). Live 2026-12-05: `GET :5002/bmp/stats` answers 200 through the monitoring API. `bmp/messages`, `bmp/config`, `bmp/peers/{id}` and the NetFlow `analysis`, `timeseries`, `config`, `alerts` stay absent: no component calls them |
| T-10 live edits leave others alone | pass | `test_T10`, `test_N6_attach_and_detach...`, `test_P3_apply_touches_only_what_changed` |
| O-1 GRE | pass | `test_O1` |
| O-2 GRE link model | n/a | database only |
| O-3 IPsec, O-4 IPsec links | pass (manual 2026-12-05, after the fixes F-1 and F-2) | `tests/test_ipsec_manager.py` (unit). On the lab host: a link created through `/topologies/{t}/ipsec/links` and activated puts the ping in ESP (`ip -s xfrm state` counts it), BGP is Established over the VTI addresses, and deleting the link leaves nothing in the nodes; see "Fixes and the re-check" below. The first manual run had found the traffic going in clear (strongSwan's route in table 220), no SA within the 5 s `timeout`, and a delete that removed the row only |
| O-5 external nodes and the Pi | n/a | the Pi path is physical and needs a wired NIC |
| M-1 NetFlow export | pass (manual 2026-12-05) | Every frr/gobgp node runs `softflowd -i eth0 -n 192.168.70.20:2055 -v 5` from its entrypoint. 20 pings frr1 to frr2 appear in `GET :5002/netflow/flows` from both exporters (20 packets, 8560 bytes, protocol 1), and `GET /daemons/{d}/netflow` reports the exporter. `NETFLOW_COLLECTOR` is empty in the node environment; the collector address is discovered. Export is started by `reset_networking` when a node has none (activate, the reconcile's recovery) and ended flows reach the collector in about a minute, not five (F-8) |
| M-2 taps | pass (manual 2026-12-05: flows seen) | `test_M2` (both backends), `test_P8` (a sidecar node follows its target and leaves it alone). By hand: `POST /taps/create` on frr1/transit2; 40 pings over transit2 reached the collector as one flow (10.78.1.11 to 10.78.1.12, protocol 1, 42 packets, 21288 bytes) after the probe's 300 s ICMP timeout. The exporter address is the target node's (the tap shares its namespace). The tap was removed by pause and re-created by activate and by the boot reconcile |
| M-3 BMP | pass (manual 2026-12-05) | `POST /daemons/{d}/configure-bmp` on GoBGP and on FRR (auto-discovered address 192.168.70.20, and explicit): `GET :5002/bmp/peers` listed the three BGP peers and `/bmp/routes` the routes per peer, including GoBGP's advertised 198.51.100.0/24. The request is kept on the daemon row and applied again by `reset_networking`: after pause and activate `/bmp/peers` lists the peers with no manual call (F-6, fixed) |
| M-4 reachability | pass | `test_N4_M3_M4`, `test_M4` |
| M-5 names | pass | `test_N4_M3_M4` (the manager resolves a node's name) |
| M-6 proxies | pass | `test_M6` (HTTP proxy); WebSocket relays not run |
| M-7 services, M-8 NetKnight tests | not run | unchanged; the UI was not driven |
| R-1 BGP sessions | pass | `test_R1` (Established over the transit network on both backends) |
| R-2 to R-10 | not run | daemon-internal behaviour, independent of how containers are created |
| H-1 macOS | not run | needs a Mac with Docker Desktop on the Docker backend; nothing in the Docker path changed except as listed in the commits |
| H-2 make targets | manual | `make clab-doctor` ran on the host and reports exactly what the playbook still has to install; `make up` refuses to start the containerlab backend until it is satisfied |
| H-3 multi-host UI | n/a | unchanged |

## Manual run on the lab host (2026-12-05)

Driven over HTTP against `localhost:5010` and `:5002` on mini-pc (containerlab 0.83.0 backend), topology `labcheck`
(two FRR nodes and a GoBGP node on one bridge network `transit2`, 10.78.1.0/24), created and then deleted through the
API; the stack stayed running.

| Check | Result |
| --- | --- |
| 1 IPsec | **fail** at the first run (F-1 to F-3); **pass** after the fixes: IKEv2 and ESP between frr1 and frr2, the ping counted in `ip -s xfrm state`, BGP Established over the VTI addresses, and a delete that leaves nothing |
| 2 NetFlow export | pass (M-1, M-2); the TCP flow of a plain transfer needed five minutes (F-8, fixed) |
| 3 BMP | pass; was not persisted (F-6, fixed) |
| 4 Pause and activate | pass; activate reported `bgp_peer` errors (F-4, fixed: it returns none) |
| 5 Host reboot | partial: stack, nodes, links, addresses and the GoBGP session came back by themselves; the FRR to FRR session needed `reset-networking` (F-5, fixed and checked by removing a node; a full reboot was repeated with every feature active: see "Full reboot, 2026-12-05") |
| 6 UI endpoints, API level | all but 13 of the 68 GETs probed answer 200 with sane JSON (2 FRR 501s are by design); the 404s and one 405 are in F-7 |

**Reboot timings** (clock of the host; the command was issued at 17:09:23 UTC): kernel up 17:10:03 (+40 s); ssh answered
by +62 s (first poll that succeeded); the three compose containers started 17:10:23 (+60 s, by their restart
policies); the manager's boot reconcile removed the four exited lab containers and re-created them with links at
17:10:28 to 17:10:31 (+65 to +68 s, 8 s after the manager started); GoBGP to FRR Established about 17:10:52 (+89 s).
FRR to FRR over `transit2` was still Active after 5 minutes until `POST /daemons/{d}/reset-networking`, then
Established in 2 s. Nothing else needed a hand: containers, tap, data addresses and the management addresses were as before.

### Findings

* **F-1 IPsec traffic bypasses the tunnel.** `POST /topologies/{t}/ipsec/links` only stores the link; the tunnels are
  applied by activate (step 9, exec of `ipsec.conf` and a VTI). strongSwan then installs a route for the peer's tunnel
  address in table 220 (`172.31.50.2 via 10.78.1.12 dev eth1 table 220`), which beats the VTI route: pings answer at
  0.07 ms with `0 bytes_i/0 bytes_o` and an empty `ip xfrm state`, in clear over the underlay. `ipsec up` is also not
  done in time (the 5 s `timeout`), so no SA existed until `ipsec up` by hand (20 s). Flushing table 220 made the VTI
  carry the traffic (`252 bytes_i (3 pkts)`) and BGP on 172.31.50.1 and .2 reached Established. Setting
  `charon { install_routes = no }` in `/etc/strongswan.conf` before the reload gives the same result without the flush
  (tested by hand in the nodes). The code is `managers/ipsec_manager.py`, shared by both backends.
  `swanctl --list-sas` does not work in frr-unified (no vici socket); use `ipsec statusall` and `ip xfrm state`.
  **Fixed** in a3e9cd5: `install_routes = no` is written to `/etc/strongswan.d/ntt-no-routes.conf` (charon is restarted
  once for it), `ipsec up` waits up to 60 s for the SA in the kernel (the link's second end initiates, after the first
  end's conn exists), creating a tunnel replaces its conn, secret and VTI instead of appending, and the VTI name
  carries a hash (two tunnels on a node used to share `vti-ipsec-fr`).
* **F-2 Deleting the link leaves the tunnel.** `DELETE /topologies/{t}/ipsec/links/{id}` deletes the database row only;
  the SA, VTI, routed policies and `ipsec.conf` entries stay in the nodes and `GET /containers/ipsec` still lists both
  tunnels. `DELETE /containers/{c}/ipsec/{tunnel}` removes the SA and the VTI but not the `conn` in `ipsec.conf`
  (`ROUTED` policies remain).
  **Fixed** in a3e9cd5 and 5e2e858: deleting a tunnel or a link takes the SA, the routed policies (`ipsec unroute`), the
  conn, the secret and the VTI out of the nodes, under every name older code gave the tunnel. The UI's route
  (`/topologies/{t}/ipsec/links`) is the one that deleted the row only; `by-containers` was declared after `{link_id}`
  and never matched.
* **F-3 Deleting a BGP session leaves its peers.** `DELETE /topologies/{t}/bgp/sessions/{id}` leaves the peer rows and the
  daemons' neighbors (`172.31.50.2 ... "Restored from DB"` came back after the reboot).
  **Fixed** in fa4a24f: deleting a session (by id or by IPs, which was also unreachable behind `{session_id}`) removes
  both peer rows and the neighbors from the running daemons; the single-peer routes remove the neighbor too.
* **F-4 Activate's BGP step fails.** `TopologyManager.configure_topology` step 6 posts `local_asn: peer["local_asn"]`, which
  is null for peers created by the sessions endpoint, so activate returns six `HTTP 422 ... local_asn` errors for a
  topology whose sessions then come up anyway (step 5.5 `reset_networking` does the work).
  **Fixed** in 3bd32ca and 1571959. The cause: the daemons save a neighbor through `POST /bgp/peers` without
  `local_asn` or the address they peer from. The route now completes the row from the daemon and its session; step 6
  fills the same for existing rows and no longer posts peers a session owns (step 5.5 configures those). FRR also
  answered HTTP 500 to a second `neighbor ... graceful-restart`, so repeating a neighbor's configuration failed; the line
  is sent once.
* **F-5 Boot reconcile does not restore FRR to FRR sessions.** `reconcile_active` re-creates the nodes and addresses but
  does not run `reset_networking`; the daemons restore their own peers from the database with `update-source` set to the
  router id (`neighbor 10.78.1.12 update-source 192.168.70.141`), which the other FRR rejects. `reset_networking` sets
  `update-source 10.78.1.11`. A recreated node is repaired the same way by the 30-second loop, so the design's "activate
  converges" holds but "reconcile converges BGP" does not for sessions over a data network between FRR nodes.
  **Fixed** in fe55add: the daemons save a neighbor's ASN and address and restore with them (root cause, in
  `api-routing`), and the reconcile names the nodes it re-created or re-linked so the manager runs `reset_networking`
  for them (daemons and hosts) and re-applies the IPsec links that end on them. The daemons' images have to be rebuilt
  for the first part (`make build-daemons`); the second works with the images of before.
* **F-6 BMP is not persisted.** The BMP target is set at runtime through the daemon API; after pause/activate or a reboot
  `/bmp/peers` is empty until `configure-bmp` is called again. (`/bmp/flowspec` also reports
  `Cannot connect to host gobgp1:5000`: a hard-coded node name.)
  **Fixed** in e039376: the request is kept on the daemon row (`bmp_address`, `bmp_port`; no address means discover
  the monitoring service) and `reset_networking` configures it again. `/bmp/flowspec` takes `?daemon=` or asks every
  running GoBGP daemon the manager lists.
* **F-7 UI endpoints that do not answer 200** on the live lab: manager `GET /backends` (404; the UI's connection check
  calls it, and the daemons' own `:620x/backends` answers 200), `GET /topologies/{name}` (405), `GET /topologies/{name}/stats`,
  `GET /gre-tunnels`, `GET /topology-templates` (404); monitoring through `/proxy/monitoring`: `bmp/stats`,
  `bmp/messages`, `bmp/config`, `bmp/peers/{id}`, `netflow/analysis`, `netflow/timeseries`, `netflow/config`,
  `netflow/alerts` (404, the rows T-9 left absent on purpose). Every other GET the services call answered 200: `/`,
  `/info`, `/config`, `/network/next-ip`, `/topologies`, `/topologies/active`, `/topologies/{t}/details`, `/lab/topology`,
  `/networks`, `/daemons`, `/hosts`, `/topologies/{t}/nodes|bgp/sessions|gre/links|route-advertisements|triggers`,
  `/daemons/{d}/netflow`, `/taps/list`, `/proxy/{daemon}/backends|status|neighbor|route|flowspec|policy|prefix_list`
  (FRR answers 501 for `route` and `flowspec`, as designed), the monitoring `bmp/peers|routes|flowspec|health`,
  `netflow/flows|stats|triggers|top-talkers|conversations|protocols`, and `:5002` directly. WebSocket relays were not tried.
  **Fixed** in c12b4de for what the UI calls: `GET /backends` (the connection poller of every container manager) and
  `GET /gre-tunnels` (the GRE tunnels page, as an array). The rest was dead UI code, no component called it, and is **deleted** (a4e93f0):
  `topologyService.getTopology` (`GET /topologies/{name}`), `getTopologyStats`, `getTemplates`, `createTemplate`,
  `applyTemplate` (`/topology-templates`), `getGreTunnels`, `deleteGreTunnel(id)` and `testGreTunnel(id)`
  (`/gre-tunnels/{id}`) with the types only they used. The monitoring proxy 404s stay absent (T-9).
* **F-8** the TCP flow from a plain HTTP transfer between two nodes was not seen in the collector (ICMP and the manager's
  port 5000 polling were); not investigated.
  **Cause and fix** (bc27199, b143c43, e45f7e9, 741f14b): the flow did reach the collector, five minutes after the
  transfer ended. softflowd exports a flow when it expires; the instances the manager starts by exec ran without
  timeouts (a FIN-closed TCP flow waits 300 s), and since the image entrypoint is not what starts them in these nodes
  (`NETFLOW_COLLECTOR` is empty) nothing set any. They now run with `maxlife=60 expint=10 tcp.fin=10 tcp.rst=10
  icmp=30 udp=30 general=30`. softflowd 1.1.0 scans for expired flows only when a packet arrives on the interface,
  so a quiet data link (BGP keepalives every 60 s) still shows a finished flow after about a minute. Two defects found on
  the way: nodes re-created by activate or the reconcile had no export at all (`reset_networking` starts it unless it
  runs), and the restart used `killall`, which the GoBGP image lacks, so it left a second exporter per interface.

* **F-9 Deleting an active topology leaves its nodes (found driving the UI, 2026-12-05).** A topology `uitest` with frr1,
  frr2, gobgp1, host-1 and host-2 was active. `DELETE /topologies/uitest` answered
  `200 {"message":"Topology 'uitest' deleted"}`, `GET /topologies` was empty, and then `GET /daemons` still listed frr1,
  frr2 and gobgp1 (`"status":"running"`), `GET /hosts` host-1 and host-2, `docker ps` showed the five containers and
  `~/ntt-labs/ntt_uitest` was still there. `DELETE /daemons/frr1` (and the others) answered
  `200 {"message":"Daemon 'frr1' deleted successfully"}` and stopped the container 10 to 30 s later but left it
  `Exited (137)`; they went away with `docker rm -f`. With `POST /topologies/uitest/stop` first, the nodes are removed and
  `/daemons` and `/hosts` are empty, but the lab directory `~/ntt-labs/ntt_uitest` stays in that case too (removed
  through Docker). The UI's Stop-then-Delete is what `e2e/live-lab.spec.ts` does; the step that deletes an active
  topology is `test.fixme` there (F-9). Owner: the API.
  **Cause and fix** (eff2c1e): `DELETE /topologies/{name}` deleted the database rows and nothing else
  (`container_manager.db.delete_topology`), so the lab kept running with no row to tear it down by, and the lab directory
  stayed. `DELETE /daemons/{name}` on such an orphan (and `DELETE /hosts/{name}`) stops the container, then asks
  containerlab to apply a topology that no longer has the node; containerlab reconciles only nodes it is told about, and
  the topology was gone, so the stopped container stayed `Exited (137)`. Now `TopologyManager.delete_topology` tears the
  lab down first (`teardown_topology`: containerlab `destroy`, or on the Docker backend the containers and networks),
  asks the backend to `purge` (containerlab: removes `~/ntt-labs/<lab>` through the runner image, `rm -rf` in a container
  with only the lab directory mounted, since containerlab wrote it as root), and only then deletes the rows; if the lab
  cannot be removed the answer is 502 and the rows stay, so the delete can be repeated. The containerlab backend's
  `remove_node` also removes any container still carrying the node's name. Unit tests with the runner and Docker faked.
  **Live 2026-12-05** on mini-pc: an active topology with one daemon deleted in one call (1 s): no container, `/daemons`,
  `/hosts` and `/topologies` empty, `~/ntt-labs` holds only `support/`; the full UI spec below deletes the running
  `uitest` through the UI the same way (step 8). F-9 is fixed.

## Fixes and the re-check on the lab host (2026-12-05)

Each finding was fixed at its cause with unit tests, landed on main, and checked on mini-pc after
`git pull` and a restart of the manager (`docker restart container-manager`; the manager's code is a volume, so `make up`
alone does not restart it) on topology `labfix` (frr1, frr2, gobgp1 on `transit2`). The daemons' images were rebuilt
with `docker compose build _frr-unified _gobgp-unified` for the `api-routing` change.

| Finding | Check on the lab host | Result |
| --- | --- | --- |
| F-1, F-2 | `POST /topologies/labfix/ipsec/links`, activate (`errors: []`), ping 172.31.50.2 from frr1, BGP session over 172.31.50.1/.2, then delete session and link | `ip route show table 220`: "FIB table does not exist". `ip -s xfrm state`: 1272 bytes / 16 packets before 5 pings, 1692 bytes / 21 packets after. `bgpState Established, update-source 172.31.50.1`. After the deletes both nodes: `xfrm=0 policies=0 vti=0 conns=0 secrets=0 ipsec-status=0 neighbors=0`, and `GET /containers/ipsec` is `[]` |
| F-4 | activate on the running lab with sessions and legacy peers | `"errors": []` |
| F-3 | `DELETE .../bgp/sessions/14` | `"peers":[{"daemon":"frr1",...,"neighbor_removed":true},{"daemon":"frr2",...,"neighbor_removed":true}]`; `GET /bgp/peers/frr1` no longer lists it and `show bgp summary` has no neighbor |
| F-6 | `configure-bmp` on frr1 and gobgp1, sessions up, then `POST .../stop`, `docker restart netstream-monitoring` (empty `/bmp/peers`), `POST .../activate` | `/bmp/peers` lists 10.78.1.11, .12 and .13 again with no manual call; `/bmp/flowspec` returns `"daemons":["gobgp1"]` |
| F-5 | `docker rm -f frr2` | reconcile at 17:56:35 ("drift: ['frr2: no container']"); frr1 to frr2 Active at 17:56:47, Established at 17:56:51 with `neighbor 10.78.1.11 update-source 10.78.1.12` and no manual reset; 17:56:57 "Restored the configuration of re-created node 'frr2'" and the IPsec link applied again (frr2 `INSTALLED`) |
| F-7 | `GET /backends`, `GET /gre-tunnels` | 200 `{"default_backend":"containerlab",...}` and 200 `[]` |
| F-8 | 2 MB HTTP transfer frr1 to frr2 over `transit2` | 4 TCP/8088 flows (protocol 6, 549 packets, 28642 bytes) in `/netflow/flows` about 65 s after, not 350 s |

A full host reboot was not part of this round (it needs sudo); it follows below.

### Full reboot, 2026-12-05

One reboot of mini-pc with every feature active, after `git pull` (main at e1c9ad5), `docker restart container-manager`
and an image check (frr-unified and gobgp-unified were built after fe55add, so the daemons' peer restore is in them).
Topology `rbt`, built through the API only: frr1 (AS 65102), frr2 (AS 65103) and gobgp1 (AS 65101) on the bridge network
`rbnet` (10.79.1.0/24); BGP sessions gobgp1-frr1, gobgp1-frr2 and frr1-frr2 over `rbnet`; an IPsec link frr1-frr2
(tunnel 172.31.50.1/.2) with a fourth BGP session over the VTIs; a NetFlow tap on frr1's `rbnet` side
(`POST /taps/create`); BMP on gobgp1 and frr1 (`configure-bmp`); activated. Before the reboot everything checked out:
all four sessions Established (`show bgp summary`, `gobgp neighbor`), `ip -s xfrm state` 420 bytes / 5 packets after 5
pings and `ip route show table 220` empty, `/bmp/peers` listing 10.79.1.11 and .12, tap flows between 10.79.1.x in
`/netflow/flows`.

The command was issued at 18:41:49 UTC (clock of the Mac and of the host, both NTP-synchronised); ssh was polled every
20 s; from the first answer a script on the host logged the first time each condition held (polling every 2 s). Times
are after the reboot command.

| Step | Time (UTC) | After the command |
| --- | --- | --- |
| ssh answers | 18:42:38 | +49 s |
| the three compose containers up | 18:42:50 | +61 s |
| manager API answers (boot reconcile at 18:42:55: "drift: frr1, frr2, gobgp1, tap: exited") | 18:42:53 | +64 s |
| nodes and the tap re-created, links and `rbnet` addresses present | 18:42:55 | +66 s |
| frr1 to frr2 Established over `rbnet` | 18:43:13 | +84 s |
| gobgp1 to frr1 and to frr2 Established | 18:43:18 | +89 s |
| BMP: gobgp1 (10.79.1.11) listed in `/bmp/peers` | 18:43:24 | +95 s |
| BMP: frr1 (10.79.1.12) listed | 18:43:27 | +98 s |
| IPsec SA installed on both ends (IKEv2 `ESTABLISHED`, ROUTED policies, VTIs with their addresses) | 18:43:31 | +102 s |
| traffic in the tunnel: 3 pings to 172.31.50.2 counted as 252 bytes / 3 packets on each SA (`ip -s xfrm state`) | 18:45:02 | +193 s (first look) |
| BGP frr1 to frr2 over the tunnel Established | 18:45:13 | +204 s |
| NetFlow: first post-reboot flows from the nodes' softflowd in `/netflow/flows` | 18:44:30 | +161 s |
| NetFlow: the tap's flows (pings at 18:48:2x, 20 packets each way, exporter 192.168.70.112) | 18:54:12 | 5 min after the traffic |

**Outcome: pass, with no manual call.** The manager's log shows the reconcile re-creating the three nodes and the tap,
the daemons restoring their peers (with ASN and address), "Restored the configuration of re-created node" for all three
nodes, and "Restored IPsec VPN link between frr1 and frr2" at 18:43:29. GoBGP's and FRR's BMP targets came back (F-6),
the BGP sessions over `rbnet` came back without `reset-networking` (F-5), the tunnel was re-applied with no route in
table 220 (F-1), and softflowd restarted with the short timeouts on re-created nodes (F-8). Three things were left open, and are fixed below (2026-12-05, after the reboot test):

* **The BGP session over the tunnel came 102 s after the SA.** The restore applies the neighbor before the tunnel has an
  SA, so FRR's connect retry (120 s) decided the time.
  **Fixed** in 8cbf187: once a link's SA is installed, `IPsecManager.apply_link` resets the BGP neighbor on the other
  end's tunnel address in each node (`clear bgp <addr>` in FRR, `gobgp neighbor <addr> reset`; a session already
  Established is left alone). Live (topology `ntta`: frr1, frr2, gobgp1, an IPsec link frr1-frr2 and a BGP session over
  172.31.60.1/.2): `docker rm -f frr2`; the reconcile re-created it, the manager logged the SA and "Reset BGP neighbor
  172.31.60.2 on 'frr1'" at 19:40:06, and the tunnel session was Established about 4 s later (19:40:10), not 2 minutes.
* **The tap's flows took up to five minutes**: pmacct ran with an ICMP timeout of 300 s and a TCP timeout of 3600 s.
  **Fixed** in 0b8d234: the tap writes `nfprobe_timeouts: tcp=60:tcp.rst=10:tcp.fin=10:udp=30:icmp=30:general=30:maxlife=60:expint=10`
  (pmacct 1.7.8; overridable with `NFPROBE_TIMEOUTS`), from `images/netflow-tap/pmacctd-conf.sh`. The tap image has to be rebuilt
  (`docker compose build _netflow-tap`). Live: 20 pings frr1 to frr2 ended at 19:41:10, the tap's two flows (20 packets
  each way, exporter 192.168.70.161) were in `/netflow/flows` at 19:41:44 (+34 s). A BGP session's TCP flow, reported
  every minute or so (the tap exports on the next packet after `maxlife`, the keepalives): 19:40:30, 19:42:00.
* **Stale rows from earlier labs survived**: activating `rbt` configured a peer 10.78.1.11 (AS 65201) on a new
  `gobgp1`, and `/bmp/peers` listed the 10.78.1.x peers of earlier topologies.
  **Cause and fix** in a084c2d. Two causes. (1) `bgp_peers` has no foreign key (external nodes own peer rows too), so
  deleting a daemon or a topology (`ON DELETE CASCADE` of daemons and nodes) left the rows, and the daemons restore their
  peers from the manager by name. Deleting a daemon, an external node or a topology now deletes its peer rows, and
  start-up removes the rows of nodes that no longer exist (the live database had 10 such rows: "Removed 10 BGP peer
  rows"). (2) The monitoring API kept every BMP peer for good (a Peer Down only marked it "down"). `/bmp/peers` now drops a
  peer, with its routes and statistics, on Peer Down, and drops the peers only a BMP connection reported when that
  connection closes or sends Termination. Live: topology `ntta` (frr1, frr2, gobgp1; peers on 10.77.1.x, sessions and
  an IPsec link) stopped and deleted: `/bgp/peers/{frr1,frr2,gobgp1}` empty and `/bmp/peers` empty. Topology `nttb`
  with the same names (10.78.1.x, one session gobgp1-frr1): gobgp1 has only 10.78.1.11 (AS 65102), frr1 only
  10.78.1.13, frr2 none, `show bgp summary` and `gobgp neighbor` agree, and `/bmp/peers` lists only 10.78.1.11 and .13.

Cleaned up through the API: the IPsec link, the four sessions (each removed its neighbors from the daemons), the tap,
`stop` (removes the nodes), the network and the topology; `GET /topologies` and `/daemons` are empty. The stale lab
directories (`ntt_labfix`, `ntt_labcheck`, `ntt_parity`, `p1`, `p8`, `ntt_rbt`) were removed through Docker after
`docker ps` showed no lab container; `~/ntt-labs` holds only `support/`. The stack is running.

## The UI against the live lab (2026-12-05)

`ui/e2e/live-lab.spec.ts` (`LIVE_LAB=1 yarn e2e e2e/live-lab.spec.ts`, see `ui/e2e/README.md`)
drives the real UI in Chromium against the lab on mini-pc through an ssh tunnel of :5010 and :5002: it creates topology
`uitest`, deploys it, adds frr1, frr2 and a GoBGP daemon, a network, links and two BGP sessions, waits for four
Established neighbors on the dashboard, configures BMP and sees three peers, sees NetFlow top talkers, creates two hosts
and runs a ping between them on the testing page, then stops and deletes the topology. Any console error, page error,
failed request or HTTP error fails it, except 502/500 answers on `/proxy/<node>/` for a node that is starting,
restarting or gone (50 to 80 per run, counted). With F-9 and `bmp/stats` fixed all eight steps pass live (step 7 stops
the topology and brings it back, through the API because the UI's 30 s request limit is shorter than the lab's
restart; step 8 deletes the running topology through the UI): `8 passed (2.2m)`.

The first run found that the UI had not been driven since the containerlab port, in 8 places; all were UI defects and
are fixed with unit tests (commits a4e93f0 to ff76ae2): the topology page could not create, edit, load or delete a
topology (the dialogs were never rendered) and called `POST /topologies` and `PUT /topologies/{name}`, which the manager
does not have (`POST`/`PATCH /topologies/{name}?description=&management_network=`); daemons were created with
`POST /topologies/{t}/daemons` (no such route; `POST /daemons` into the active topology) and the canvas drew only
`details.nodes`, which the manager leaves empty for them (it lists `daemons`, `hosts`, `external_nodes`); every link
gave the two nodes the same addresses (.10 and .20), so a node linked twice had a duplicate; the dashboard, the NetFlow
targets and the neighbors never saw the lab (the discovery read an empty redux host list, then built `http://localhost:600x`
URLs instead of `/proxy/<node>`) and nothing loaded the neighbors; the first page load requested `/topologies` from the
page's own server before the manager was found; two console warnings (an unstable top-talkers selector on every page, a
WebSocket closed while connecting on the testing page).

Seen and since fixed: `/proxy/monitoring/bmp/stats` was 404 (T-9), so "BMP Statistics" showed 0 total peers while three
were listed (now served, 2b600b2). Seen and not changed: the testing page offers a host's data-network interface with its management address.

Cleaned up: `GET /topologies`, `/daemons` and `/hosts` are empty, `~/ntt-labs` holds only `support/` (`ntt_uitest` and
`ntt_uitest2` removed through Docker), the stack is running.
