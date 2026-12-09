import importlib
import subprocess
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

gobgp_manager = importlib.import_module("api-routing.gobgp.gobgp_manager")
models = importlib.import_module("api-routing.common.models")


class FakeClient:
    """Stands in for PyGoBGP: records calls, returns canned data, raises on demand."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.results: dict[str, Any] = {}
        self.errors: dict[str, Exception] = {}

    def __getattr__(self, name: str) -> Any:
        def call(*args: Any, **kwargs: Any) -> Any:
            self.calls.append((name, args, kwargs))
            if name in self.errors:
                raise self.errors[name]
            return self.results.get(name)

        return call


@pytest.fixture
def client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def manager(client: FakeClient, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(gobgp_manager, "PyGoBGP", lambda address, port: client)
    return gobgp_manager.GoBGPManager(asn=65003, router_id="192.0.2.14", host="gobgp", port=50099)


def test_session_state_names() -> None:
    assert gobgp_manager.session_state_to_string(0) == "Idle"
    assert gobgp_manager.session_state_to_string(6) == "Established"
    assert gobgp_manager.session_state_to_string(5) == "OpenConfirm"
    assert gobgp_manager.session_state_to_string(42) == "unknown(42)"


def test_constructor_remembers_the_endpoint(manager: Any) -> None:
    assert (manager.asn, manager.router_id, manager.host, manager.port) == (65003, "192.0.2.14", "gobgp", 50099)


def test_advertise_route_builds_pygobgp_attributes(manager: Any, client: FakeClient) -> None:
    manager.advertise_route(
        "198.51.100.0",
        "24",
        next_hop="192.0.2.1",
        community="65000:1 65000:2",
        ext_community="rt 65000:100 soo 65000:200 stray",
        as_path="65001 65002",
        med=0,
    )
    assert client.calls == [
        (
            "advertise_route",
            (
                "198.51.100.0/24",
                "192.0.2.1",
                {
                    "as_path": [65001, 65002],
                    "communities": ["65000:1", "65000:2"],
                    "extended_communities": ["rt 65000:100", "soo 65000:200"],
                    "med": 0,
                },
            ),
            {},
        )
    ]


def test_advertise_route_defaults_next_hop_to_router_id_and_no_attributes(manager: Any, client: FakeClient) -> None:
    manager.advertise_route("10.0.0.0", "8")
    assert client.calls == [("advertise_route", ("10.0.0.0/8", "192.0.2.14", None), {})]


def test_advertise_route_failure_is_http_500(manager: Any, client: FakeClient) -> None:
    client.errors["advertise_route"] = RuntimeError("grpc down")
    with pytest.raises(HTTPException) as exc:
        manager.advertise_route("10.0.0.0", "8")
    assert exc.value.status_code == 500
    assert exc.value.detail == "Failed to advertise route: grpc down"


def test_withdraw_route(manager: Any, client: FakeClient) -> None:
    manager.withdraw_route("10.0.0.0", "8")
    assert client.calls == [("withdraw_route", ("10.0.0.0/8",), {})]
    client.errors["withdraw_route"] = RuntimeError("nope")
    with pytest.raises(HTTPException) as exc:
        manager.withdraw_route("10.0.0.0", "8")
    assert exc.value.status_code == 500


def test_route_status_and_listing(manager: Any, client: FakeClient) -> None:
    client.results["get_rib"] = [{"prefix": "10.0.0.0/8", "next_hop": "1.1.1.1"}]
    assert manager.get_route_status("10.0.0.0", "8") == {"prefix": "10.0.0.0/8", "next_hop": "1.1.1.1"}
    assert manager.get_route_status("11.0.0.0", "8") == {"error": "Route 11.0.0.0/8 not found"}
    assert manager.get_all_routes() == [{"prefix": "10.0.0.0/8", "next_hop": "1.1.1.1"}]
    client.errors["get_rib"] = RuntimeError("x")
    with pytest.raises(HTTPException):
        manager.get_all_routes()


def test_neighbor_routes_falls_back_to_empty_on_error(manager: Any, client: FakeClient) -> None:
    client.results["get_rib"] = ["rx"]
    client.results["get_advertised_routes"] = ["tx"]
    assert manager.get_neighbor_routes("192.0.2.1") == {"received_routes": ["rx"], "advertised_routes": ["tx"]}
    client.errors["get_advertised_routes"] = RuntimeError("x")
    assert manager.get_neighbor_routes("192.0.2.1") == {"received_routes": [], "advertised_routes": []}


def test_configure_neighbor_replaces_an_existing_peer(manager: Any, client: FakeClient) -> None:
    manager.configure_neighbor("192.0.2.1", 65001, 65003, "edge", afi_safis=["ipv4-unicast"])
    assert [name for name, _, _ in client.calls] == ["delete_neighbor", "add_neighbor"]
    assert client.calls[1][2] == {
        "neighbor_address": "192.0.2.1",
        "peer_as": 65001,
        "local_as": 65003,
        "enable_flowspec": True,
        "afi_safis": ["ipv4-unicast"],
    }


def test_configure_neighbor_survives_missing_peer_but_not_add_failure(manager: Any, client: FakeClient) -> None:
    client.errors["delete_neighbor"] = RuntimeError("no such peer")
    manager.configure_neighbor("192.0.2.1", 65001, 65003, "edge", enable_flowspec=False)
    assert client.calls[-1][2]["enable_flowspec"] is False
    client.errors["add_neighbor"] = RuntimeError("bad")
    with pytest.raises(HTTPException) as exc:
        manager.configure_neighbor("192.0.2.1", 65001, 65003, "edge")
    assert exc.value.detail == "Failed to configure neighbor: bad"


def test_bring_up_neighbor_only_configures_unknown_peers(manager: Any, client: FakeClient) -> None:
    client.results["get_neighbor"] = {"state": "x"}
    manager.bring_up_neighbor("192.0.2.1", 65001)
    assert [name for name, _, _ in client.calls] == ["get_neighbor"]
    client.calls.clear()
    client.results["get_neighbor"] = None
    manager.bring_up_neighbor("192.0.2.1", 65001)
    assert [name for name, _, _ in client.calls] == ["get_neighbor", "delete_neighbor", "add_neighbor"]
    assert client.calls[-1][2]["local_as"] == 65003


def test_bring_up_neighbor_handles_peer_not_found(manager: Any, client: FakeClient) -> None:
    client.errors["get_neighbor"] = gobgp_manager.PeerNotFound("gone")
    manager.bring_up_neighbor("192.0.2.1", 65001)
    assert client.calls[-1][0] == "add_neighbor"


def test_shut_down_and_delete_neighbor_remove_the_peer(manager: Any, client: FakeClient) -> None:
    manager.shut_down_neighbor("192.0.2.1")
    manager.delete_neighbor("192.0.2.2")
    assert client.calls == [
        ("delete_neighbor", (), {"address": "192.0.2.1"}),
        ("delete_neighbor", (), {"address": "192.0.2.2"}),
    ]
    client.errors["delete_neighbor"] = RuntimeError("x")
    with pytest.raises(HTTPException):
        manager.shut_down_neighbor("192.0.2.1")


def test_get_all_neighbors_full_state_maps_peer_objects(manager: Any, client: FakeClient) -> None:
    sent = SimpleNamespace(total=10, update=3)
    received = SimpleNamespace(total=9, update=2)
    peer = SimpleNamespace(
        conf=SimpleNamespace(neighbor_address="192.0.2.1", peer_asn=65001, admin_down=False, description="edge"),
        state=SimpleNamespace(
            local_asn=0, session_state=6, router_id="1.1.1.1", messages=SimpleNamespace(sent=sent, received=received)
        ),
        timers=SimpleNamespace(state=SimpleNamespace(uptime=None)),
    )
    client.results["get_all_neighbors"] = [peer]
    client.results["get_rib"] = ["rx"]
    client.results["get_advertised_routes"] = ["tx"]
    (neighbor,) = manager.get_all_neighbors_full_state()
    assert neighbor["neighbor_ip"] == "192.0.2.1"
    assert neighbor["remote_as"] == 65001
    assert neighbor["local_as"] == 65003  # peer reports 0: falls back to our ASN
    assert neighbor["state"] == "Established"
    assert neighbor["description"] == "edge"
    assert neighbor["remote_router_id"] == "1.1.1.1"
    assert (neighbor["msg_sent"], neighbor["msg_rcvd"]) == (10, 9)
    assert (neighbor["updates_sent"], neighbor["updates_rcvd"]) == (3, 2)
    assert (neighbor["uptime"], neighbor["uptime_str"]) == (0, "00:00:00")
    assert neighbor["advertised_routes"] == ["tx"]
    assert neighbor["received_routes"] == ["rx"]


def test_get_all_neighbors_full_state_returns_empty_when_the_client_fails(manager: Any, client: FakeClient) -> None:
    client.errors["get_all_neighbors"] = RuntimeError("x")
    assert manager.get_all_neighbors_full_state() == []


def test_policy_management_is_not_implemented(manager: Any) -> None:
    policy = models.PolicyDefinition(terms=[])
    prefix_list = models.PrefixListDefinition(prefixes=[])
    calls: list[Callable[[], Any]] = [
        lambda: manager.create_or_update_policy("P", policy),
        lambda: manager.delete_policy("P"),
        lambda: manager.create_or_update_prefix_list("L", prefix_list),
        lambda: manager.delete_prefix_list("L"),
    ]
    for call in calls:
        with pytest.raises(HTTPException) as exc:
            call()
        assert exc.value.status_code == 501
    assert manager.list_route_maps() == []
    assert manager.list_prefix_lists() == []
    assert manager.list_bmp_servers() == []
    assert manager.save_config().startswith("GoBGP configuration changes are runtime only")


def test_global_status(manager: Any, client: FakeClient) -> None:
    client.results["get_global_config"] = {"asn": 65003, "listening_addresses": ["0.0.0.0"]}
    assert manager.get_global_status() == {
        "status": "running",
        "asn": 65003,
        "router_id": "192.0.2.14",
        "listening_port": 50099,
        "listening_addresses": ["0.0.0.0"],
    }
    client.errors["get_global_config"] = RuntimeError("x")
    with pytest.raises(HTTPException):
        manager.get_global_status()


def test_flowspec_rules(manager: Any, client: FakeClient) -> None:
    manager.add_flowspec_rule("ipv4", {"destination": "10.0.0.1/32"}, {"action": "discard"})
    manager.delete_flowspec_rule("ipv4", {"destination": "10.0.0.1/32"})
    assert client.calls == [
        (
            "add_flowspec_rule",
            (),
            {"family": "ipv4", "rules": {"destination": "10.0.0.1/32"}, "actions": {"action": "discard"}},
        ),
        ("delete_flowspec_rule", (), {"family": "ipv4", "rules": {"destination": "10.0.0.1/32"}}),
    ]
    client.results["get_flowspec_rules"] = [{"id": 1}]
    assert manager.get_flowspec_rules() == [{"id": 1}]
    client.errors["get_flowspec_rules"] = RuntimeError("x")
    assert manager.get_flowspec_rules() == []
    client.errors["add_flowspec_rule"] = RuntimeError("x")
    with pytest.raises(HTTPException):
        manager.add_flowspec_rule("ipv4", {}, {})


def test_bmp_server_add_conflict_and_delete(manager: Any, client: FakeClient) -> None:
    manager.add_bmp_server("10.9.9.9", route_monitoring_policy="all")
    assert client.calls[0] == (
        "add_bmp_server",
        (),
        {
            "address": "10.9.9.9",
            "port": 11019,
            "route_monitoring_policy": "all",
            "statistics_timeout": 0,
            "route_mirroring_enabled": False,
        },
    )
    client.errors["add_bmp_server"] = RuntimeError("BMP server Already Configured")
    with pytest.raises(HTTPException) as exc:
        manager.add_bmp_server("10.9.9.9")
    assert exc.value.status_code == 409
    client.errors["add_bmp_server"] = RuntimeError("other")
    with pytest.raises(HTTPException) as exc:
        manager.add_bmp_server("10.9.9.9")
    assert exc.value.status_code == 500
    manager.delete_bmp_server("10.9.9.9", 11020)
    assert client.calls[-1] == ("delete_bmp_server", (), {"address": "10.9.9.9", "port": 11020})


def test_event_watcher_passes_filters_and_reraises(manager: Any, client: FakeClient) -> None:
    def callback(event: dict[str, Any]) -> None:
        return None

    manager.start_event_watcher(callback, peer_address="192.0.2.1")
    assert client.calls[-1] == (
        "watch_events",
        (),
        {"callback": callback, "peer_address": "192.0.2.1", "table_type": None},
    )
    client.errors["watch_events"] = RuntimeError("stream broke")
    with pytest.raises(RuntimeError, match="stream broke"):
        manager.start_event_watcher(callback)


def test_netflow_collector_restarts_softflowd(manager: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[list[str]] = []
    popens: list[list[str]] = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kwargs: runs.append(cmd))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd: popens.append(cmd))
    manager.add_netflow_collector("10.9.9.9", 2056)
    manager.remove_netflow_collector("10.9.9.9", 2056)
    assert runs == [["pkill", "-9", "softflowd"], ["pkill", "-9", "softflowd"]]
    assert popens == [["softflowd", "-i", "any", "-n", "10.9.9.9:2056", "-v", "5", "-t", "maxlife=60"]]
