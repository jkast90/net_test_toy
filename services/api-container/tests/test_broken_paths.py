"""Regression tests for code paths that called methods that did not exist (found when mypy's override came off)."""

import importlib
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docker
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

pytestmark = pytest.mark.usefixtures("app_module")


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Any]:
    database = load("core.database").Database(str(tmp_path / "t.db"))
    ensure_default_topology(database)
    yield database
    database.close()


def ensure_default_topology(db: Any) -> None:
    if db.get_topology("default") is None:
        db.create_topology("default")


def add_daemon(db: Any, name: str = "gobgp1") -> None:
    ensure_default_topology(db)
    db.create_daemon(name, "gobgp", 65001, "192.168.70.11", "192.168.70.11", 6001, topology_name="default")


# --- Database.update_daemon / delete_daemon_networks (DaemonManager.update_daemon) ---


def test_database_update_daemon_changes_only_the_given_fields(db: Any) -> None:
    add_daemon(db)
    db.update_daemon("gobgp1", asn=65010, ip_address="192.168.70.99")
    row = db.get_daemon("gobgp1")
    assert (row["asn"], row["router_id"], row["ip_address"]) == (65010, "192.168.70.11", "192.168.70.99")


def test_database_update_daemon_without_fields_is_a_no_op(db: Any) -> None:
    add_daemon(db)
    db.update_daemon("gobgp1")
    assert db.get_daemon("gobgp1")["asn"] == 65001


def test_database_delete_daemon_networks_removes_every_association(db: Any) -> None:
    add_daemon(db)
    db.create_network("n1", "10.0.1.0/24", "10.0.1.1", topology_name="default")
    db.create_network("n2", "10.0.2.0/24", "10.0.2.1", topology_name="default")
    db.add_daemon_network("gobgp1", "n1", "10.0.1.11")
    db.add_daemon_network("gobgp1", "n2", "10.0.2.11")
    db.delete_daemon_networks("gobgp1")
    assert db.get_daemon_networks("gobgp1") == []


class FakeNetwork:
    def __init__(self) -> None:
        self.connected: list[tuple[Any, str | None]] = []

    def connect(self, container: Any, ipv4_address: str | None = None) -> None:
        self.connected.append((container, ipv4_address))


class StoppedDaemon:
    short_id = "abc123"
    status = "exited"
    labels = {
        "netstream.type": "daemon",
        "netstream.asn": "65001",
        "netstream.router_id": "192.168.70.11",
        "netstream.ip_address": "192.168.70.11",
        "netstream.daemon_type": "gobgp",
    }
    attrs = {
        "NetworkSettings": {"Networks": {"transit": {}}, "Ports": {"5000/tcp": [{"HostPort": "6001"}]}},
        "Config": {"Image": "gobgp-unified:latest"},
        "HostConfig": {"Binds": None},
    }

    def reload(self) -> None:
        pass

    def remove(self, force: bool = False) -> None:
        self.removed = force


def test_daemon_manager_update_daemon_saves_the_new_values_and_network(db: Any) -> None:
    add_daemon(db)
    db.create_network("transit", "10.0.1.0/24", "10.0.1.1", topology_name="default")
    db.add_daemon_network("gobgp1", "transit", "10.0.1.11")
    old = StoppedDaemon()
    network = FakeNetwork()
    created = SimpleNamespace(short_id="def456", remove=lambda force=False: None)
    client = SimpleNamespace(
        containers=SimpleNamespace(get=lambda name: old, create=lambda **kwargs: created),
        networks=SimpleNamespace(get=lambda name: network),
    )
    manager = load("managers.daemon_manager").DaemonManager(client, db)

    result = manager.update_daemon("gobgp1", asn=65020, ip_address="10.0.1.50")

    assert result["asn"] == 65020
    row = db.get_daemon("gobgp1")
    assert (row["asn"], row["ip_address"]) == (65020, "10.0.1.50")
    assert [(n["name"], n["ipv4_address"]) for n in db.get_daemon_networks("gobgp1")] == [("transit", "10.0.1.50")]
    assert network.connected == [(created, "10.0.1.50")]


