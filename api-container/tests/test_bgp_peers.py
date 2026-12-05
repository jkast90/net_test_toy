"""BGP peers: rows the daemons save themselves are completed, so activate and restores have an ASN and an address."""

import importlib
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests
from fastapi.testclient import TestClient

pytestmark = pytest.mark.usefixtures("app_module")


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Any]:
    database = load("core.database").Database(str(tmp_path / "t.db"))
    database.create_topology("lab1")
    database.create_network("transit", "10.0.0.0/24", "10.0.0.254", topology_name="lab1")
    for name, asn, ip, port in (("frr1", 65001, "192.168.70.11", 6001), ("frr2", 65002, "192.168.70.12", 6002)):
        database.create_daemon(name, "frr", asn, ip, ip, port, topology_name="lab1")
    database.create_bgp_session(
        "frr1", "172.31.50.1", "frr2", "172.31.50.2", 65001, 65002, "transit", topology_name="lab1"
    )
    yield database
    database.close()


def test_resolve_peer_local_takes_the_asn_from_the_daemon_and_the_address_from_the_session(db: Any) -> None:
    assert db.resolve_peer_local("frr1", "172.31.50.2") == (65001, "172.31.50.1")
    assert db.resolve_peer_local("frr2", "172.31.50.1") == (65002, "172.31.50.2")
    assert db.resolve_peer_local("frr1", "10.9.9.9") == (65001, None)  # no session: the address stays unknown
    assert db.resolve_peer_local("ghost", "10.9.9.9") == (None, None)


def configure(db: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    posted: list[tuple[str, dict[str, Any]]] = []

    def post(url: str, json: dict[str, Any], timeout: int) -> SimpleNamespace:
        posted.append((url, json))
        return SimpleNamespace(status_code=200, text="")

    monkeypatch.setattr(requests, "post", post)
    topology = load("managers.topology_manager").TopologyManager(
        SimpleNamespace(containers=None),
        db,
        daemon_manager=SimpleNamespace(reset_networking=lambda _name: {}),
    )
    results: dict[str, Any] = {
        "errors": [],
        "bgp_peers_configured": [],
        "routes_advertised": [],
        "ipsec_links_restored": [],
    }
    topology.configure_topology("lab1", results)
    return results, posted


def test_activate_leaves_a_session_peer_to_reset_networking(db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The daemons POST /bgp/peers with no local_asn: step 6 sent null and every peer answered 422. A session's peer is
    configured by step 5.5 with the right ASN and address, so step 6 no longer posts it a second time."""
    db.create_bgp_peer("frr1", "172.31.50.2", 65002)  # as the daemon saves it
    results, posted = configure(db, monkeypatch)
    assert results["errors"] == [] and posted == []


def test_activate_deploys_a_peer_outside_any_session_with_the_daemons_asn(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.create_bgp_peer("frr1", "10.0.0.9", 65009)  # a peer added by hand: no session, no local_asn
    results, posted = configure(db, monkeypatch)
    assert results["errors"] == []
    assert posted == [("http://frr1:5000/neighbor/10.0.0.9", {"remote_asn": 65009, "local_asn": 65001})]


def test_a_peer_saved_by_a_daemon_is_completed_from_its_session(client: TestClient, app_module: Any) -> None:
    manager = app_module.container_manager
    manager.db.create_topology("peerfill")
    manager.db.create_daemon("pf1", "frr", 65011, "192.168.70.51", "192.168.70.51", 6051, topology_name="peerfill")
    manager.db.create_bgp_session(
        "pf1", "172.31.70.1", "pf2", "172.31.70.2", 65011, 65012, "transit", topology_name="peerfill"
    )

    response = client.post("/bgp/peers", json={"local_daemon": "pf1", "peer_ip": "172.31.70.2", "peer_asn": 65012})

    assert response.status_code == 200, response.text
    (row,) = manager.db.get_daemon_peers("pf1")
    assert (row["local_asn"], row["local_ip"]) == (65011, "172.31.70.1")
