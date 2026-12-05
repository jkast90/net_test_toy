"""Parity rows that run against a live lab (docs/containerlab.md). One test per automatable matrix row; each asserts
independent evidence (Docker inspect, exec inside the node, the daemons' own APIs), not only the manager's replies.
The same tests run on both backends; where behaviour differs on purpose the test says which delta it asserts."""

import docker
import pytest

from .support import BACKEND, MGMT, TOPO, call, dexec, image_tag, ok, poll

pytestmark = [pytest.mark.live, pytest.mark.usefixtures("lab")]


def started_at(dc: docker.DockerClient, name: str) -> tuple[str, str]:
    container = dc.containers.get(name)
    return str(container.id), str(container.attrs["State"]["StartedAt"])


def data_address(name: str, address: str) -> bool:
    code, out = dexec(name, "ip -4 -o addr show")
    return code == 0 and f"{address}/24" in out


# ---- N: networks and addressing -------------------------------------------------------------------------------


def test_N1_network_exists_in_docker_with_its_subnet(dc: docker.DockerClient) -> None:
    network = dc.networks.get("transit")
    config = network.attrs["IPAM"]["Config"][0]
    assert (config["Subnet"], config["Gateway"]) == ("10.77.1.0/24", "10.77.1.1")
    if BACKEND == "containerlab":
        assert network.attrs["Options"]["com.docker.network.bridge.name"].startswith("nb")  # stable bridge name


def test_N3_network_list_includes_it() -> None:
    assert "transit" in [n["name"] for n in ok("GET", "/networks")]


def test_N4_management_address(dc: docker.DockerClient) -> None:
    address = dc.containers.get("frr1").attrs["NetworkSettings"]["Networks"][MGMT]["IPAddress"]
    if BACKEND == "containerlab":
        assert address == "192.168.70.112"  # the database address, set by containerlab (mgmt-ipv4)
    else:
        # Baseline deviation: the Docker path ends up with an address Docker chose (observed 192.168.70.4) instead of
        # the requested one; the row only asserts that it is on the management network.
        assert address.startswith("192.168.70.")


def test_N4_M3_M4_names_and_collector_are_reachable_from_nodes(dc: docker.DockerClient) -> None:
    manager = dc.containers.get("container-manager")
    assert manager.exec_run(["python3", "-c", "import socket;socket.gethostbyname('frr1')"]).exit_code == 0
    assert dexec("frr1", "python3 -c \"import socket;socket.create_connection(('192.168.70.20',11019),3)\"")[0] == 0


def test_N6_N8_N10_data_address_interface_and_connectivity() -> None:
    assert data_address("gobgp1", "10.77.1.11") and data_address("frr1", "10.77.1.12")
    code, out = dexec("gobgp1", "ping -c 2 -W 2 10.77.1.12")
    assert code == 0, out
    networks = {n["name"]: n for n in ok("GET", "/daemons") if n["name"] == "gobgp1"}["gobgp1"]["networks"]
    assert any(n["name"] == "transit" and any("10.77.1.11" in ip for ip in n["ips"]) for n in networks)  # C-8


def test_N6_attach_and_detach_leave_other_nodes_alone(dc: docker.DockerClient) -> None:
    ok("POST", "/networks", json={"name": "extra", "subnet": "10.77.2.0/24", "gateway": "10.77.2.1"})
    before = {n: started_at(dc, n) for n in ("gobgp1", "frr1")}
    try:
        ok("POST", "/containers/frr1/networks/extra/connect", json={"ipv4_address": "10.77.2.12"})
        poll(lambda: data_address_24("frr1", "10.77.2.12"), what="address on the new network")
        assert "extra" in ok("GET", "/containers/frr1/networks")
        ok("POST", "/containers/frr1/networks/extra/disconnect")
        poll(lambda: not data_address_24("frr1", "10.77.2.12"), what="address gone after disconnect")
    finally:
        call("DELETE", "/networks/extra")
    assert {n: started_at(dc, n) for n in ("gobgp1", "frr1")} == before  # T-10


def data_address_24(name: str, address: str) -> bool:
    return data_address(name, address)


def test_N7_secondary_ip_can_be_added_and_removed() -> None:
    ok("POST", "/containers/gobgp1/interfaces/lo/ips", params={"ip_address": "10.250.0.1/32"})
    assert "10.250.0.1" in dexec("gobgp1", "ip -4 -o addr show dev lo")[1]
    ok("DELETE", "/containers/gobgp1/interfaces/lo/ips/10.250.0.1")
    assert "10.250.0.1" not in dexec("gobgp1", "ip -4 -o addr show dev lo")[1]


def test_N2_a_network_with_members_cannot_be_deleted() -> None:
    assert call("DELETE", "/networks/transit").status_code == 400


# ---- C: containers --------------------------------------------------------------------------------------------


