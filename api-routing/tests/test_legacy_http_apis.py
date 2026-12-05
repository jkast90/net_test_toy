"""frr_api and gobgp_http_api are standalone scripts: they import their siblings by flat name
(`from connection_manager import manager`) because their own directory was the working directory.
The tests provide those names, with the managers faked, and then import the modules for real."""

import importlib
import sys
import types
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient


class Recorder:
    """Records every method call; per-method return values come from `results`."""

    def __init__(self, **results: Any) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.results = results

    def __getattr__(self, name: str) -> Any:
        def call(*args: Any, **kwargs: Any) -> Any:
            self.calls.append((name, args, kwargs))
            return self.results.get(name)

        return call


# --- frr_api ---------------------------------------------------------------------------


@pytest.fixture
def frr_api() -> Iterator[Any]:
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(sys.modules, "connection_manager", importlib.import_module("api-routing.frr.connection_manager"))
        mp.setitem(sys.modules, "frr_manager", importlib.import_module("api-routing.frr.frr_manager"))
        mp.delitem(sys.modules, "api-routing.frr.frr_api", raising=False)
        module = importlib.import_module("api-routing.frr.frr_api")
        mp.setattr(module, "frr", Recorder(list_route_maps=[], list_prefix_lists=[], save_config="saved"))
        yield module
        sys.modules.pop("api-routing.frr.frr_api", None)


def test_frr_api_defaults_to_vtysh_mode(frr_api: Any) -> None:
    body = TestClient(frr_api.app).get("/api/status").json()
    assert body == {
        "mode": "vtysh",
        "grpc_available": False,
        "grpc_enabled": False,
        "asn": 65002,
        "router_id": "192.168.70.12",
    }


def test_frr_api_unknown_route_is_404(frr_api: Any) -> None:
    assert TestClient(frr_api.app).get("/nope").status_code == 404


def test_frr_api_empty_lists(frr_api: Any) -> None:
    client = TestClient(frr_api.app)
    assert client.get("/policy").json() == {"policies": []}
    assert client.get("/prefix_list").json() == {"prefix_lists": []}


def test_frr_api_advertise_route_via_vtysh(frr_api: Any) -> None:
    resp = TestClient(frr_api.app).post(
        "/route/10.0.0.0/8", json={"next_hop": "192.0.2.1", "extended_community": "rt 1:1"}
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "message": "Advertised route 10.0.0.0/8 via vtysh",
        "applied_attributes": {"next_hop": "192.0.2.1", "extended_community": "rt 1:1"},
        "method": "vtysh",
    }
    assert frr_api.frr.calls == [
        (
            "advertise_route",
            (),
            {"prefix": "10.0.0.0", "cidr": "8", "next_hop": "192.0.2.1", "community": None, "ext_community": "rt 1:1"},
        )
    ]


def test_frr_api_withdraw_and_neighbor_routes(frr_api: Any) -> None:
    client = TestClient(frr_api.app)
    assert client.delete("/route/10.0.0.0/8").json()["method"] == "vtysh"
    assert frr_api.frr.calls[-1] == ("withdraw_route", ("10.0.0.0", "8"), {})
    frr_api.frr.results["get_all_neighbors_full_state"] = []
    assert client.get("/neighbor").json() == {"neighbors": []}
    frr_api.frr.results["get_neighbor_routes"] = {"received_routes": [], "advertised_routes": []}
    assert client.get("/neighbor/192.0.2.1").json() == {"received_routes": [], "advertised_routes": []}
    assert frr_api.frr.calls[-1] == ("get_neighbor_routes", ("192.0.2.1",), {})


def test_frr_api_neighbor_up_and_down(frr_api: Any) -> None:
    client = TestClient(frr_api.app)
    assert client.post("/neighbor/status/192.0.2.1", json={"remote_asn": 65001}).json() == {
        "message": "Neighbor 192.0.2.1 brought up"
    }
    assert client.delete("/neighbor/status/192.0.2.1").json() == {"message": "Neighbor 192.0.2.1 shut down"}
    assert [c[0] for c in frr_api.frr.calls] == ["bring_up_neighbor", "shut_down_neighbor"]
    assert client.post("/neighbor/status/192.0.2.1", json={}).status_code == 422


def test_frr_api_save(frr_api: Any) -> None:
    assert TestClient(frr_api.app).post("/save").json() == {"message": "FRR configuration saved", "output": "saved"}


# --- gobgp_http_api --------------------------------------------------------------------


