"""External networks: lab nodes on the physical LAN through an ipvlan network over a Wi-Fi (or any) parent.

The lab host's only uplink is Wi-Fi, where macvlan cannot work (one MAC per station) and ipvlan can. containerlab has
no ipvlan link type, so the manager creates the Docker ipvlan network and attaches nodes with `docker network connect`
after each apply (docs/containerlab.md). The host cannot reach its own ipvlan children (a kernel rule, as with
macvlan), so the tests check the interface from inside, reach it from a second child, and reachability from another
LAN device is the manual row in docs/validation/backend-parity.md (this row is observed from the owner's Mac).

    NTT_LAN_PARENT=wlp1s0 NTT_LAN_CIDR=192.168.50.0/24 NTT_LAN_GATEWAY=192.168.50.1 \
    NTT_LAN_IPS=192.168.50.245,192.168.50.246
"""

import os

import docker
import pytest

from .support import BACKEND, TOPO, call, dexec, ok, poll

pytestmark = [pytest.mark.live, pytest.mark.usefixtures("lab")]

PARENT = os.environ.get("NTT_LAN_PARENT", "wlp1s0")
CIDR = os.environ.get("NTT_LAN_CIDR", "192.168.50.0/24")
GATEWAY = os.environ.get("NTT_LAN_GATEWAY", "192.168.50.1")
IP_A, IP_B = os.environ.get("NTT_LAN_IPS", "192.168.50.245,192.168.50.246").split(",")


def test_N5_ipvlan_external_network_attaches_nodes_and_survives_a_recreate(dc: docker.DockerClient) -> None:
    ok(
        "POST",
        f"/topologies/{TOPO}/external_networks",
        json={"name": "lan", "subnet": CIDR, "gateway": GATEWAY, "driver": "ipvlan", "parent_interface": PARENT},
    )
    network = (
        dc.networks.create(
            "lan",
            driver="ipvlan",
            options={"parent": PARENT, "ipvlan_mode": "l2"},
            ipam=docker.types.IPAMConfig(pool_configs=[docker.types.IPAMPool(subnet=CIDR, gateway=GATEWAY)]),
        )
        if not [n for n in dc.networks.list() if n.name == "lan"]
        else dc.networks.get("lan")
    )
    assert network.attrs["Driver"] == "ipvlan"
    try:
        ok("POST", "/containers/frr1/networks/lan/connect", json={"ipv4_address": IP_A})
        ok("POST", "/containers/gobgp1/networks/lan/connect", json={"ipv4_address": IP_B})
        assert IP_A in dexec("frr1", "ip -4 -o addr show")[1]
        code, out = dexec("gobgp1", f"ping -c 3 -W 2 {IP_A}")  # two children of the same parent reach each other
        assert code == 0, out
        names = ok("GET", "/containers/frr1/networks")
        assert "lan" in names and "transit" in names
        if BACKEND == "containerlab":
            first = dc.containers.get("frr1").id
            dc.containers.get("frr1").remove(force=True)  # a recreate loses what Docker attached
            ok("POST", "/daemons/frr1/reset-networking")
            poll(lambda: dc.containers.get("frr1").id != first, what="frr1 recreated")
            poll(lambda: IP_A in dexec("frr1", "ip -4 -o addr show")[1], timeout=120, what="ipvlan address back")
    finally:
        for node in ("frr1", "gobgp1"):
            call("POST", f"/containers/{node}/networks/lan/disconnect")
        call("DELETE", "/networks/lan")
