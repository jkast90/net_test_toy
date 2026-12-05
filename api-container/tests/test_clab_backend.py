"""The containerlab backend with a fake runner and a fake Docker: apply, drift, wiring, taps, teardown."""

import importlib
import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docker
import pytest
from fastapi import HTTPException

pytestmark = pytest.mark.usefixtures("app_module")

MGMT = "netstream_lab_lab1"  # not the default name: the topology row names its own management network


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


class FakeContainer:
    def __init__(self, name: str, status: str = "running", interfaces: str = "eth0 lo", labels: Any = None) -> None:
        self.name = name
        self.status = status
        self.short_id = f"id-{name}"
        self.labels = labels or {}
        self.interfaces = interfaces
        self.removed = False
        self.attrs: dict[str, Any] = {"NetworkSettings": {"Networks": {MGMT: {"IPAddress": "192.168.70.9"}}}}
        self.exec_calls: list[list[str]] = []
        self.addresses: dict[str, str] = {}

    def reload(self) -> None:
        pass

    def remove(self, force: bool = False) -> None:
        self.removed = True

    def stop(self, timeout: int = 10) -> None:
        self.status = "exited"

    def exec_run(self, cmd: list[str]) -> Any:
        self.exec_calls.append(cmd)
        if cmd[:2] == ["ls", "/sys/class/net"]:
            return SimpleNamespace(exit_code=0, output=self.interfaces.encode())
        if cmd[:4] == ["ip", "-o", "-4", "addr"]:
            iface = cmd[-1]
            text = f"2: {iface} inet {self.addresses[iface]} scope global\n" if iface in self.addresses else ""
            return SimpleNamespace(exit_code=0, output=text.encode())
        if cmd[:3] == ["ip", "addr", "replace"]:
            self.addresses[cmd[-1]] = cmd[3]
        return SimpleNamespace(exit_code=0, output=b"")


class FakeNetwork:
    def __init__(self, name: str, subnet: str, gateway: str, bridge: str | None = None) -> None:
        self.name = name
        self.short_id = f"net-{name}"
        self.id = f"{name}0123456789abcdef"
        options = {"com.docker.network.bridge.name": bridge} if bridge else {}
        self.attrs: dict[str, Any] = {
            "Id": self.id,
            "IPAM": {"Config": [{"Subnet": subnet, "Gateway": gateway}]},
            "Options": options,
        }
        self.connects: list[tuple[Any, dict[str, Any]]] = []
        self.removed = False

    def connect(self, container: FakeContainer, **kwargs: Any) -> None:
        self.connects.append((container, kwargs))
        container.attrs["NetworkSettings"]["Networks"][self.name] = {"IPAddress": kwargs.get("ipv4_address", "")}

    def disconnect(self, container: FakeContainer) -> None:
        container.attrs["NetworkSettings"]["Networks"].pop(self.name, None)

    def remove(self) -> None:
        self.removed = True


class FakeDocker:
    """containers and networks by name, enough for the backend's calls."""

    def __init__(self) -> None:
        self.by_name: dict[str, FakeContainer] = {}
        self.nets: dict[str, FakeNetwork] = {MGMT: FakeNetwork(MGMT, "192.168.70.0/24", "192.168.70.1", "br-mgmt")}
        self.created: list[dict[str, Any]] = []
        self.containers = SimpleNamespace(get=self._get, list=self._list)
        self.networks = SimpleNamespace(get=self._net, create=self._create)

    def _get(self, name: str) -> FakeContainer:
        if name not in self.by_name:
            raise docker.errors.NotFound(name)
        return self.by_name[name]

    def _list(self, all: bool = False, filters: Any = None) -> list[FakeContainer]:
        return [c for c in self.by_name.values() if not c.removed]

    def _net(self, name: str) -> FakeNetwork:
        if name not in self.nets:
            raise docker.errors.NotFound(name)
        return self.nets[name]

    def _create(self, name: str, driver: str, ipam: Any, check_duplicate: bool, options: Any) -> FakeNetwork:
        pool = ipam["Config"][0]
        net = FakeNetwork(name, pool["Subnet"], pool["Gateway"], (options or {}).get("com.docker.network.bridge.name"))
        self.created.append({"name": name, "driver": driver, "options": options})
        self.nets[name] = net
        return net


