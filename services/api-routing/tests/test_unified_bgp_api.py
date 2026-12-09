import importlib
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

unified = importlib.import_module("api-routing.unified_bgp_api")


class FakeManager:
    """A backend manager that records calls and returns canned values."""

    asn = 65003
    router_id = "192.0.2.14"

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.routes: list[dict[str, Any]] = []
        self.flowspec: list[dict[str, Any]] = []

    def record(self, name: str, **kwargs: Any) -> None:
        self.calls.append((name, kwargs))

    def get_all_routes(self) -> list[dict[str, Any]]:
        return self.routes

    def advertise_route(self, **kwargs: Any) -> None:
        self.record("advertise_route", **kwargs)

    def withdraw_route(self, prefix: str, cidr: str) -> None:
        self.record("withdraw_route", prefix=prefix, cidr=cidr)

    def get_route_status(self, prefix: str, cidr: str) -> dict[str, str]:
        return {"route": f"{prefix}/{cidr}"}

    def get_all_neighbors_full_state(self) -> list[dict[str, Any]]:
        return []

    def get_neighbor_routes(self, ip: str) -> dict[str, list[Any]]:
        return {"received_routes": [], "advertised_routes": [ip]}

    def configure_neighbor(self, **kwargs: Any) -> None:
        self.record("configure_neighbor", **kwargs)

    def delete_neighbor(self, ip: str) -> None:
        self.record("delete_neighbor", ip=ip)

    def list_route_maps(self) -> list[Any]:
        return []

    def list_prefix_lists(self) -> list[Any]:
        return []

    def save_config(self) -> str:
        return "saved"

    def get_flowspec_rules(self, family: str) -> list[dict[str, Any]]:
        return self.flowspec

    def add_flowspec_rule(self, family: str, match: dict[str, Any], actions: dict[str, Any]) -> None:
        self.record("add_flowspec_rule", family=family, match=match, actions=actions)

    def list_bmp_servers(self) -> list[Any]:
        return []

    def add_bmp_server(self, **kwargs: Any) -> None:
        self.record("add_bmp_server", **kwargs)


class BareManager:
    """A backend with none of the optional capabilities (no flowspec, BMP, route listing)."""


@pytest.fixture
def fake() -> FakeManager:
    return FakeManager()


