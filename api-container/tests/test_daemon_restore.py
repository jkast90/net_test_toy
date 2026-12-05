"""What a re-created daemon gets back: its BMP session (remembered in the database) and NetFlow export."""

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


class Node:
    """A running lab node: exec_run answers the softflowd probe and nothing else."""

    status = "running"

    def __init__(self, netflow_running: bool) -> None:
        self.netflow_running = netflow_running

    def exec_run(self, cmd: Any, **_kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(exit_code=0 if self.netflow_running else 1, output=b"")


@pytest.mark.parametrize("running, restarts", [(False, 1), (True, 0)])
def test_reset_networking_starts_netflow_export_only_when_it_is_not_running(
    db: Any, monkeypatch: pytest.MonkeyPatch, running: bool, restarts: int
) -> None:
    """Export was started when a daemon was created or started, so a re-created node had none until then."""
    node = Node(running)
    manager = load("managers.daemon_manager").DaemonManager(SimpleNamespace(containers=None), db)
    manager.backend = None
    started: list[str] = []
    monkeypatch.setattr(manager, "get_container_or_404", lambda _name: node)
    monkeypatch.setattr(manager, "validate_container_type", lambda *_args: None)
    monkeypatch.setattr(manager, "require_running", lambda *_args: None)
    monkeypatch.setattr(manager, "disconnect_extra_networks", lambda *_args: [])
    monkeypatch.setattr(manager, "restore_gre_tunnels", lambda *_args: [])
    monkeypatch.setattr(manager, "_configure_netflow", started.append)

    result = manager.reset_networking("frr1")

    assert result["results"]["errors"] == []
    assert started == ["frr1"] * restarts


def test_softflowd_expires_ended_flows_in_seconds_not_minutes() -> None:
    """A plain TCP transfer between two nodes reached the collector 5 minutes after it ended (softflowd's default)."""
    command = load("managers.daemon_manager").softflowd_command("eth1", "192.168.70.20", 2055)
    assert command.startswith("softflowd -i eth1 -n 192.168.70.20:2055 -v 5 ")
    assert (
        "-t tcp.fin=10" in command
        and "-t tcp.rst=10" in command
        and "-t maxlife=60" in command
        and "-t expint=10" in command
    )
    assert command.endswith(" -d")


def test_stopping_softflowd_needs_no_killall() -> None:
    """The GoBGP image has no killall, so restarting export there left a second softflowd on every interface."""
    stop = load("managers.daemon_manager").STOP_SOFTFLOWD
    assert "killall" not in stop and "pkill" not in stop and "/proc/" in stop
