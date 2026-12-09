"""Prototypes P1 to P13 of the design (DESIGN.md 4.2) as tests of the real backend: a temporary database, the real
Docker daemon and the real runner container, on a throwaway topology. They need the lab host (NTT_LIVE=1) and its
images (make build-images); they never touch the manager or its database.
Findings: docs/validation/containerlab-prototype.md.

    NTT_LIVE=1 NTT_LABS_DIR=$HOME/ntt-labs-proto pytest services/api-container/tests/live/test_prototypes.py
"""

import importlib
import os
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import docker
import pytest

from .support import output_text, poll

pytestmark = pytest.mark.live

# importing the package builds the app's container manager; keep its database out of the real data directory
os.environ.setdefault("CONTAINER_DB_PATH", str(Path(tempfile.gettempdir()) / "ntt-prototypes-manager.db"))

MGMT = "netstream_lab_builder_network"
TOPOLOGY = "proto"
LABS_DIR = os.environ.get("NTT_LABS_DIR", str(Path.home() / "ntt-labs-proto"))
WAIT_SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "clab-wait-intfs.sh"


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


@pytest.fixture(scope="module")
def dc() -> docker.DockerClient:
    return docker.from_env()


@pytest.fixture
def backend(dc: docker.DockerClient, tmp_path: Path) -> Iterator[Any]:
    support = Path(LABS_DIR) / "support"
    support.mkdir(parents=True, exist_ok=True)
    target = support / "clab-wait-intfs.sh"
    target.write_text(WAIT_SCRIPT.read_text())
    target.chmod(0o755)
    db = load("core.database").Database(str(tmp_path / "proto.db"))
    db.create_topology(TOPOLOGY, management_network=MGMT, active=True)
    config = dc.networks.get(MGMT).attrs["IPAM"]["Config"][0]
    db.create_network(MGMT, config["Subnet"], config["Gateway"], topology_name=TOPOLOGY)
    db.create_network("protonet", "10.78.1.0/24", "10.78.1.1", topology_name=TOPOLOGY)
    for name, ip, port in (("proto1", "192.168.70.201", 6201), ("proto2", "192.168.70.202", 6202)):
        db.create_daemon(name, "gobgp", 65201, ip, ip, port, topology_name=TOPOLOGY)
        db.add_daemon_network(name, MGMT, ip)
        db.add_daemon_network(name, "protonet", f"10.78.1.{ip.rsplit('.', 1)[1]}")
    runner = load("backends.clab_runner").EphemeralContainerRunner(dc, "ghcr.io/srl-labs/clab:0.83.0", LABS_DIR)
    lab = load("backends.clab_backend").ContainerlabBackend(
        dc, db, lambda **_: 6200, runner, LABS_DIR, api_wait_seconds=5, poll_seconds=1
    )
    yield lab
    results: dict[str, Any] = {"hosts_removed": [], "daemons_removed": [], "networks_removed": [], "errors": []}
    lab.teardown(TOPOLOGY, results)
    db.close()


def started(dc: docker.DockerClient, name: str) -> tuple[str, str]:
    container = dc.containers.get(name)
    return str(container.id), str(container.attrs["State"]["StartedAt"])


def interfaces(dc: docker.DockerClient, name: str) -> set[str]:
    return set(output_text(dc.containers.get(name).exec_run(["ls", "/sys/class/net"]).output).split())


def test_P9_P1_P2_runner_deploys_the_lab_and_keeps_the_management_network(
    backend: Any, dc: docker.DockerClient
) -> None:
    result = backend.apply(TOPOLOGY)
    assert not result.skipped
    assert {"eth0", "eth1"} <= interfaces(dc, "proto1")  # P4: the wait wrapper blocked until the link existed
    assert dc.containers.get("proto1").attrs["NetworkSettings"]["Networks"][MGMT]["IPAddress"] == "192.168.70.201"  # P2
    ping = dc.containers.get("proto1").exec_run(["ping", "-c", "2", "-W", "2", "10.78.1.202"])
    assert ping.exit_code == 0, output_text(ping.output)
    results: dict[str, Any] = {"hosts_removed": [], "daemons_removed": [], "networks_removed": [], "errors": []}
    backend.teardown(TOPOLOGY, results)
    assert dc.networks.get(MGMT)  # P2: never deleted by destroy


