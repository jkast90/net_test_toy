from datetime import datetime

import netstream_common
import pytest
from netstream_common.models import (
    DaemonConfig,
    HostConfig,
    InterfaceConfig,
    NeighborAttributes,
    NetworkConfig,
    PolicyDefinition,
    RouteAttributes,
    TopologyConfig,
)
from netstream_common.models.bgp import PrefixListDefinition, PrefixListEntry
from netstream_common.models.network import TunnelConfig
from pydantic import ValidationError


def test_route_attributes_defaults() -> None:
    route = RouteAttributes(prefix="10.0.0.0", cidr=24)
    assert route.origin == "IGP"
    assert route.next_hop is None
    assert route.local_pref is None


def test_route_attributes_requires_fields() -> None:
    with pytest.raises(ValidationError):
        RouteAttributes.model_validate({"prefix": "10.0.0.0"})


def test_route_attributes_rejects_bad_cidr_type() -> None:
    with pytest.raises(ValidationError):
        RouteAttributes.model_validate({"prefix": "10.0.0.0", "cidr": "abc"})


def test_neighbor_attributes() -> None:
    neighbor = NeighborAttributes(ip="192.0.2.1", remote_asn=65001)
    assert neighbor.route_reflector_client is False
    assert neighbor.local_asn is None
    assert neighbor.model_dump()["remote_asn"] == 65001


def test_policy_definition_defaults_are_independent() -> None:
    first = PolicyDefinition(name="a")
    second = PolicyDefinition(name="b")
    first.statements.append({"action": "accept"})
    assert second.statements == []
    assert first.default_action == "reject"


def test_prefix_list() -> None:
    entry = PrefixListEntry(prefix="10.0.0.0", cidr=8, ge=16)
    assert entry.action == "permit"
    plist = PrefixListDefinition(name="p", entries=[entry])
    assert plist.entries[0].ge == 16
    assert plist.entries[0].le is None


def test_daemon_and_host_config() -> None:
    daemon = DaemonConfig(name="d1", daemon_type="frr", asn=65000, router_id="1.1.1.1")
    assert daemon.topology_name == "default"
    host = HostConfig(name="h1", gateway_daemon="d1", gateway_ip="10.0.0.1", loopback_ip="1.1.1.2")
    assert host.loopback_network == "24"
    with pytest.raises(ValidationError):
        DaemonConfig.model_validate({"name": "d1"})


def test_network_models() -> None:
    net = NetworkConfig(name="n", subnet="10.0.0.0/24", gateway="10.0.0.1")
    assert net.driver == "bridge"
    iface = InterfaceConfig(name="eth0", ip_address="10.0.0.2/24")
    assert (iface.mtu, iface.state) == (1500, "up")
    tunnel = TunnelConfig(
        container_name="c", tunnel_name="gre1", local_ip="1.1.1.1", remote_ip="2.2.2.2", tunnel_ip="3.3.3.1"
    )
    assert (tunnel.ttl, tunnel.tunnel_network, tunnel.gre_key) == (64, "30", None)


def test_topology_config_parses_datetime() -> None:
    topo = TopologyConfig.model_validate({"name": "t", "created_at": "2026-01-02T03:04:05"})
    assert topo.created_at == datetime(2026, 1, 2, 3, 4, 5)
    assert topo.active is False


def test_package_reexports() -> None:
    assert netstream_common.__version__ == "0.1.0"
    assert netstream_common.RouteAttributes is RouteAttributes
    assert set(netstream_common.__all__) == {
        "RouteAttributes",
        "NeighborAttributes",
        "DaemonConfig",
        "HostConfig",
        "NetworkConfig",
        "InterfaceConfig",
    }
