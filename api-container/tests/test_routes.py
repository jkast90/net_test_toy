"""List routes with an empty fake Docker client, and the 404 path for an unknown container."""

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
