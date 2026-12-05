"""The containerlab renderer: the reference sample, determinism, the schema, and the structural rules."""

import importlib
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft7Validator

# the package has an import cycle that only resolves when core.container_api is loaded first
pytestmark = pytest.mark.usefixtures("app_module")

DATA = Path(__file__).parent / "data"


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


def schema() -> dict[str, Any]:
    """containerlab's published schema; Python's re lacks \\p{..}, which it uses only in identifier patterns."""

    def fix(node: Any) -> Any:
        if isinstance(node, dict):
            return {
                k: (re.sub(r"\\p\{[A-Za-z]+\}", r"\\w", v) if k == "pattern" and isinstance(v, str) else fix(v))
                for k, v in node.items()
            }
        if isinstance(node, list):
            return [fix(i) for i in node]
        return node

    loaded: dict[str, Any] = fix(json.loads((DATA / "clab.schema.json").read_text()))
    return loaded


def errors(document: dict[str, Any]) -> list[str]:
    return [e.message[:200] for e in Draft7Validator(schema()).iter_errors(document)]


def snapshot(external: bool = False, **overrides: Any) -> Any:
    daemons = [
        {"name": n, "daemon_type": t, "asn": asn, "router_id": ip, "ip_address": ip, "api_port": port}
        for n, t, asn, ip, port in (
            ("gobgp1", "gobgp", 65001, "192.168.70.11", 6001),
            ("frr1", "frr", 65002, "192.168.70.12", 6002),
            ("exabgp1", "exabgp", 65003, "192.168.70.13", 6003),
        )
    ]
    hosts = [
        {
            "name": "host1",
            "gateway_daemon": "gobgp1",
            "gateway_ip": "10.0.1.11",
            "container_ip": "192.168.70.21",
            "loopback_ip": "10.99.0.1",
            "loopback_network": "24",
            "api_port": 8001,
        }
    ]
    networks = [
        {
            "name": "transit",
            "subnet": "10.0.1.0/24",
            "gateway": "10.0.1.1",
            "driver": "bridge",
            "bridge_name": "nbtransit",
        }
    ]
    attachments = [
        {"id": i, "node": n, "network": "transit", "ifname": "eth1", "host_ifname": f"l{i}", "via": "clab", "ipv4": ip}
        for i, (n, ip) in enumerate(
            (
                ("gobgp1", "10.0.1.11/24"),
                ("frr1", "10.0.1.12/24"),
                ("exabgp1", "10.0.1.13/24"),
                ("host1", "10.0.1.21/24"),
            ),
            start=1,
        )
    ]
    if external:
        networks.append(
            {
                "name": "external-lan",
                "subnet": "10.0.0.0/24",
                "gateway": "10.0.0.1",
                "driver": "macvlan",
                "parent_interface": "dongle0",
            }
        )
        attachments.append(
            {
                "id": 5,
                "node": "host1",
                "network": "external-lan",
                "ifname": "eth2",
                "via": "clab",
                "ipv4": "10.0.0.50/24",
            }
        )
    taps = [
        {
            "container_name": "frr1",
            "network_name": "transit",
            "collector_ip": "192.168.70.20",
            "collector_port": 2055,
            "netflow_version": 5,
            "status": "active",
        }
    ]
    base: dict[str, Any] = {
        "topology": "lab1",
        "labs_dir": "/srv/ntt/labs",
        "management_network": "netstream_lab_builder_network",
        "mgmt_subnet": "192.168.70.0/24",
        "mgmt_gateway": "192.168.70.1",
        "networks": networks,
        "daemons": daemons,
        "hosts": hosts,
        "attachments": attachments,
        "taps": taps,
    }
    base.update(overrides)
    return load("backends.clab_render").Snapshot(**base)


def render(**kwargs: Any) -> Any:
    return load("backends.clab_render").render(snapshot(**kwargs))


def test_matches_the_reference_sample_and_validates() -> None:
    rendered = render()
    assert rendered.document == yaml.safe_load((DATA / "ntt-lab1.clab.yml").read_text())
    assert errors(rendered.document) == []


def test_external_macvlan_variant_matches_its_sample_and_validates() -> None:
    rendered = render(external=True)
    assert rendered.document == yaml.safe_load((DATA / "ntt-lab1-external.clab.yml").read_text())
    assert errors(rendered.document) == []


