"""Teardown removes containers and networks but keeps the definition, so reset has something to stand up."""

import importlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docker
import pytest
from fastapi import HTTPException

pytestmark = pytest.mark.usefixtures("app_module")


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


class Removable:
    def __init__(self, status: str = "running") -> None:
        self.status = status
        self.calls: list[str] = []

    def kill(self) -> None:
        self.calls.append("kill")

    def stop(self, timeout: int = 10) -> None:
        self.calls.append("stop")

    def remove(self, force: bool = False) -> None:
        self.calls.append("remove")

    def reload(self) -> None:
        pass

    attrs: dict[str, Any] = {}


class FakeByName:
    def __init__(self, items: dict[str, Removable]) -> None:
        self.items = items

    def get(self, name: str) -> Removable:
        if name not in self.items:
            raise docker.errors.NotFound(name)
        return self.items[name]


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Any]:
    database = load("core.database").Database(str(tmp_path / "t.db"))
    database.create_topology("lab1")
    database.create_network("transit", "10.0.1.0/24", "10.0.1.1", topology_name="lab1")
    database.create_daemon("gobgp1", "gobgp", 65001, "192.168.70.11", "192.168.70.11", 6001, topology_name="lab1")
    database.create_host("host1", "gobgp1", "10.0.1.11", "192.168.70.21", "10.99.0.1", "24", topology_name="lab1")
    database.add_daemon_network("gobgp1", "transit", "10.0.1.11")
    yield database
    database.close()


def test_teardown_keeps_the_definition_and_marks_it_absent(db: Any) -> None:
    containers = {"gobgp1": Removable(), "host1": Removable()}
    network = Removable()
    client = SimpleNamespace(containers=FakeByName(containers), networks=FakeByName({"transit": network}))
    manager = load("managers.topology_manager").TopologyManager(client, db)

    result = manager.teardown_topology("lab1")

    assert result["errors"] == []
    assert (result["daemons_removed"], result["hosts_removed"], result["networks_removed"]) == (
        ["gobgp1"],
        ["host1"],
        ["transit"],
    )
    assert "remove" in containers["gobgp1"].calls and "remove" in containers["host1"].calls
    assert "remove" in network.calls
    assert db.get_daemon("gobgp1")["desired_state"] == "absent"
    assert db.get_host("host1")["desired_state"] == "absent"
    assert db.get_network("transit") is not None
    assert [n["name"] for n in db.get_daemon_networks("gobgp1")] == ["transit"]


def test_new_definitions_are_present_by_default(db: Any) -> None:
    assert db.get_daemon("gobgp1")["desired_state"] == "present"
    assert db.get_host("host1")["desired_state"] == "present"


def test_desired_state_column_is_added_to_an_existing_database(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE daemons (name TEXT PRIMARY KEY, status TEXT)")
    conn.execute("CREATE TABLE hosts (name TEXT PRIMARY KEY, status TEXT)")
    conn.execute("INSERT INTO daemons (name) VALUES ('old')")
    conn.commit()
    conn.close()
    database = load("core.database").Database(str(path))
    try:
        assert database.get_daemon("old")["desired_state"] == "present"
    finally:
        database.close()


def test_teardown_never_removes_the_management_network(db: Any) -> None:
    """The management network is the compose network the manager itself is on (found on the lab host)."""
    db.create_network("netstream_lab_builder_network", "192.168.70.0/24", "192.168.70.1", topology_name="lab1")
    mgmt = Removable()
    transit = Removable()
    client = SimpleNamespace(
        containers=FakeByName({"gobgp1": Removable(), "host1": Removable()}),
        networks=FakeByName({"netstream_lab_builder_network": mgmt, "transit": transit}),
    )
    result = load("managers.topology_manager").TopologyManager(client, db).teardown_topology("lab1")
    assert result["networks_removed"] == ["transit"]
    assert "remove" in transit.calls and mgmt.calls == []


def test_deleting_a_topology_removes_its_containers_and_networks_then_the_rows(db: Any) -> None:
    """F-9 on the Docker backend: DELETE /topologies/{name} left the containers running."""
    containers = {"gobgp1": Removable(), "host1": Removable()}
    network = Removable()
    client = SimpleNamespace(containers=FakeByName(containers), networks=FakeByName({"transit": network}))
    manager = load("managers.topology_manager").TopologyManager(client, db)

    assert manager.delete_topology("lab1") == {"message": "Topology 'lab1' deleted"}

    assert "remove" in containers["gobgp1"].calls and "remove" in containers["host1"].calls
    assert "remove" in network.calls
    assert db.get_topology("lab1") is None
    assert db.get_daemon("gobgp1") is None and db.get_host("host1") is None


def test_a_topology_whose_containers_cannot_be_removed_is_not_deleted(db: Any) -> None:
    class Stuck(Removable):
        def remove(self, force: bool = False) -> None:
            raise docker.errors.APIError("device busy")

    client = SimpleNamespace(
        containers=FakeByName({"gobgp1": Stuck(), "host1": Removable()}),
        networks=FakeByName({"transit": Removable()}),
    )
    manager = load("managers.topology_manager").TopologyManager(client, db)
    with pytest.raises(HTTPException) as caught:
        manager.delete_topology("lab1")
    assert caught.value.status_code == 502 and "gobgp1" in caught.value.detail
    assert db.get_topology("lab1") is not None and db.get_daemon("gobgp1") is not None


def test_deleting_an_unknown_topology_is_still_ok(db: Any) -> None:
    client = SimpleNamespace(containers=FakeByName({}), networks=FakeByName({}))
    manager = load("managers.topology_manager").TopologyManager(client, db)
    assert manager.delete_topology("nope") == {"message": "Topology 'nope' deleted"}
