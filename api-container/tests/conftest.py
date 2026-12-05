"""Shared fixtures: the app imported once with a fake Docker client and a tmp database."""

import importlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import docker
import pytest
from fastapi.testclient import TestClient

APP_MODULE = "api-container.core.container_api"


class FakeCollection:
    """Stands in for client.containers / client.networks: list() returns the items, get() finds none."""

    def __init__(self, items: list[Any] | None = None) -> None:
        self.items = items if items is not None else []

    def list(self, **_kwargs: Any) -> list[Any]:
        return list(self.items)

    def get(self, name: str) -> Any:
        raise docker.errors.NotFound(f"No such object: {name}")


class FakeDockerClient:
    """The few attributes of docker.DockerClient the managers touch at import and in list routes."""

    def __init__(self, containers: list[Any] | None = None) -> None:
        self.containers = FakeCollection(containers)
        self.networks = FakeCollection()
        self.images = FakeCollection()
        self.api = SimpleNamespace(api_version="1.45")


@dataclass
class FakeContainer:
    name: str
    attrs: dict[str, Any] = field(default_factory=dict)


def fake_from_env(*_args: Any, **_kwargs: Any) -> FakeDockerClient:
    return FakeDockerClient()


@pytest.fixture(scope="session")
def app_module(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ModuleType]:
    """Import the app with docker.from_env faked and CONTAINER_DB_PATH in a tmp dir (never the committed .db files)."""
    db_path: Path = tmp_path_factory.mktemp("db") / "container_manager.db"
    patcher = pytest.MonkeyPatch()
    patcher.setenv("CONTAINER_DB_PATH", str(db_path))
    patcher.setattr(docker, "from_env", fake_from_env)
    module = importlib.import_module(APP_MODULE)
    try:
        yield module
    finally:
        module.container_manager.db.close()
        patcher.undo()


@pytest.fixture
def client(app_module: ModuleType) -> Iterator[TestClient]:
    """A TestClient that runs the app's lifespan (the startup step) too."""
    with TestClient(app_module.app) as test_client:
        yield test_client


@pytest.fixture
def fake_client() -> Any:
    return FakeDockerClient()


@pytest.fixture
def make_container() -> Callable[..., Any]:
    """Build a FakeContainer: make_container("name", attrs={...})."""
    return FakeContainer
