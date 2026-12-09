"""The app imports, its schema builds, and the plain routes answer."""

from types import ModuleType

from fastapi.testclient import TestClient


def test_app_imports(app_module: ModuleType) -> None:
    assert app_module.app.title == "NetStream Container Management API"


def test_openapi_builds_with_the_main_routes(client: TestClient) -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    for path in ("/daemons", "/hosts", "/networks", "/daemons/{name}/start", "/info"):
        assert path in paths


def test_root_route(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "NetStream Container Management API" in response.json()["message"]


def test_info_route(client: TestClient) -> None:
    response = client.get("/info")
    assert response.status_code == 200
    assert response.json()["version"] == "1.0"


def test_startup_without_mgmt_network_is_quiet(client: TestClient) -> None:
    """The lifespan startup finds no mgmt_network on the fake client and returns; the app still serves."""
    assert client.get("/").status_code == 200