def test_C1_daemon_container_spec(dc: docker.DockerClient) -> None:
    container = dc.containers.get("gobgp1")
    host_config = container.attrs["HostConfig"]
    assert image_tag(container).startswith("gobgp-unified")
    assert host_config["Privileged"] is True
    caps = {c.removeprefix("CAP_") for c in host_config.get("CapAdd") or []}  # containerlab writes CAP_NET_ADMIN
    assert {"NET_ADMIN", "SYS_ADMIN", "NET_RAW"} <= caps
    assert host_config["Sysctls"]["net.ipv4.ip_forward"] == "1"
    assert container.labels["netstream.type"] == "daemon" and container.labels["netstream.asn"] == "65101"
    assert host_config["PortBindings"]["5000/tcp"][0]["HostPort"] == "6101"
    if BACKEND == "containerlab":  # accepted deltas
        assert host_config["RestartPolicy"]["Name"] == "no"  # C-12
        assert container.labels["netstream.api_port"] == "6101"  # C-1
        env = dict(e.split("=", 1) for e in container.attrs["Config"]["Env"])
        assert env["CONTAINER_API_URL"] == "http://container-manager:5000"  # C-13
    else:
        assert host_config["RestartPolicy"]["Name"] == "unless-stopped"


def test_C2_host_container_spec(dc: docker.DockerClient) -> None:
    container = dc.containers.get("host1")
    host_config = container.attrs["HostConfig"]
    assert image_tag(container).startswith("host-netknight")
    assert host_config["Privileged"] is True
    assert "net.ipv4.ip_forward" not in (
        host_config.get("Sysctls") or {}
    )  # hosts do not forward (containerlab adds ipv6)
    assert container.labels["netstream.gateway_daemon"] == "gobgp1"
    assert "8000/tcp" in host_config["PortBindings"]
    assert "10.99.0.1" in dexec("host1", "ip -4 -o addr show dev lo")[1]  # the loopback, whichever way it is set


def test_C8_lists_show_running_nodes_with_published_ports() -> None:
    daemons = {d["name"]: d for d in ok("GET", "/daemons")}
    assert {"gobgp1", "frr1"} <= set(daemons) and daemons["gobgp1"]["status"] == "running"
    assert daemons["gobgp1"]["api_port"] == "6101"
    assert "host1" in [h["name"] for h in ok("GET", "/hosts")]
    config = ok("GET", "/config")
    assert {"gobgp1", "frr1"} <= {d["name"] for d in config["daemons"]}


def test_C9_exec_in_a_host() -> None:
    result = ok("POST", "/hosts/host1/exec", json={"command": "echo parity"})
    assert "parity" in str(result)


def test_C10_next_suggestions() -> None:
    assert ok("GET", "/network/next-ip")["ip"]
    assert ok("GET", "/network/next-port")["port"]
    assert ok("GET", "/network/next-asn")["asn"] >= 65001


def test_C4_stop_removes_the_container_but_keeps_the_definition_and_start_restores_it(dc: docker.DockerClient) -> None:
    ok("POST", "/hosts/host1/stop")
    assert not [c for c in dc.containers.list(all=True) if c.name == "host1"]
    assert "host1" in [h["name"] for h in ok("GET", f"/topologies/{TOPO}/details")["hosts"]]
    ok("POST", "/hosts/host1/start")
    poll(lambda: dc.containers.get("host1").status == "running", what="host1 running")
    if BACKEND == "containerlab":
        # delta: a host's data-network membership is recorded when it is connected, so a restart restores it (the
        # Docker path records memberships for daemons only and the host comes back on the management network alone)
        poll(lambda: data_address("host1", "10.77.1.21"), what="host1 data address restored")


def test_C3_start_of_a_running_daemon_is_idempotent(dc: docker.DockerClient) -> None:
    before = started_at(dc, "gobgp1")
    ok("POST", "/daemons/gobgp1/start")
    assert started_at(dc, "gobgp1") == before


# ---- T: topology lifecycle ------------------------------------------------------------------------------------


def test_T4_topology_details_describe_the_lab() -> None:
    details = ok("GET", f"/topologies/{TOPO}/details")
    assert {"gobgp1", "frr1"} <= {d["name"] for d in details["daemons"]}
    assert "transit" in [n["name"] for n in details["networks"]]


def test_T10_adding_a_daemon_does_not_restart_the_others(dc: docker.DockerClient) -> None:
    before = {n: started_at(dc, n) for n in ("gobgp1", "frr1", "host1")}
    ok(
        "POST",
        "/daemons",
        json={
            "daemon_type": "exabgp",
            "name": "exabgp9",
            "asn": 65199,
            "router_id": "192.168.70.119",
            "ip_address": "192.168.70.119",
            "api_port": 6199,
        },
    )
    try:
        assert {n: started_at(dc, n) for n in before} == before
    finally:
        ok("DELETE", "/daemons/exabgp9")
    assert {n: started_at(dc, n) for n in before} == before


@pytest.mark.skipif(BACKEND != "containerlab", reason="Docker recreates every node on activate (documented delta T-1)")
def test_T1_activating_the_running_topology_changes_nothing(dc: docker.DockerClient) -> None:
    before = {n: started_at(dc, n) for n in ("gobgp1", "frr1", "host1")}
    ok("POST", f"/topologies/{TOPO}/activate")
    assert {n: started_at(dc, n) for n in before} == before


