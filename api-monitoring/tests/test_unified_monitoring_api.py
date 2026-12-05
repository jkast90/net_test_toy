from collections.abc import Iterator

import bmp_server
import netflow_collector
import pytest
import unified_monitoring_api as unified
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def clean_state() -> Iterator[None]:
    for store in (
        bmp_server.bmp_peers,
        bmp_server.bmp_routes,
        bmp_server.peer_sources,
        netflow_collector.flows_storage,
    ):
        store.clear()
    yield
    for store in (
        bmp_server.bmp_peers,
        bmp_server.bmp_routes,
        bmp_server.peer_sources,
        netflow_collector.flows_storage,
    ):
        store.clear()


@pytest.fixture
def client() -> TestClient:
    # No `with`: the lifespan (which opens the BMP and NetFlow listeners) is not run.
    return TestClient(unified.app)


def test_both_collectors_load() -> None:
    assert unified.BMP_AVAILABLE
    assert unified.NETFLOW_AVAILABLE
    assert unified.collector is netflow_collector.collector
    assert unified.bmp_peers is bmp_server.bmp_peers


def test_root(client: TestClient) -> None:
    body = client.get("/").json()
    assert body["service"] == "NetStream Monitoring API"
    assert body["version"] == "2.0"
    assert body["services"]["bmp"] == {"available": True, "port": 11019, "peers_count": 0}
    assert body["services"]["netflow"] == {"available": True, "port": 2055, "flows_count": 0}
    assert body["endpoints"] == {"bmp": "/bmp/*", "netflow": "/netflow/*"}


def test_root_reflects_env_ports(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BMP_LISTEN_PORT", "11111")
    monkeypatch.setenv("NETFLOW_PORT", "9995")
    body = client.get("/").json()
    assert body["services"]["bmp"]["port"] == 11111
    assert body["services"]["netflow"]["port"] == 9995


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {
        "status": "healthy",
        "services": {
            "bmp": {"status": "running", "peers": 0, "port": 11019},
            "netflow": {"status": "running", "flows": 0, "port": 2055},
        },
    }


def test_health_counts_collector_state(client: TestClient) -> None:
    bmp_server.bmp_peers["192.0.2.1_65001"] = {"address": "192.0.2.1"}
    netflow_collector.flows_storage.append({"src_addr": "10.0.0.1"})
    body = client.get("/health").json()
    assert body["services"]["bmp"]["peers"] == 1
    assert body["services"]["netflow"]["flows"] == 1
    assert client.get("/").json()["services"]["bmp"]["peers_count"] == 1


def test_mounted_bmp_routes(client: TestClient) -> None:
    assert client.get("/bmp/peers").json() == {"peers": []}
    assert client.get("/bmp/routes").json() == {"routes": {}}
    assert client.get("/bmp/health").json() == {"status": "ok", "peers_count": 0, "routes_count": 0}
    assert client.get("/bmp/routes/192.0.2.1").status_code == 404


def test_mounted_bmp_routes_with_state(client: TestClient) -> None:
    bmp_server.bmp_peers["192.0.2.1_65001"] = {"address": "192.0.2.1", "as": 65001}
    bmp_server.bmp_routes["192.0.2.1_65001"]["advertised"].append({"prefix": "10.0.0.0/24"})
    assert client.get("/bmp/peers").json()["peers"] == [{"address": "192.0.2.1", "as": 65001}]
    assert client.get("/bmp/health").json() == {"status": "ok", "peers_count": 1, "routes_count": 1}
    routes = client.get("/bmp/routes/192.0.2.1").json()
    assert routes["peer"] == "192.0.2.1"
    assert routes["routes"]["advertised"] == [{"prefix": "10.0.0.0/24"}]


def test_mounted_netflow_routes(client: TestClient) -> None:
    assert client.get("/netflow/").json()["service"] == "NetFlow Collector"
    assert client.get("/netflow/flows").json() == {"count": 0, "flows": []}
    assert client.get("/netflow/stats").json()["flows_in_memory"] == 0


def test_cors_headers(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": "http://example.test"})
    assert response.headers["access-control-allow-origin"] == "http://example.test"


def test_bmp_stats_is_served_under_the_bmp_mount(client: TestClient) -> None:
    bmp_server.bmp_peers["192.0.2.1_65001"] = {"address": "192.0.2.1", "as": 65001}
    body = client.get("/bmp/stats").json()
    assert body["total_peers"] == 1 and body["active_peers"] == 1
    assert set(body) == {
        "total_peers",
        "active_peers",
        "total_routes",
        "total_prefixes",
        "messages_per_second",
        "last_update",
    }