class FakeRunner:
    """Records containerlab calls. plan is what --dry-run prints; fail_next makes the next deploy fail."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.plan: dict[str, Any] = {"recreated-nodes": [], "added-nodes": []}
        self.fail_next = False
        self.removed_trees: list[str] = []
        self.fail_destroy = False
        self.remove_ok = True

    def remove_tree(self, path: str, *, timeout: float = 120) -> Any:
        runner = load("backends.clab_runner")
        self.removed_trees.append(path)
        return runner.RunResult(0 if self.remove_ok else 1, "", "" if self.remove_ok else "rm: permission denied")

    def run(self, args: list[str], *, workdir: str, timeout: float = 300) -> Any:
        runner = load("backends.clab_runner")
        self.calls.append(args)
        if "--dry-run" in args:
            return runner.RunResult(0, json.dumps(self.plan), "")
        if self.fail_destroy and args[0] == "destroy":
            return runner.RunResult(1, "", "destroy failed")
        if self.fail_next and args[0] == "deploy":
            self.fail_next = False
            return runner.RunResult(1, "", "boom: link failed")
        return runner.RunResult(0, "", "")

    def verbs(self) -> list[str]:
        return [
            c[0] + (":dry" if "--dry-run" in c else "") + (":reconf" if "--reconfigure" in c else "")
            for c in self.calls
        ]


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Any]:
    database = load("core.database").Database(str(tmp_path / "t.db"))
    database.create_topology("lab1", management_network=MGMT, active=True)
    database.create_network(MGMT, "192.168.70.0/24", "192.168.70.1", topology_name="lab1")
    database.create_network("transit", "10.0.1.0/24", "10.0.1.1", topology_name="lab1")
    database.create_daemon("gobgp1", "gobgp", 65001, "192.168.70.11", "192.168.70.11", 6001, topology_name="lab1")
    database.create_daemon("frr1", "frr", 65002, "192.168.70.12", "192.168.70.12", 6002, topology_name="lab1")
    for daemon in ("gobgp1", "frr1"):
        database.add_daemon_network(daemon, MGMT, f"192.168.70.1{1 if daemon == 'gobgp1' else 2}")
    database.add_daemon_network("gobgp1", "transit", "10.0.1.11")
    yield database
    database.close()


@pytest.fixture
def lab(db: Any, tmp_path: Path) -> SimpleNamespace:
    fake = FakeDocker()
    runner = FakeRunner()
    backend = load("backends.clab_backend").ContainerlabBackend(
        fake,
        db,
        lambda start_port=8000, end_port=9000: start_port,
        runner,
        str(tmp_path),
        api_wait_seconds=0.05,
        iface_wait_seconds=0.05,
        poll_seconds=0.01,
    )
    return SimpleNamespace(docker=fake, runner=runner, backend=backend, db=db, dir=tmp_path)


def start_lab_containers(lab: SimpleNamespace) -> None:
    """What a successful deploy leaves running: the two daemons (gobgp1 with its data link)."""
    lab.docker.by_name["gobgp1"] = FakeContainer("gobgp1", interfaces="eth0 eth1 lo")
    lab.docker.by_name["frr1"] = FakeContainer("frr1")


def test_first_apply_creates_the_network_writes_the_file_and_deploys(lab: SimpleNamespace) -> None:
    result = lab.backend.apply("lab1")
    assert not result.skipped
    assert lab.runner.verbs() == ["deploy:dry", "deploy"]
    assert lab.docker.created == [
        {
            "name": "transit",
            "driver": "bridge",
            "options": {"com.docker.network.bridge.name": lab.docker.nets["transit"].attrs["Options"].popitem()[1]},
        }
    ]
    text = (lab.dir / "ntt_lab1" / "ntt_lab1.clab.yml").read_text()
    assert "gobgp1:eth1" in text and "name: ntt_lab1" in text
    assert lab.db.get_network("transit")["bridge_name"].startswith("nb")
    assert lab.db.clab.get_state("lab1")["last_error"] is None


def test_apply_with_nothing_changed_does_not_call_containerlab(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    start_lab_containers(lab)
    lab.runner.calls.clear()
    assert lab.backend.apply("lab1").skipped
    assert lab.runner.calls == []


def test_drift_makes_the_next_apply_run_again(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    start_lab_containers(lab)
    lab.docker.by_name["gobgp1"].interfaces = "eth0 lo"  # a restarted node lost its data link
    lab.runner.calls.clear()
    result = lab.backend.apply("lab1")
    assert not result.skipped
    assert result.drift == ["gobgp1: interface eth1 missing"]
    assert lab.runner.verbs() == ["deploy:dry", "deploy"]


def test_exited_lab_containers_are_removed_before_deploy(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    start_lab_containers(lab)
    lab.docker.by_name["frr1"].status = "exited"
    lab.backend.apply("lab1")
    assert lab.docker.by_name["frr1"].removed
    assert not lab.docker.by_name["gobgp1"].removed


def test_reconcile_names_the_nodes_it_recovered_so_their_configuration_is_applied_again(lab: SimpleNamespace) -> None:
    """After a reboot the FRR to FRR sessions stayed Active: the re-created nodes were never configured again."""
    lab.backend.apply("lab1")
    start_lab_containers(lab)
    seen: list[tuple[str, list[str]]] = []
    lab.backend.on_recovered = lambda topology, nodes: seen.append((topology, nodes))

    lab.backend.reconcile_active()  # nothing drifted
    assert seen == []

    lab.docker.by_name["frr1"].status = "exited"
    lab.docker.by_name["gobgp1"].interfaces = "eth0 lo"  # lost its data link
    lab.backend.reconcile_active()
    assert seen[0] == ("lab1", ["frr1", "gobgp1"])


def test_a_failing_recovery_hook_does_not_stop_the_reconcile(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    start_lab_containers(lab)
    lab.docker.by_name["frr1"].status = "exited"

    def broken(_topology: str, _nodes: list[str]) -> None:
        raise RuntimeError("daemon API not up")

    lab.backend.on_recovered = broken
    lab.backend.reconcile_active()  # logs, does not raise


def test_an_unrequested_recreate_is_refused_unless_forced_or_expected(lab: SimpleNamespace) -> None:
    lab.runner.plan = {"recreated-nodes": ["gobgp1"]}
    with pytest.raises(HTTPException) as caught:
        lab.backend.apply("lab1")
    assert caught.value.status_code == 409 and "gobgp1" in caught.value.detail
    assert "deploy" not in lab.runner.verbs()
    lab.backend.apply("lab1", expect_recreate=frozenset({"gobgp1"}))
    assert lab.runner.verbs()[-1] == "deploy"


def test_a_plan_with_null_lists_is_a_plan_with_nothing_recreated(lab: SimpleNamespace) -> None:
    """containerlab prints null for the lists of a lab that is not deployed yet (found on the lab host)."""
    lab.runner.plan = {"dry-run": True, "deployed-lab": False, "recreated-nodes": None, "added-nodes": None}
    assert not lab.backend.apply("lab1").skipped


def test_a_failed_deploy_is_recorded_and_retried(lab: SimpleNamespace) -> None:
    lab.runner.fail_next = True
    with pytest.raises(load("backends.clab_backend").ClabError, match="boom"):
        lab.backend.apply("lab1")
    state = lab.db.clab.get_state("lab1")
    assert "boom" in state["last_error"] and state["topo_sha256"] is None
    lab.runner.calls.clear()
    assert not lab.backend.apply("lab1").skipped
    assert lab.db.clab.get_state("lab1")["last_error"] is None


def test_an_empty_lab_is_destroyed_not_deployed(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    lab.db.set_daemon_desired_state("gobgp1", "absent")
    lab.db.set_daemon_desired_state("frr1", "absent")
    lab.runner.calls.clear()
    lab.backend.apply("lab1")
    assert lab.runner.calls == [["destroy", "-t", "ntt_lab1.clab.yml", "--keep-mgmt-net"]]


def test_reconfigure_is_only_used_when_asked(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    lab.runner.calls.clear()
    lab.backend.apply("lab1", reconfigure=True)
    assert lab.runner.verbs() == ["deploy:reconf"]


def test_addresses_are_applied_by_exec_after_apply(lab: SimpleNamespace) -> None:
    start_lab_containers(lab)
    lab.backend.apply("lab1")
    gobgp = lab.docker.by_name["gobgp1"]
    assert gobgp.addresses == {"eth1": "10.0.1.11/24"}
    assert ["ip", "link", "set", "eth1", "up"] in gobgp.exec_calls
    gobgp.exec_calls.clear()
    lab.backend.configure("lab1", load("backends.clab_render").render(lab.backend.snapshot("lab1")))
    assert not any(c[:3] == ["ip", "addr", "replace"] for c in gobgp.exec_calls)  # idempotent


def test_interface_allocations_are_stable_and_never_collide(lab: SimpleNamespace) -> None:
    lab.db.create_network("second", "10.0.2.0/24", "10.0.2.1", topology_name="lab1")
    lab.db.add_daemon_network("gobgp1", "second", "10.0.2.11")
    lab.backend.snapshot("lab1")
    first = lab.db.clab.get("lab1", "gobgp1", "transit")
    other = lab.db.clab.get("lab1", "gobgp1", "second")
    assert (other["ifname"], first["ifname"]) == ("eth1", "eth2")  # first allocation goes in network-name order
    assert first["host_ifname"] != other["host_ifname"]
    lab.backend.snapshot("lab1")
    assert lab.db.clab.get("lab1", "gobgp1", "transit") == first
    lab.db.clab.release("lab1", "gobgp1", "transit")
    again = lab.db.clab.allocate("lab1", "gobgp1", "transit")
    assert again["ifname"] == "eth2" and again["id"] > other["id"]


def test_stale_allocations_are_released_and_not_reported_as_connected(lab: SimpleNamespace) -> None:
    """A deleted topology left allocations behind, so a new topology's connect answered 'already connected'."""
    lab.db.clab.allocate("lab1", "frr1", "transit")  # frr1 has no membership of transit
    assert lab.backend.data_networks("frr1") == []
    lab.backend.snapshot("lab1")
    assert lab.db.clab.get("lab1", "frr1", "transit") is None