@pytest.fixture
def gobgp_http_api() -> Iterator[Any]:
    fake_manager_module = types.ModuleType("gobgp_manager")
    fake_manager_module.__dict__["GoBGPManager"] = lambda **kwargs: Recorder(get_global_status={"status": "running"})
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(sys.modules, "gobgp_manager", fake_manager_module)
        mp.setitem(sys.modules, "_pygobgp_path", importlib.import_module("api-routing.gobgp._pygobgp_path"))
        mp.setitem(sys.modules, "connection_manager", importlib.import_module("api-routing.gobgp.connection_manager"))
        mp.setitem(sys.modules, "event_handler", importlib.import_module("api-routing.gobgp.event_handler"))
        mp.setitem(sys.modules, "models", importlib.import_module("api-routing.common.models"))
        mp.setitem(sys.modules, "route_monitor", importlib.import_module("api-routing.gobgp.route_monitor"))
        mp.delitem(sys.modules, "api-routing.gobgp.gobgp_http_api", raising=False)
        module = importlib.import_module("api-routing.gobgp.gobgp_http_api")
        yield module
        sys.modules.pop("api-routing.gobgp.gobgp_http_api", None)


def test_gobgp_http_api_status(gobgp_http_api: Any) -> None:
    assert TestClient(gobgp_http_api.app).get("/status").json() == {"status": "running"}


def test_gobgp_http_api_unknown_route_is_404(gobgp_http_api: Any) -> None:
    assert TestClient(gobgp_http_api.app).get("/nope").status_code == 404


def test_gobgp_http_api_monitor_lists_start_empty(gobgp_http_api: Any) -> None:
    client = TestClient(gobgp_http_api.app)
    assert client.get("/monitor/routes").json() == {"routes": []}
    assert client.get("/monitor/policies").json() == {"policies": []}
    assert client.get("/events/webhooks").json() == {"webhooks": []}


def test_gobgp_http_api_advertise_route(gobgp_http_api: Any) -> None:
    resp = TestClient(gobgp_http_api.app).post("/route/10.0.0.0/8", json={"as_path": "65001", "med": 3})
    assert resp.json() == {
        "message": "Advertised route 10.0.0.0/8",
        "applied_attributes": {"as_path": "65001", "med": 3},
    }
    assert gobgp_http_api.gobgp.calls == [
        (
            "advertise_route",
            (),
            {
                "prefix": "10.0.0.0",
                "cidr": "8",
                "next_hop": None,
                "community": None,
                "ext_community": None,
                "as_path": "65001",
                "med": 3,
            },
        )
    ]


def test_gobgp_http_api_monitor_policy_lifecycle(gobgp_http_api: Any) -> None:
    client = TestClient(gobgp_http_api.app)
    created = client.post(
        "/monitor/policy",
        json={"name": "block", "match_type": "as_path", "pattern": "64512", "action_type": "reject"},
    )
    assert created.status_code == 200
    assert created.json()["policy"]["action_type"] == "reject"
    assert client.get("/monitor/policies").json() == {
        "policies": [{"name": "block", "enabled": True, "match_all": True, "criteria_count": 1, "actions_count": 1}]
    }
    assert client.delete("/monitor/policy/block").json() == {"message": "Policy 'block' deleted"}
    assert client.get("/monitor/policies").json() == {"policies": []}


def test_gobgp_http_api_invalid_policy_parameter_is_400(gobgp_http_api: Any) -> None:
    resp = TestClient(gobgp_http_api.app).post(
        "/monitor/policy",
        json={"name": "bad", "match_type": "colour", "pattern": "x", "action_type": "reject"},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"].startswith("Invalid parameter:")


def test_gobgp_http_api_flowspec_add_and_delete(gobgp_http_api: Any) -> None:
    client = TestClient(gobgp_http_api.app)
    rule = {"match": {"destination": "203.0.113.99/32"}, "actions": {"action": "discard"}}
    assert client.post("/flowspec", json=rule).status_code == 200
    assert gobgp_http_api.gobgp.calls[-1] == (
        "add_flowspec_rule",
        (),
        {
            "family": "ipv4",
            "match": {"destination": "203.0.113.99/32"},
            "actions": {"action": "discard", "sample": False},
        },
    )
    assert client.request("DELETE", "/flowspec", json=rule).json() == {
        "message": "FlowSpec rule deleted successfully",
        "match": {"destination": "203.0.113.99/32"},
    }


def test_gobgp_http_api_webhooks_and_event_watcher(gobgp_http_api: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(gobgp_http_api.app)
    manager = gobgp_http_api.event_webhook_manager
    monkeypatch.setattr(manager, "webhooks", [])
    started: list[str | None] = []
    monkeypatch.setattr(manager, "start", lambda gobgp_manager, peer_address=None: started.append(peer_address))
    assert client.post("/events/webhooks", json={"url": "http://h/hook"}).json()["webhook"] == {
        "url": "http://h/hook",
        "events": ["peer", "table"],
    }
    assert [w["url"] for w in client.get("/events/webhooks").json()["webhooks"]] == ["http://h/hook"]
    assert client.post("/events/start", params={"peer_address": "192.0.2.1"}).json()["webhooks"] == 1
    assert started == ["192.0.2.1"]
    assert client.delete("/events/webhooks", params={"url": "http://h/hook"}).json()["url"] == "http://h/hook"
    assert manager.webhooks == []
