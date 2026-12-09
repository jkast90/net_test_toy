"""Live suites run only with NTT_LIVE=1 (on the lab host); elsewhere they are skipped, so ./check.sh stays green."""

import os
from collections.abc import Iterator

import docker
import pytest

from .support import BACKEND, LIVE, MGMT, TOPO, call, ok


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    skip = pytest.mark.skip(reason="live suite: set NTT_LIVE=1 on the lab host")
    for item in items:
        if "live" in item.keywords and not LIVE:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def dc() -> docker.DockerClient:
    return docker.from_env()


@pytest.fixture(scope="session")
def lab(dc: docker.DockerClient) -> Iterator[str]:
    """Topology 'parity', built through the public API the way the UI does: a bridge network, two daemons and a host
    on it, activated. gobgp1 and frr1 peer over the transit network."""
    info = ok("GET", "/info")
    assert info["backend"] == BACKEND, f"the stack runs the {info['backend']} backend, NTT_BACKEND says {BACKEND}"
    call("POST", f"/topologies/{TOPO}/stop")
    call("DELETE", f"/topologies/{TOPO}")
    for stale in ("gobgp1", "frr1", "host1"):
        try:
            dc.containers.get(stale).remove(force=True)
        except docker.errors.NotFound:
            pass
    ok("POST", f"/topologies/{TOPO}", params={"description": "parity", "management_network": MGMT})
    ok("POST", f"/topologies/{TOPO}/activate")
    # the management network's row is what daemon and host rows reference (the UI syncs it from Docker)
    ok(
        "POST",
        f"/topologies/{TOPO}/networks",
        params={"name": MGMT, "subnet": "192.168.70.0/24", "gateway": "192.168.70.1"},
    )
    ok("POST", "/networks", json={"name": "transit", "subnet": "10.77.1.0/24", "gateway": "10.77.1.1"})
    for name, kind, asn, ip, port in (
        ("gobgp1", "gobgp", 65101, "192.168.70.111", 6101),
        ("frr1", "frr", 65102, "192.168.70.112", 6102),
    ):
        ok(
            "POST",
            "/daemons",
            json={"daemon_type": kind, "name": name, "asn": asn, "router_id": ip, "ip_address": ip, "api_port": port},
        )
    ok("POST", "/containers/gobgp1/networks/transit/connect", json={"ipv4_address": "10.77.1.11"})
    ok("POST", "/containers/frr1/networks/transit/connect", json={"ipv4_address": "10.77.1.12"})
    ok(
        "POST",
        "/hosts",
        json={
            "name": "host1",
            "gateway_daemon": "gobgp1",
            "gateway_ip": "10.77.1.11",
            "container_ip": "192.168.70.121",
            "loopback_ip": "10.99.0.1",
            "loopback_network": "24",
            "network": MGMT,
        },
    )
    ok("POST", "/containers/host1/networks/transit/connect", json={"ipv4_address": "10.77.1.21"})
    yield TOPO
    if not os.environ.get("NTT_KEEP"):
        call("POST", f"/topologies/{TOPO}/stop")
        for name in ("host1", "gobgp1", "frr1"):
            call("DELETE", f"/{'hosts' if name == 'host1' else 'daemons'}/{name}")
        call("DELETE", "/networks/transit")
        call("DELETE", f"/topologies/{TOPO}")