def test_P3_apply_touches_only_what_changed(backend: Any, dc: docker.DockerClient) -> None:
    backend.apply(TOPOLOGY)
    before = started(dc, "proto1")
    backend.db.create_daemon("proto3", "gobgp", 65201, "192.168.70.203", "192.168.70.203", 6203, topology_name=TOPOLOGY)
    backend.db.add_daemon_network("proto3", MGMT, "192.168.70.203")
    backend.db.add_daemon_network("proto3", "protonet", "10.78.1.203")
    backend.apply(TOPOLOGY)
    assert started(dc, "proto1") == before  # P1/T-10: an unrelated node is untouched
    assert dc.containers.get("proto3").status == "running"
    backend.db.set_daemon_desired_state("proto3", "absent")
    backend.apply(TOPOLOGY)
    assert not [c for c in dc.containers.list(all=True) if c.name == "proto3"]
    assert started(dc, "proto1") == before


def test_P3_a_vanished_container_comes_back_with_its_links(backend: Any, dc: docker.DockerClient) -> None:
    backend.apply(TOPOLOGY)
    dc.containers.get("proto2").remove(force=True)
    backend.apply(TOPOLOGY)
    poll(lambda: "eth1" in interfaces(dc, "proto2"), what="proto2 data link")


def test_P5_C12_an_exited_node_and_a_restarted_node_are_repaired(backend: Any, dc: docker.DockerClient) -> None:
    backend.apply(TOPOLOGY)
    dc.containers.get("proto2").stop(timeout=3)
    dc.containers.get("proto1").restart(timeout=3)  # a Docker restart drops the data links (kinds/linux)
    assert "eth1" not in interfaces(dc, "proto1")
    result = backend.apply(TOPOLOGY)  # what the 30 s reconcile loop does
    assert any("proto2" in d for d in result.drift) and any("proto1" in d for d in result.drift)
    poll(lambda: "eth1" in interfaces(dc, "proto1") and dc.containers.get("proto2").status == "running", what="repair")
    poll(lambda: "eth1" in interfaces(dc, "proto2"), what="proto2 data link")


def test_P8_tap_sidecar_is_a_lab_node_that_follows_its_target(backend: Any, dc: docker.DockerClient) -> None:
    backend.apply(TOPOLOGY)
    created = backend.create_tap(
        {"container_name": "proto1", "network_name": "protonet", "collector_ip": "192.168.70.20"}
    )
    assert created["tap_name"] == "tap-proto1-protonet"
    tap = poll(lambda: dc.containers.get("tap-proto1-protonet"), what="tap node")
    assert tap.attrs["HostConfig"]["NetworkMode"] == f"container:{dc.containers.get('proto1').id}"
    before_target = started(dc, "proto1")
    backend.delete_tap("proto1", "protonet")
    assert not [c for c in dc.containers.list(all=True) if c.name == "tap-proto1-protonet"]
    assert started(dc, "proto1") == before_target  # removing the sidecar leaves its target alone


def test_P12_two_applies_at_once_converge(backend: Any, dc: docker.DockerClient) -> None:
    errors: list[BaseException] = []

    def run() -> None:
        try:
            backend.apply(TOPOLOGY)
        except Exception as e:  # recorded and asserted below
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=600)
    assert errors == []
    assert backend.apply(TOPOLOGY).skipped


def test_P13_soak_adding_and_removing_a_node_leaks_nothing(backend: Any, dc: docker.DockerClient) -> None:
    backend.apply(TOPOLOGY)
    cycles = int(os.environ.get("NTT_SOAK_CYCLES", "10"))
    for _ in range(cycles):
        backend.db.set_daemon_desired_state("proto2", "absent")
        backend.apply(TOPOLOGY)
        backend.db.set_daemon_desired_state("proto2", "present")
        backend.apply(TOPOLOGY)
    labelled = [str(c.name) for c in dc.containers.list(all=True, filters={"label": "containerlab=ntt_proto"})]
    assert sorted(labelled) == ["proto1", "proto2"]
    names = output_text(dc.containers.get("proto1").exec_run(["ls", "/sys/class/net"]).output).split()
    assert names.count("eth1") == 1