@pytest.fixture
def client(fake: FakeManager, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    backends: dict[str, dict[str, Any]] = {
        "gobgp": {"manager": fake, "name": "GoBGP", "available": True},
        "frr": {"manager": BareManager(), "name": "FRR", "available": True},
        "exabgp": {"available": False, "error": "no config"},
    }
    monkeypatch.setattr(unified.backend_manager, "backends", backends)
    monkeypatch.setattr(unified.backend_manager, "default_backend", "gobgp")
    monkeypatch.delenv("DAEMON_NAME", raising=False)
    # No `with`: the lifespan would start the gRPC streaming monitor.
    yield TestClient(unified.app)


def test_root_describes_the_api_and_backends(client: TestClient) -> None:
    body = client.get("/").json()
    assert body["name"] == "Unified BGP API"
    assert body["default_backend"] == "gobgp"
    assert body["backends"]["gobgp"] == {
        "available": True,
        "name": "GoBGP",
        "error": None,
        "router_id": "192.0.2.14",
        "asn": 65003,
    }
    assert body["backends"]["exabgp"]["available"] is False
    assert body["backends"]["exabgp"]["error"] == "no config"


def test_backends_endpoint(client: TestClient) -> None:
    body = client.get("/backends").json()
    assert body["default_backend"] == "gobgp"
    assert set(body["backends"]) == {"gobgp", "frr", "exabgp"}


def test_unknown_route_is_404(client: TestClient) -> None:
    assert client.get("/no/such/route").status_code == 404


def test_unknown_backend_is_400(client: TestClient) -> None:
    resp = client.get("/route", params={"backend": "bird"})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Unknown backend: bird. Available: ['gobgp', 'frr', 'exabgp']"


def test_unavailable_backend_is_503(client: TestClient) -> None:
    resp = client.get("/route", params={"backend": "exabgp"})
    assert resp.status_code == 503
    assert resp.json()["detail"] == "Backend exabgp not available: no config"


def test_route_listing_returns_an_empty_list(client: TestClient) -> None:
    assert client.get("/route").json() == {"backend": "gobgp", "routes": [], "count": 0}


def test_route_listing_returns_routes(client: TestClient, fake: FakeManager) -> None:
    fake.routes = [{"prefix": "10.0.0.0/8"}]
    assert client.get("/route").json()["count"] == 1


def test_route_listing_is_501_when_unsupported(client: TestClient) -> None:
    resp = client.get("/route", params={"backend": "frr"})
    assert resp.status_code == 501
    assert "does not support listing routes" in resp.json()["detail"]


def test_advertise_route_passes_gobgp_attributes(client: TestClient, fake: FakeManager) -> None:
    resp = client.post(
        "/route/198.51.100.0/24",
        json={"next_hop": "192.0.2.1", "community": "65000:1", "as_path": "65001", "med": 5},
    )
    assert resp.status_code == 200
    assert resp.json()["message"] == "Advertised route 198.51.100.0/24"
    assert resp.json()["applied_attributes"] == {
        "next_hop": "192.0.2.1",
        "community": "65000:1",
        "as_path": "65001",
        "med": 5,
    }
    assert fake.calls == [
        (
            "advertise_route",
            {
                "prefix": "198.51.100.0",
                "cidr": "24",
                "next_hop": "192.0.2.1",
                "community": "65000:1",
                "ext_community": None,
                "as_path": "65001",
                "med": 5,
            },
        )
    ]


def test_advertise_route_rejects_a_negative_med(client: TestClient, fake: FakeManager) -> None:
    assert client.post("/route/10.0.0.0/8", json={"med": -1}).status_code == 422
    assert fake.calls == []


def test_withdraw_and_status(client: TestClient, fake: FakeManager) -> None:
    assert client.delete("/route/10.0.0.0/8").json() == {"backend": "gobgp", "message": "Withdrawn route 10.0.0.0/8"}
    assert fake.calls == [("withdraw_route", {"prefix": "10.0.0.0", "cidr": "8"})]
    assert client.get("/route/10.0.0.0/8").json() == {"backend": "gobgp", "result": {"route": "10.0.0.0/8"}}


def test_neighbors(client: TestClient) -> None:
    assert client.get("/neighbor").json() == {"backend": "gobgp", "neighbors": []}
    assert client.get("/neighbor/192.0.2.1").json() == {
        "backend": "gobgp",
        "received_routes": [],
        "advertised_routes": ["192.0.2.1"],
    }


def test_configure_and_delete_neighbor(client: TestClient, fake: FakeManager) -> None:
    resp = client.post("/neighbor/192.0.2.1", json={"remote_asn": 65001, "local_asn": 65003})
    assert resp.json() == {"backend": "gobgp", "message": "Neighbor 192.0.2.1 configured."}
    assert fake.calls[0] == (
        "configure_neighbor",
        {
            "ip": "192.0.2.1",
            "remote_as": 65001,
            "local_as": 65003,
            "out_policy": None,
            "in_policy": None,
            "description": "",
            "local_address": None,
            "ebgp_multihop": True,
            "ebgp_multihop_ttl": 255,
            "auth_password": None,
            "next_hop_self": False,
        },
    )
    assert client.delete("/neighbor/192.0.2.1").json()["message"] == "Neighbor 192.0.2.1 deleted."
    assert client.post("/neighbor/192.0.2.1", json={"remote_asn": 65001}).status_code == 422


def test_a_configured_neighbor_is_saved_with_its_asn_and_address(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved: list[dict[str, Any]] = []
    monkeypatch.setenv("DAEMON_NAME", "frr1")
    monkeypatch.setattr(unified.backend_manager, "save_bgp_peer", lambda **kwargs: saved.append(kwargs))
    client.post("/neighbor/172.31.50.2", json={"remote_asn": 65002, "local_asn": 65001, "local_address": "172.31.50.1"})
    assert saved == [
        {
            "daemon_name": "frr1",
            "peer_ip": "172.31.50.2",
            "peer_asn": 65002,
            "local_asn": 65001,
            "local_ip": "172.31.50.1",
        }
    ]


def test_restore_configures_peers_with_the_saved_asn_and_address(
    client: TestClient, fake: FakeManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FRR peers over a data network stayed Active after a reboot: restore used the router id as update-source."""
    monkeypatch.setenv("DAEMON_NAME", "frr1")
    monkeypatch.setenv("GOBGP_ASN", "65000")
    peers = [
        {"peer_ip": "172.31.50.2", "peer_asn": 65002, "local_asn": 65001, "local_ip": "172.31.50.1"},
        {"peer_ip": "10.9.9.9", "peer_asn": 65009, "local_asn": None, "local_ip": None},  # a row saved by older code
    ]
    monkeypatch.setattr(unified.backend_manager, "get_daemon_peers", lambda _name: peers)
    monkeypatch.setattr(unified.backend_manager, "get_daemon_routes", lambda _name: [])
    assert client.post("/restore").json()["restored_peers"] == 2
    configured = [kwargs for name, kwargs in fake.calls if name == "configure_neighbor"]
    assert [(c["ip"], c["local_as"], c["local_address"]) for c in configured] == [
        ("172.31.50.2", 65001, "172.31.50.1"),
        ("10.9.9.9", 65000, None),
    ]


def test_policy_and_prefix_list_listings_are_empty(client: TestClient) -> None:
    assert client.get("/policy").json() == {"backend": "gobgp", "policies": []}
    assert client.get("/prefix_list").json()["backend"] == "gobgp"


def test_save_config(client: TestClient) -> None:
    assert client.post("/save").json() == {"backend": "gobgp", "message": "Configuration saved", "output": "saved"}


def test_restore_needs_a_daemon_name(client: TestClient) -> None:
    assert client.post("/restore").json()["error"] == "DAEMON_NAME not set"


def test_flowspec_listing_and_unsupported_backend(client: TestClient, fake: FakeManager) -> None:
    assert client.get("/flowspec").json() == {"backend": "gobgp", "family": "ipv4", "rules": [], "count": 0}
    fake.flowspec = [{"id": 1}]
    assert client.get("/flowspec", params={"family": "ipv6"}).json()["count"] == 1
    assert client.get("/flowspec", params={"backend": "frr"}).status_code == 501


def test_add_flowspec_rule_passes_dicts_without_nones(client: TestClient, fake: FakeManager) -> None:
    resp = client.post(
        "/flowspec", json={"match": {"destination": "203.0.113.99/32"}, "actions": {"action": "discard"}}
    )
    assert resp.status_code == 200
    assert fake.calls == [
        (
            "add_flowspec_rule",
            {
                "family": "ipv4",
                "match": {"destination": "203.0.113.99/32"},
                "actions": {"action": "discard", "sample": False},
            },
        )
    ]
    bad = client.post("/flowspec", json={"match": {}, "actions": {"action": "explode"}})
    assert bad.status_code == 422


def test_bmp_endpoints(client: TestClient, fake: FakeManager) -> None:
    assert client.get("/bmp").json() == {"backend": "gobgp", "servers": []}
    assert client.get("/bmp", params={"backend": "frr"}).status_code == 501
    resp = client.post("/bmp", json={"address": "10.9.9.9"})
    assert resp.status_code == 200
    assert fake.calls[-1] == (
        "add_bmp_server",
        {"address": "10.9.9.9", "port": 11019, "route_monitoring_policy": "pre-policy", "statistics_timeout": 0},
    )


def test_status_for_exabgp_is_static(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(unified.backend_manager.backends, "exabgp", {"manager": FakeManager(), "available": True})
    assert client.get("/status", params={"backend": "exabgp"}).json() == {
        "backend": "exabgp",
        "status": "running",
        "info": "ExaBGP status available via process monitoring",
    }


def test_websocket_stats(client: TestClient) -> None:
    body = client.get("/ws/stats").json()
    assert set(body["by_channel"]) == {"neighbors", "routes", "bmp", "all"}


def test_backend_manager_get_status_skips_missing_manager() -> None:
    mgr = unified.BGPBackendManager()
    assert mgr.backends == {}
    assert mgr.get_status() == {"default_backend": mgr.default_backend, "backends": {}}
    with pytest.raises(unified.HTTPException) as exc:
        mgr.get_backend()
    assert exc.value.status_code == 400