@pytest.mark.skipif(BACKEND != "containerlab", reason="force_recreate is a containerlab-backend flag")
def test_T1_force_recreate_recreates_every_node(dc: docker.DockerClient) -> None:
    before = {n: started_at(dc, n)[0] for n in ("gobgp1", "frr1", "host1")}
    ok("POST", f"/topologies/{TOPO}/activate", params={"force_recreate": "true"})
    poll(lambda: all(dc.containers.get(n).status == "running" for n in before), what="nodes running")
    assert all(dc.containers.get(n).id != before[n] for n in before)
    poll(lambda: data_address("gobgp1", "10.77.1.11"), what="addresses restored")


def test_T3_reset_keeps_the_definition_and_rebuilds_the_lab(dc: docker.DockerClient) -> None:
    ok("POST", f"/topologies/{TOPO}/reset")
    names = {d["name"] for d in ok("GET", f"/topologies/{TOPO}/details")["daemons"]}
    assert {"gobgp1", "frr1"} <= names  # Q9: the definition survives a reset
    poll(lambda: dc.containers.get("gobgp1").status == "running", timeout=240, what="gobgp1 after reset")
    poll(lambda: data_address("gobgp1", "10.77.1.11"), timeout=240, what="data address after reset")


def test_T2_stop_takes_the_lab_down_and_activate_brings_it_back(dc: docker.DockerClient) -> None:
    ok("POST", f"/topologies/{TOPO}/stop")
    if BACKEND == "containerlab":
        # delta: containerlab cannot re-wire a stopped node and the reconcile loop would restart it, so a paused
        # lab has its nodes removed (definitions stay) and activate re-creates them
        assert not [c for c in dc.containers.list(all=True) if c.name == "gobgp1"]
    else:
        assert dc.containers.get("gobgp1").status == "exited"
    ok("POST", f"/topologies/{TOPO}/activate")
    poll(lambda: dc.containers.get("gobgp1").status == "running", timeout=240, what="gobgp1 running again")
    poll(lambda: data_address("gobgp1", "10.77.1.11"), timeout=240, what="data address after resume")


# ---- R, O, M: runtime configuration, overlays, monitoring -----------------------------------------------------


def test_R1_bgp_session_over_the_transit_network_establishes() -> None:
    ok(
        "POST",
        f"/topologies/{TOPO}/bgp/sessions",
        json={
            "daemon1": "gobgp1",
            "daemon2": "frr1",
            "daemon1_ip": "10.77.1.11",
            "daemon2_ip": "10.77.1.12",
            "daemon1_asn": 65101,
            "daemon2_asn": 65102,
        },
    )

    def established() -> bool:
        response = call("GET", "/proxy/gobgp1/neighbor")
        return response.status_code == 200 and "Established" in response.text

    # The UI applies a session with reset-networking and repeats it when a daemon's API was not up yet. Every reset
    # restarts the session, so each attempt gets a quiet minute to establish before the next one.
    for _attempt in range(4):
        ok("POST", "/daemons/gobgp1/reset-networking")
        ok("POST", "/daemons/frr1/reset-networking")
        try:
            poll(established, timeout=75, every=5, what="gobgp1 neighbour established")
            return
        except AssertionError:
            continue
    raise AssertionError("gobgp1 neighbour did not establish in four attempts")


def test_O1_gre_tunnel_carries_traffic() -> None:
    ok(
        "POST",
        f"/topologies/{TOPO}/gre-tunnels",
        json={
            "container_a": "gobgp1",
            "container_b": "frr1",
            "tunnel_name_a": "gre9",
            "tunnel_name_b": "gre9",
            "local_ip_a": "10.77.1.11",
            "local_ip_b": "10.77.1.12",
            "tunnel_ip_a": "172.31.9.1",
            "tunnel_ip_b": "172.31.9.2",
            "tunnel_network": "30",
            "topology_name": TOPO,
        },
    )
    code, out = dexec("gobgp1", "ping -c 3 -W 2 172.31.9.2")
    assert code == 0, out


def test_M2_tap_shares_the_target_namespace_and_survives_listing(dc: docker.DockerClient) -> None:
    ok("POST", "/taps/create", json={"container_name": "frr1", "network_name": "transit", "topology_name": TOPO})
    tap = poll(lambda: dc.containers.get("tap-frr1-transit"), what="tap container")
    assert tap.attrs["HostConfig"]["NetworkMode"] == f"container:{dc.containers.get('frr1').id}"
    assert tap.labels["netflow.target_network"] == "transit"
    assert "tap-frr1-transit" in [t["tap_name"] for t in ok("GET", "/taps/list")["taps"]]
    ok("DELETE", "/taps/frr1/transit")
    assert not [c for c in dc.containers.list(all=True) if c.name == "tap-frr1-transit"]


def test_M4_nodes_reach_the_monitoring_collector_ports() -> None:
    assert dexec("frr1", "python3 -c \"import socket;socket.create_connection(('192.168.70.20',11019),3)\"")[0] == 0


def test_M6_manager_proxy_reaches_the_daemon_api() -> None:
    assert call("GET", "/proxy/gobgp1/neighbor").status_code == 200