# --- Taps: the Database wrappers and who calls them ---


def test_database_topology_tap_roundtrip_by_network_name(db: Any) -> None:
    db.create_topology_tap("tap-a-n", "default", "a", "n", "192.168.70.20", 2055, 9)
    assert db.get_topology_tap("default", "a", "n")["netflow_version"] == 9
    assert [t["network_name"] for t in db.list_topology_taps("default")] == ["n"]
    db.update_topology_tap_status("default", "a", "n", "stopped")
    assert db.get_topology_tap("default", "a", "n")["status"] == "stopped"
    db.delete_topology_tap("default", "a", "n")
    assert db.get_topology_tap("default", "a", "n") is None


class StubTapManager:
    def create_tap(self, **kwargs: Any) -> dict[str, Any]:
        return {"status": "success", "tap_name": f"tap-{kwargs['container_name']}-{kwargs['network_name']}"}

    def delete_tap(self, container_name: str, network_name: str) -> dict[str, Any]:
        return {"status": "success"}


def tap_app(db: Any) -> TestClient:
    app = FastAPI()
    load("routes.tap_routes").setup_tap_routes(app, StubTapManager(), lambda *_: None, SimpleNamespace(), db)
    return TestClient(app)


def test_tap_create_route_saves_the_tap_to_the_topology(db: Any) -> None:
    body = {
        "container_name": "frr1",
        "network_name": "transit",
        "collector_ip": "192.168.70.20",
        "topology_name": "default",
    }
    assert tap_app(db).post("/taps/create", json=body).status_code == 200
    saved = db.get_topology_tap("default", "frr1", "transit")
    assert saved["tap_name"] == "tap-frr1-transit"
    assert saved["collector_ip"] == "192.168.70.20"


def test_tap_delete_route_removes_the_tap_from_the_active_topology(db: Any) -> None:
    db.create_topology("t1", active=True)
    db.create_topology_tap("tap-frr1-transit", "t1", "frr1", "transit", "192.168.70.20")
    assert tap_app(db).delete("/taps/frr1/transit").status_code == 200
    assert db.get_topology_tap("t1", "frr1", "transit") is None


def test_tap_manager_start_tap_uses_the_saved_collector(db: Any) -> None:
    db.create_topology("t1", active=True)
    db.create_topology_tap("tap-frr1-transit", "t1", "frr1", "transit", "192.168.70.77", 2056, 9)

    def missing(name: str) -> Any:
        raise docker.errors.NotFound(name)

    manager = load("managers.tap_manager").TapManager(SimpleNamespace(containers=SimpleNamespace(get=missing)), db)
    created: dict[str, Any] = {}

    def create_tap(**kwargs: Any) -> dict[str, Any]:
        created.update(kwargs)
        return {"status": "success"}

    manager.create_tap = create_tap
    assert manager.start_tap("frr1", "transit")["status"] == "success"
    assert created["collector_ip"] == "192.168.70.77"
    assert (created["collector_port"], created["netflow_version"]) == (2056, 9)


# --- /bgp/peers/deploy used container_manager.docker_client, which does not exist ---


def test_bgp_peer_deploy_reports_a_missing_daemon_container(client: TestClient, app_module: Any) -> None:
    shared_db = app_module.container_manager.db
    add_daemon(shared_db, "deploy-ghost")
    body = {"local_daemon": "deploy-ghost", "peer_ip": "10.0.1.12", "peer_asn": 65002, "local_asn": 65001}
    try:
        response = client.post("/bgp/peers/deploy", json=body)
    finally:
        shared_db.delete_daemon("deploy-ghost")  # the app's database is shared by the whole session
    assert response.status_code == 404
    assert "deploy-ghost" in response.json()["detail"]