def test_attach_applies_the_link_and_records_the_membership(lab: SimpleNamespace) -> None:
    lab.db.create_network("second", "10.0.2.0/24", "10.0.2.1", topology_name="lab1")
    result = lab.backend.attach("frr1", "second", None)
    assert result == {"ipv4": "10.0.2.2"}  # first free host address; the database is the address authority
    assert [n["name"] for n in lab.db.get_daemon_networks("frr1")] == [MGMT, "second"]
    assert lab.runner.verbs() == ["deploy:dry", "deploy"]


def test_attach_of_the_management_network_is_left_to_docker(lab: SimpleNamespace) -> None:
    assert lab.backend.attach("frr1", MGMT, None) is None


def test_detach_removes_the_link_and_the_allocation(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    lab.runner.calls.clear()
    assert lab.backend.detach("gobgp1", "transit") == {}
    assert lab.db.clab.get("lab1", "gobgp1", "transit") is None
    assert [n["name"] for n in lab.db.get_daemon_networks("gobgp1")] == [MGMT]
    assert lab.runner.verbs() == ["deploy:dry", "deploy"]


def add_ipvlan(lab: SimpleNamespace) -> None:
    lab.docker.nets["lan"] = FakeNetwork("lan", "192.168.50.0/24", "192.168.50.1")
    lab.db.create_network(
        "lan",
        "192.168.50.0/24",
        "192.168.50.1",
        "ipvlan",
        topology_name="lab1",
        external=True,
        parent_interface="wlp1s0",
    )


def test_ipvlan_network_is_attached_by_docker_with_the_allocated_interface_name(lab: SimpleNamespace) -> None:
    add_ipvlan(lab)
    start_lab_containers(lab)
    result = lab.backend.attach("frr1", "lan", "192.168.50.77")
    assert result == {"ipv4": "192.168.50.77"}
    ((container, kwargs),) = lab.docker.nets["lan"].connects
    assert container.name == "frr1"
    assert kwargs == {
        "driver_opt": {"com.docker.network.endpoint.ifname": "eth1"},
        "ipv4_address": "192.168.50.77",
    }
    assert lab.db.clab.get("lab1", "frr1", "lan")["via"] == "docker"
    assert lab.runner.calls == []  # containerlab is not involved


def test_a_recreated_node_gets_its_ipvlan_network_back(lab: SimpleNamespace) -> None:
    add_ipvlan(lab)
    start_lab_containers(lab)
    lab.backend.attach("frr1", "lan", "192.168.50.77")
    lab.docker.by_name["frr1"] = FakeContainer("frr1")  # recreated by containerlab: Docker's attachment is gone
    lab.backend.apply("lab1")
    assert len(lab.docker.nets["lan"].connects) == 2
    assert lab.docker.nets["lan"].connects[1][0] is lab.docker.by_name["frr1"]


def test_ipvlan_and_clab_interface_names_come_from_one_allocator(lab: SimpleNamespace) -> None:
    add_ipvlan(lab)
    lab.db.add_daemon_network("gobgp1", "lan", "192.168.50.78")
    lab.backend.snapshot("lab1")
    names = {a["network_name"]: a["ifname"] for a in lab.db.clab.list_for_node("lab1", "gobgp1")}
    assert names == {"lan": "eth1", "transit": "eth2"}


def test_data_networks_read_addresses_from_the_node(lab: SimpleNamespace) -> None:
    start_lab_containers(lab)
    lab.backend.apply("lab1")
    assert lab.backend.data_networks("gobgp1") == [{"name": "transit", "ips": ["10.0.1.11/24"], "ifname": "eth1"}]
    assert lab.backend.data_networks("frr1") == []


def test_teardown_destroys_the_lab_keeps_definitions_and_the_management_network(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    lab.runner.calls.clear()
    results: dict[str, Any] = {"hosts_removed": [], "daemons_removed": [], "networks_removed": [], "errors": []}
    lab.backend.teardown("lab1", results)
    assert lab.runner.calls == [["destroy", "-t", "ntt_lab1.clab.yml", "--keep-mgmt-net"]]
    assert sorted(results["daemons_removed"]) == ["frr1", "gobgp1"]
    assert results["networks_removed"] == ["transit"]
    assert not lab.docker.nets[MGMT].removed
    assert lab.db.get_daemon("gobgp1")["desired_state"] == "absent"
    assert lab.db.clab.get_state("lab1") is None


def test_materialize_converges_and_force_recreate_reconfigures(lab: SimpleNamespace) -> None:
    lab.db.set_daemon_desired_state("frr1", "absent")
    results: dict[str, Any] = {"networks_created": [], "daemons_created": [], "hosts_created": [], "errors": []}
    lab.backend.materialize("lab1", results)
    assert lab.db.get_daemon("frr1")["desired_state"] == "present"
    assert sorted(results["daemons_created"]) == ["frr1", "gobgp1"]
    assert results["networks_created"] == ["transit"]
    lab.runner.calls.clear()
    lab.backend.materialize(
        "lab1", {"networks_created": [], "daemons_created": [], "hosts_created": []}, force_recreate=True
    )
    assert lab.runner.verbs() == ["deploy:reconf"]


def test_pause_removes_the_nodes_but_keeps_the_definitions(lab: SimpleNamespace) -> None:
    """A stopped node cannot be re-wired and the reconcile loop would restart it: pausing removes the nodes."""
    lab.backend.apply("lab1")
    start_lab_containers(lab)
    lab.runner.calls.clear()
    results: dict[str, Any] = {"hosts_stopped": [], "daemons_stopped": [], "errors": []}
    lab.backend.pause("lab1", results)
    assert sorted(results["daemons_stopped"]) == ["frr1", "gobgp1"] and results["errors"] == []
    assert lab.db.get_daemon("frr1")["desired_state"] == "absent"
    assert lab.runner.calls == [["destroy", "-t", "ntt_lab1.clab.yml", "--keep-mgmt-net"]]
    assert lab.db.get_daemon("gobgp1") is not None


def test_a_network_with_members_is_reported_by_the_backend(lab: SimpleNamespace) -> None:
    assert lab.backend.network_members("transit") == ["gobgp1"]
    lab.db.set_daemon_desired_state("gobgp1", "absent")
    assert lab.backend.network_members("transit") == []


def test_remove_and_ensure_node_flip_desired_state_and_apply(lab: SimpleNamespace) -> None:
    assert lab.backend.remove_node("daemon", "frr1", delete_definition=False)
    assert lab.db.get_daemon("frr1")["desired_state"] == "absent"
    assert "frr1" not in (lab.dir / "ntt_lab1" / "ntt_lab1.clab.yml").read_text().split("nodes:")[1]
    start_lab_containers(lab)
    assert lab.backend.ensure_node("daemon", "frr1")
    assert lab.db.get_daemon("frr1")["desired_state"] == "present"


def test_create_node_writes_the_definition_before_applying(lab: SimpleNamespace) -> None:
    lab.docker.by_name["exabgp1"] = FakeContainer("exabgp1")
    result = lab.backend.create_node(
        "daemon",
        {
            "name": "exabgp1",
            "daemon_type": "exabgp",
            "asn": 65003,
            "router_id": "192.168.70.13",
            "ip_address": "192.168.70.13",
            "api_port": 6003,
            "network": MGMT,
        },
    )
    assert result == {"id": "id-exabgp1"}
    assert lab.db.get_daemon("exabgp1")["desired_state"] == "present"
    assert "exabgp1:" in (lab.dir / "ntt_lab1" / "ntt_lab1.clab.yml").read_text()


def test_a_host_gets_a_stable_api_port_stored_in_the_database(lab: SimpleNamespace) -> None:
    lab.db.create_host("h1", "gobgp1", "10.0.1.11", "192.168.70.21", "10.99.0.1", "24", topology_name="lab1")
    lab.backend.snapshot("lab1")
    port = lab.db.get_host("h1")["api_port"]
    assert port == 8000
    lab.backend.snapshot("lab1")
    assert lab.db.get_host("h1")["api_port"] == port


def test_taps_are_sidecar_nodes_of_the_lab(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    start_lab_containers(lab)
    lab.runner.calls.clear()
    created = lab.backend.create_tap(
        {"container_name": "gobgp1", "network_name": "transit", "collector_ip": "192.168.70.20"}
    )
    assert created is not None and created["tap_name"] == "tap-gobgp1-transit"
    assert "tap-gobgp1-transit" in (lab.dir / "ntt_lab1" / "ntt_lab1.clab.yml").read_text()
    stopped = lab.backend.set_tap_active("gobgp1", "transit", False)
    assert stopped is not None and "stopped" in stopped["message"]
    assert "tap-gobgp1-transit" not in (lab.dir / "ntt_lab1" / "ntt_lab1.clab.yml").read_text().split("nodes:")[1]
    lab.backend.set_tap_active("gobgp1", "transit", True)
    assert lab.backend.delete_tap("gobgp1", "transit") is not None
    assert lab.db.get_topology_tap("lab1", "gobgp1", "transit") is None


def test_taps_on_networks_the_lab_did_not_wire_stay_with_docker(lab: SimpleNamespace) -> None:
    assert lab.backend.delete_tap("gobgp1", MGMT) is None
    assert lab.backend.set_tap_active("gobgp1", MGMT, True) is None


def test_reconcile_applies_the_active_topology_and_survives_failure(lab: SimpleNamespace) -> None:
    lab.backend.reconcile_active()
    assert lab.runner.verbs() == ["deploy:dry", "deploy"]
    lab.db.set_daemon_desired_state("frr1", "absent")
    lab.runner.fail_next = True
    lab.backend.reconcile_active()  # logs, does not raise


def test_new_networks_get_a_stable_bridge_name_option(lab: SimpleNamespace) -> None:
    options = lab.backend.network_options("transit", "bridge")
    assert options is not None and options["com.docker.network.bridge.name"].startswith("nb")
    assert lab.backend.network_options("lan", "ipvlan") is None


def test_info_reports_the_pinned_version(lab: SimpleNamespace) -> None:
    assert lab.backend.info() == {"backend": "containerlab", "clab_version": "0.83.0"}


def test_create_backend_reads_the_environment(monkeypatch: pytest.MonkeyPatch, lab: SimpleNamespace) -> None:
    monkeypatch.setenv("TOPOLOGY_BACKEND", "containerlab")
    monkeypatch.setenv("NTT_LABS_DIR", "/srv/x/")
    monkeypatch.setenv("CLAB_VERSION", "0.90.1")
    backend = load("backends").create_backend(lab.docker, lab.db, lambda **_: 6001)
    assert backend.name == "containerlab"
    assert backend.runner.image == "ghcr.io/srl-labs/clab:0.90.1"
    assert backend.labs_dir == "/srv/x"


def test_remove_node_removes_a_container_containerlab_left_behind(lab: SimpleNamespace) -> None:
    """DELETE /daemons stops the container first; a node containerlab no longer knows stays, Exited (137)."""
    leftover = FakeContainer("frr1", status="exited")
    lab.docker.by_name["frr1"] = leftover
    assert lab.backend.remove_node("daemon", "frr1", delete_definition=True)
    assert leftover.removed


def test_purge_removes_the_lab_directory_through_the_runner(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    lab.backend.purge("lab1")
    assert lab.runner.removed_trees == [str(lab.dir / "ntt_lab1")]
    lab.runner.removed_trees.clear()
    (lab.dir / "ntt_lab1" / "ntt_lab1.clab.yml").unlink()
    (lab.dir / "ntt_lab1").rmdir()
    lab.backend.purge("lab1")  # nothing to remove
    assert lab.runner.removed_trees == []


def test_purge_failure_is_a_502(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    lab.runner.remove_ok = False
    with pytest.raises(HTTPException) as caught:
        lab.backend.purge("lab1")
    assert caught.value.status_code == 502 and "permission denied" in caught.value.detail


def topology_manager(lab: SimpleNamespace) -> Any:
    return load("managers.topology_manager").TopologyManager(lab.docker, lab.db, backend=lab.backend)


def test_deleting_a_topology_destroys_its_lab_then_removes_the_directory_and_the_rows(lab: SimpleNamespace) -> None:
    """F-9: the rows went and the lab stayed running."""
    lab.backend.apply("lab1")
    start_lab_containers(lab)
    lab.runner.calls.clear()
    assert topology_manager(lab).delete_topology("lab1") == {"message": "Topology 'lab1' deleted"}
    assert lab.runner.calls == [["destroy", "-t", "ntt_lab1.clab.yml", "--keep-mgmt-net"]]
    assert lab.runner.removed_trees == [str(lab.dir / "ntt_lab1")]
    assert lab.db.get_topology("lab1") is None
    assert lab.db.get_daemon("gobgp1") is None and lab.db.get_daemon("frr1") is None
    assert lab.docker.nets["transit"].removed


def test_a_topology_whose_lab_cannot_be_destroyed_keeps_its_rows(lab: SimpleNamespace) -> None:
    lab.backend.apply("lab1")
    lab.runner.fail_destroy = True
    with pytest.raises(HTTPException) as caught:
        topology_manager(lab).delete_topology("lab1")
    assert caught.value.status_code == 502
    assert lab.db.get_topology("lab1") is not None and lab.db.get_daemon("gobgp1") is not None
    assert lab.runner.removed_trees == []
