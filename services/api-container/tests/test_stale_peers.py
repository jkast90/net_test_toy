"""A deleted daemon or topology leaves no BGP peer rows for a later daemon of the same name to inherit."""

import importlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.usefixtures("app_module")


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Any]:
    database = load("core.database").Database(str(tmp_path / "t.db"))
    yield database
    database.close()


def build(db: Any, topology: str, peer_ip: str, peer_asn: int) -> None:
    db.create_topology(topology)
    db.create_daemon("gobgp1", "gobgp", 65101, "192.168.70.11", "192.168.70.11", 6001, topology_name=topology)
    db.create_bgp_peer("gobgp1", peer_ip, peer_asn, local_asn=65101)


def test_deleting_a_topology_removes_its_daemons_peers(db: Any) -> None:
    build(db, "a", "10.78.1.11", 65201)
    db.delete_topology("a")
    build(db, "b", "10.79.1.12", 65102)
    assert [p["peer_ip"] for p in db.get_daemon_peers("gobgp1")] == ["10.79.1.12"]


def test_deleting_a_daemon_removes_its_peers(db: Any) -> None:
    build(db, "a", "10.78.1.11", 65201)
    db.delete_daemon("gobgp1")
    db.create_daemon("gobgp1", "gobgp", 65101, "192.168.70.11", "192.168.70.11", 6001, topology_name="a")
    assert db.get_daemon_peers("gobgp1") == []


def test_deleting_an_external_node_removes_its_peers(db: Any) -> None:
    db.create_topology("a")
    db.create_external_node("isp", "a")
    db.create_bgp_peer("isp", "10.0.0.1", 65000)
    db.delete_external_node("isp", "a")
    assert db.get_daemon_peers("isp") == []


def test_a_peer_of_a_node_that_no_longer_exists_is_removed_at_start(tmp_path: Path) -> None:
    path = str(tmp_path / "t.db")
    first = load("core.database").Database(path)
    build(first, "a", "10.78.1.11", 65201)
    first.create_bgp_peer("gone", "10.78.1.12", 65202)  # rows an older version left behind
    first.close()
    second = load("core.database").Database(path)
    assert second.get_daemon_peers("gone") == []
    assert [p["peer_ip"] for p in second.get_daemon_peers("gobgp1")] == ["10.78.1.11"]
    second.close()