# --- ContainerUtils restore and sync, which called methods that live on the specialised managers ---


class Recorder:
    def __init__(self, existing: set[str] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.existing = existing or set()

    def create_network(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("create_network", kwargs))
        return {"status": "exists" if kwargs["name"] in self.existing else "created"}

    def create_daemon(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("create_daemon", kwargs))
        return {}

    def create_host(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("create_host", kwargs))
        return {}

    def connect_container_to_network(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("connect", kwargs))
        return {}

    def sync_all_daemons(self, topology_name: str = "default") -> dict[str, Any]:
        return {"synced": "daemons", "topology": topology_name}

    def sync_all_hosts(self, topology_name: str = "default") -> dict[str, Any]:
        return {"synced": "hosts", "topology": topology_name}


class ContainersByName:
    def __init__(self, existing: set[str]) -> None:
        self.existing = existing

    def get(self, name: str) -> Any:
        if name in self.existing:
            return SimpleNamespace(name=name)
        raise docker.errors.NotFound(name)


def test_restore_lab_from_db_recreates_what_is_missing(db: Any) -> None:
    add_daemon(db, "gobgp1")
    add_daemon(db, "gobgp2")
    db.create_network("transit", "10.0.1.0/24", "10.0.1.1", topology_name="default")
    db.add_daemon_network("gobgp1", "transit", "10.0.1.11")
    db.create_host("h1", "gobgp1", "10.0.1.11", "192.168.70.21", "10.99.0.1", "24", topology_name="default")
    recorder = Recorder(existing={"transit"})
    client = SimpleNamespace(containers=ContainersByName({"gobgp2"}))
    utils = load("managers.utils").ContainerUtils(
        client, db, daemon_manager=recorder, host_manager=recorder, network_manager=recorder, sync_manager=recorder
    )

    result = utils.restore_lab_from_db()

    assert result["networks"]["skipped"] == ["transit"]
    assert result["daemons"]["created"] == ["gobgp1"]
    assert result["daemons"]["skipped"] == ["gobgp2"]
    assert result["daemon_networks"]["connected"] == [{"daemon": "gobgp1", "network": "transit", "ip": "10.0.1.11"}]
    assert result["hosts"]["created"] == ["h1"]
    assert result["daemons"]["failed"] == result["hosts"]["failed"] == []


def test_container_utils_sync_helpers_use_the_sync_manager(db: Any) -> None:
    recorder = Recorder()
    utils = load("managers.utils").ContainerUtils(SimpleNamespace(), db, sync_manager=recorder)
    assert utils.sync_daemons_to_db("t1") == {"synced": "daemons", "topology": "t1"}
    assert utils.sync_hosts_to_db() == {"synced": "hosts", "topology": "default"}


def test_lab_topology_lists_the_data_networks_the_backend_wired(db: Any) -> None:
    """GET /lab/topology reads Docker endpoints; networks a backend wired itself are added from the backend."""
    add_daemon(db, "gobgp1")
    db.create_network("transit", "10.0.1.0/24", "10.0.1.1", topology_name="default")
    container = SimpleNamespace(
        name="gobgp1", short_id="x", status="running", labels={"netstream.type": "daemon"}, attrs={}
    )
    client = SimpleNamespace(
        containers=SimpleNamespace(list=lambda all=True: [container]), networks=SimpleNamespace(list=lambda: [])
    )
    backend = SimpleNamespace(
        data_networks=lambda name: [{"name": "transit", "ips": ["10.0.1.11/24"], "ifname": "eth1"}]
    )
    utils = load("managers.utils").ContainerUtils(client, db)
    utils.backend = backend
    daemon = utils.get_lab_topology()["daemons"][0]
    assert daemon["interfaces"] == [{"network": "transit", "ipv4": "10.0.1.11", "gateway": "10.0.1.1", "mac": ""}]
