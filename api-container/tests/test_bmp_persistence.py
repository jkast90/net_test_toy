"""configure-bmp is remembered in the database and applied again when a node is recreated."""

import importlib
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytestmark = pytest.mark.usefixtures("app_module")


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Any]:
    database = load("core.database").Database(str(tmp_path / "t.db"))
    database.create_topology("lab1")
    database.create_daemon("frr1", "frr", 65001, "192.168.70.11", "192.168.70.11", 6001, topology_name="lab1")
    yield database
    database.close()


class MonitoringBeside:
    """client.containers for configure_bmp: the daemon and the monitoring service share the management network."""

    def __init__(self) -> None:
        networks = {"mgmt": {"IPAddress": "192.168.70.20"}}
        self.monitoring = SimpleNamespace(
            name="netstream-monitoring", attrs={"NetworkSettings": {"Networks": networks}}
        )
        self.daemon = SimpleNamespace(
            name="frr1",
            status="running",
            attrs={"NetworkSettings": {"Networks": {"mgmt": {}}}},
            labels={"netstream.type": "daemon"},
        )

    def get(self, name: str) -> Any:
        return self.daemon

    def list(self, **_kwargs: Any) -> list[Any]:
        return [self.monitoring, self.daemon]


def test_bmp_configuration_is_remembered_and_restored(db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """configure-bmp was runtime-only: pause/activate and a reboot left /bmp/peers empty."""
    manager = load("managers.daemon_manager").DaemonManager(SimpleNamespace(containers=MonitoringBeside()), db)
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def call_container_api(
        name: str, endpoint: str, method: str = "POST", payload: dict[str, Any] | None = None, **_: Any
    ) -> dict[str, Any]:
        calls.append((name, endpoint, payload))
        return {"success": True, "error": None}

    monkeypatch.setattr(manager, "call_container_api", call_container_api)
    assert manager.restore_bmp("frr1") is None  # nothing configured yet: nothing to restore

    manager.configure_bmp("frr1")  # no address: discovered, and remembered as "discover"
    row = db.get_daemon("frr1")
    assert (row["bmp_address"], row["bmp_port"]) == (None, 11019)
    assert calls == [("frr1", "/bmp", {"address": "192.168.70.20", "port": 11019})]

    calls.clear()
    assert manager.restore_bmp("frr1") == {"address": None, "port": 11019}  # what the recreated node gets
    assert calls == [("frr1", "/bmp", {"address": "192.168.70.20", "port": 11019})]

    manager.configure_bmp("frr1", "10.1.1.1", 11020)  # an explicit address is kept as given
    assert manager.restore_bmp("frr1") == {"address": "10.1.1.1", "port": 11020}
    assert calls[-1] == ("frr1", "/bmp", {"address": "10.1.1.1", "port": 11020})
