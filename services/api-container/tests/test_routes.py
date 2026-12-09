"""List routes with an empty fake Docker client, and the 404 path for an unknown container."""

from typing import Any

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize("path", ["/daemons", "/hosts", "/networks"])
def test_list_routes_return_empty_lists(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == []


def test_stop_unknown_host_is_404(client: TestClient) -> None:
    response = client.post("/hosts/ghost/stop")
    assert response.status_code == 404
    assert "ghost" in response.json()["detail"]


def test_start_unknown_daemon_reports_missing_daemon(client: TestClient) -> None:
    """The daemon manager wraps its own 404 in a 500; the detail still names the daemon."""
    response = client.post("/daemons/ghost/start")
    assert response.status_code == 500
    assert "Daemon 'ghost' not found in database" in response.json()["detail"]


def test_next_port_skips_browser_blocked_port(client: TestClient) -> None:
    response = client.get("/network/next-port")
    assert response.status_code == 200
    assert response.json() == {"port": 6001}


def test_next_asn_starts_at_the_private_range(client: TestClient) -> None:
    response = client.get("/network/next-asn")
    assert response.status_code == 200
    assert response.json() == {"asn": 65001}


def test_backends_answers_the_uis_connection_check(client: TestClient) -> None:
    """The UI polls GET /backends on every container manager to show it connected; it was a 404."""
    response = client.get("/backends")
    assert response.status_code == 200
    body = response.json()
    assert body["default_backend"] == "docker"
    assert body["backends"]["docker"]["available"] is True


def test_gre_tunnels_lists_every_tunnel_as_an_array(client: TestClient, app_module: Any) -> None:
    """The GRE tunnels page reads GET /gre-tunnels (a list of tunnel rows); it was a 404."""
    manager = app_module.container_manager
    manager.db.create_topology("greui")
    manager.db.create_gre_tunnel("greui-1", "gt1", "10.1.0.1", "10.1.0.2", "172.16.0.1", topology_name="greui")
    tunnels = client.get("/gre-tunnels").json()
    assert isinstance(tunnels, list)
    assert [t["tunnel_name"] for t in tunnels if t["container_name"] == "greui-1"] == ["gt1"]