def test_render_is_deterministic_whatever_the_row_order() -> None:
    first = snapshot()
    shuffled = snapshot(
        daemons=list(reversed(first.daemons)),
        attachments=list(reversed(first.attachments)),
        networks=list(reversed(first.networks)),
    )
    render_module = load("backends.clab_render")
    a, b = render_module.render(first), render_module.render(shuffled)
    assert a.text == b.text
    assert a.sha256 == b.sha256


def test_absent_nodes_and_their_links_and_taps_are_not_rendered() -> None:
    snap = snapshot()
    daemons = [{**d, "desired_state": "absent" if d["name"] == "frr1" else "present"} for d in snap.daemons]
    rendered = load("backends.clab_render").render(snapshot(daemons=daemons))
    nodes = rendered.document["topology"]["nodes"]
    assert "frr1" not in nodes and "tap-frr1-transit" not in nodes
    assert all("frr1" not in str(link) for link in rendered.document["topology"]["links"])
    assert errors(rendered.document) == []


def test_nothing_that_changes_on_a_live_edit_is_rendered() -> None:
    text = render().text
    for volatile in ("ip addr", "gre", "ipsec", "10.0.1.11/24", "10.99.0.1/24", "ip route"):
        assert volatile not in text.split("topology:", 1)[1]
    assert render().addresses[0] == {"node": "gobgp1", "iface": "eth1", "cidr": "10.0.1.11/24"}


def test_management_network_is_never_a_bridge_link() -> None:
    snap = snapshot()
    transit_as_mgmt = snapshot(management_network="transit")
    assert any(n.get("kind") == "bridge" for n in render().document["topology"]["nodes"].values())
    nodes = load("backends.clab_render").render(transit_as_mgmt).document["topology"]["nodes"]
    assert not any(n.get("kind") == "bridge" for n in nodes.values())
    assert snap.management_network != "transit"


def test_ipvlan_networks_are_left_to_docker() -> None:
    snap = snapshot()
    networks = [
        *snap.networks,
        {"name": "lan", "subnet": "192.168.50.0/24", "gateway": "192.168.50.1", "driver": "ipvlan"},
    ]
    attachments = [
        *snap.attachments,
        {
            "id": 9,
            "node": "host1",
            "network": "lan",
            "ifname": "eth2",
            "host_ifname": None,
            "via": "docker",
            "ipv4": None,
        },
    ]
    rendered = load("backends.clab_render").render(snapshot(networks=networks, attachments=attachments))
    assert "lan" not in json.dumps(rendered.document["topology"]["links"])
    assert errors(rendered.document) == []


def test_links_use_mtu_1500_and_stable_names() -> None:
    links = render().document["topology"]["links"]
    assert [link["endpoints"] for link in links][0] == ["gobgp1:eth1", "nbtransit:l1"]
    assert {link["mtu"] for link in links} == {1500}


def test_delta_rows_are_asserted() -> None:
    """The documented differences from the Docker path (DESIGN.md Delta rows): restart policy, labels, env."""
    nodes = render().document["topology"]["nodes"]
    gobgp = nodes["gobgp1"]
    assert gobgp["restart-policy"] == "no"  # C-12
    assert gobgp["labels"]["netstream.api_port"] == "6001"  # C-1: the Docker path never set it
    assert gobgp["env"]["CONTAINER_API_URL"] == "http://container-manager:5000"  # C-13
    assert "sysctls" not in nodes["host1"]  # C-2: hosts have none
    assert nodes["host1"]["cmd"] == "/clab/wait-intfs.sh /entrypoint.sh"
    assert gobgp["mgmt-ipv4"] == "192.168.70.11"


def test_bridge_and_lab_names() -> None:
    module = load("backends.clab_render")
    assert module.lab_name("my-lab 1") == "ntt_my_lab_1"
    name = module.bridge_name_for("lab1", "transit")
    assert len(name) <= 15 and name == module.bridge_name_for("lab1", "transit")
    assert name != module.bridge_name_for("lab2", "transit")
    assert module.with_prefix("10.0.1.5", "10.0.1.0/24") == "10.0.1.5/24"
    assert module.with_prefix("10.0.1.5/25", "10.0.1.0/24") == "10.0.1.5/25"


def test_host_without_a_container_ip_gets_no_mgmt_address() -> None:
    snap = snapshot()
    hosts = [{**snap.hosts[0], "container_ip": "auto"}]
    nodes = load("backends.clab_render").render(snapshot(hosts=hosts)).document["topology"]["nodes"]
    assert "mgmt-ipv4" not in nodes["host1"]
