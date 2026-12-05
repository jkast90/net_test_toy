"""The topology backend seam: selection by TOPOLOGY_BACKEND, /info, and the Docker backend's per-node hooks."""

import importlib
from typing import Any

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.usefixtures("app_module")


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


def test_docker_is_the_default_backend(monkeypatch: pytest.MonkeyPatch, fake_client: Any) -> None:
    monkeypatch.delenv("TOPOLOGY_BACKEND", raising=False)
    backend = load("backends").create_backend(fake_client, object(), lambda: 6001)
    assert backend.name == "docker"


def test_unknown_backend_is_refused(fake_client: Any) -> None:
    with pytest.raises(ValueError, match="Unknown TOPOLOGY_BACKEND 'nope'"):
        load("backends").create_backend(fake_client, object(), lambda: 6001, name="nope")


def test_info_names_the_backend(client: TestClient) -> None:
    body = client.get("/info").json()
    assert body["backend"] == "docker"
    assert body["name"] == "NetStream Container Management API"


def test_docker_backend_leaves_per_node_operations_to_the_managers(fake_client: Any) -> None:
    backend = load("backends").create_backend(fake_client, object(), lambda: 6001, name="docker")
    assert backend.ensure_node("daemon", "gobgp1") is None
    assert backend.remove_node("host", "h1", delete_definition=False) is None
    assert backend.set_attachment("gobgp1", "transit", None, present=True) is None
