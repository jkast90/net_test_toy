"""IPsec in the nodes: charon must not install routes, a repeated create leaves one conn, a delete leaves nothing.

The edit scripts (ipsec.conf, ipsec.secrets) run for real against files in a tmp dir; the rest of the node (ip, ipsec)
is a recording fake that keeps the few facts the manager asks about (VTIs, whether an SA exists)."""

import importlib
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import docker
import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.usefixtures("app_module")


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


class ExecResult(NamedTuple):
    """What container.exec_run returns (callers use both the fields and the unpacking)."""

    exit_code: int
    output: bytes


class FakeNode:
    """A lab node as the IPsec manager sees it: exec_run runs the file-edit scripts and records everything else."""

    def __init__(self, name: str, root: Path) -> None:
        self.name = name
        self.status = "running"
        self.root = root
        self.commands: list[str] = []
        self.vtis: set[str] = set()
        self.settings: str | None = None
        self.sa_after_up = True
        self.sa = False

    def exec_run(self, cmd: str | list[str], **_kwargs: Any) -> ExecResult:
        if isinstance(cmd, str):
            return self._record(cmd)
        if cmd[:2] == ["sh", "-c"]:
            script, args = cmd[2], cmd[4:]
            if "awk" in script or ">> " in script or "touch" in script:
                return self._real(script, args)
            return self._fake_script(script, args)
        return self._record(" ".join(cmd))

    def _real(self, script: str, args: list[str]) -> ExecResult:
        done = subprocess.run(["sh", "-c", script, "sh", *args], capture_output=True, check=False)
        return ExecResult(exit_code=done.returncode, output=done.stdout + done.stderr)

    def _record(self, command: str) -> ExecResult:
        self.commands.append(command)
        if command.startswith("ipsec down") or command.startswith("ipsec restart"):
            self.sa = False
        if command.startswith("ip link show"):
            return ExecResult(exit_code=0 if command.split()[-1] in self.vtis else 1, output=b"")
        return ExecResult(exit_code=0, output=b"")

    def _fake_script(self, script: str, args: list[str]) -> ExecResult:
        self.commands.append(f"{script} {' '.join(args)}")
        if script.startswith("test "):  # the charon settings file
            changed = self.settings != args[1]
            self.settings = args[1]
            return ExecResult(exit_code=3 if changed else 0, output=b"")
        if "ip tunnel add" in script:  # (the script first deletes a VTI of that name, then adds it)
            self.vtis.add(args[0])
        elif "ip tunnel del" in script:
            self.vtis.discard(args[0])
        if script == "ip xfrm state":
            return ExecResult(exit_code=0, output=b"src 10.0.0.1 dst 10.0.0.2\n" if self.sa else b"")
        if "ipsec up" in script:
            self.sa = self.sa_after_up
        return ExecResult(exit_code=0, output=b"")

    def conf(self) -> str:
        return (self.root / "ipsec.conf").read_text() if (self.root / "ipsec.conf").exists() else ""

    def secrets(self) -> str:
        return (self.root / "ipsec.secrets").read_text() if (self.root / "ipsec.secrets").exists() else ""

    def ran(self, text: str) -> list[str]:
        return [c for c in self.commands if text in c]


class FakeNodes:
    def __init__(self, nodes: dict[str, FakeNode]) -> None:
        self.nodes = nodes

    def get(self, name: str) -> FakeNode:
        if name not in self.nodes:
            raise docker.errors.NotFound(name)
        return self.nodes[name]


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    module = load("managers.ipsec_manager")
    nodes = {}
    for name in ("frr1", "frr2", "frr3"):
        root = tmp_path / name
        root.mkdir()
        nodes[name] = FakeNode(name, root)
    current = {"node": nodes["frr1"]}

    # one set of module paths per test, switched to the node the call is about by the node-aware wrapper below
    def aim(node: FakeNode) -> None:
        monkeypatch.setattr(module, "IPSEC_CONF", str(node.root / "ipsec.conf"))
        monkeypatch.setattr(module, "IPSEC_SECRETS", str(node.root / "ipsec.secrets"))
        current["node"] = node

    class AimedNodes(FakeNodes):
        def get(self, name: str) -> FakeNode:
            node = super().get(name)
            aim(node)
            return node

    database = load("core.database").Database(str(tmp_path / "t.db"))
    database.create_topology("lab1")
    client = SimpleNamespace(containers=AimedNodes(nodes))
    manager = module.IPsecManager(client, database)
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=time.monotonic, sleep=lambda _seconds: None))
    yield SimpleNamespace(module=module, manager=manager, nodes=nodes, db=database)
    database.close()


def create(lab: SimpleNamespace, node: str = "frr1", peer: str = "frr2", **kwargs: Any) -> dict[str, Any]:
    result: dict[str, Any] = lab.manager.create_ipsec_tunnel(
        container_name=node,
        tunnel_name=lab.module.link_tunnel_name(peer),
        local_ip="10.0.0.1",
        remote_ip="10.0.0.2",
        tunnel_ip="172.31.50.1",
        psk="s3cret",
        topology_name="lab1",
        **kwargs,
    )
    return result


def test_charon_is_told_not_to_install_routes_and_restarted_for_it(lab: SimpleNamespace) -> None:
    node = lab.nodes["frr1"]
    create(lab)
    assert node.settings is not None and "install_routes = no" in node.settings
    assert node.ran("ipsec restart") and not node.ran("ipsec reload")  # charon reads strongswan.conf at start
    create(lab)
    assert node.ran("ipsec reload")  # the setting is already in place: a plain reload does


def test_creating_twice_leaves_one_conn_and_one_secret(lab: SimpleNamespace) -> None:
    node = lab.nodes["frr1"]
    create(lab)
    create(lab)
    assert node.conf().count("conn ipsec-frr2\n") == 1
    assert node.secrets().count("PSK") == 1 and '10.0.0.1 10.0.0.2 : PSK "s3cret"' in node.secrets()


def test_delete_removes_the_sa_policies_conn_secret_vti_and_row(lab: SimpleNamespace) -> None:
    node = lab.nodes["frr1"]
    create(lab, "frr1", "frr2")
    create(lab, "frr1", "frr3")  # a second tunnel on the node must survive
    vti = lab.module.vti_name("ipsec-frr2")
    assert vti in node.vtis and len(node.vtis) == 2

    lab.manager.delete_ipsec_tunnel("frr1", "ipsec-frr2")

    assert node.ran("ipsec down ipsec-frr2") and node.ran("ipsec unroute ipsec-frr2")
    assert "conn ipsec-frr2" not in node.conf() and "conn ipsec-frr3" in node.conf()
    assert vti not in node.vtis and len(node.vtis) == 1
    assert lab.db.get_ipsec_tunnel("frr1", "ipsec-frr2") is None
    assert lab.db.get_ipsec_tunnel("frr1", "ipsec-frr3") is not None


def test_two_tunnels_on_a_node_never_share_a_vti(lab: SimpleNamespace) -> None:
    names = {lab.module.vti_name(f"ipsec-frr{n}") for n in range(1, 10)}
    assert len(names) == 9 and all(len(n) <= 15 for n in names)


def test_a_link_initiates_from_its_second_end_and_waits_for_the_sa(lab: SimpleNamespace) -> None:
    first, second = lab.nodes["frr1"], lab.nodes["frr2"]
    lab.nodes["frr2"].sa_after_up = True
    lab.manager.apply_link(
        "frr1", "frr2", "10.0.0.1", "10.0.0.2", "172.31.50.1", "172.31.50.2", "30", "psk", 2, "i", "e", "lab1"
    )
    assert not first.ran("ipsec up")  # the peer's conn did not exist yet
    assert second.ran("ipsec up") and second.sa


def test_bring_up_gives_up_after_the_wait_and_says_so(lab: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    node = lab.nodes["frr1"]
    node.sa_after_up = False
    clock = iter(range(0, 1000, 20))
    monkeypatch.setattr(lab.module, "time", SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _s: None))
    result = create(lab)
    assert result["sa_established"] is False
    assert len(node.ran("ipsec up")) >= 2  # retried within the wait, not one 5 s attempt


def test_remove_link_finds_tunnels_made_under_the_older_names(lab: SimpleNamespace) -> None:
    for local, name in (("frr1", "ipsec-frr1-frr2"), ("frr2", "ipsec-frr1")):
        lab.manager.create_ipsec_tunnel(
            container_name=local,
            tunnel_name=name,
            local_ip="10.0.0.1",
            remote_ip="10.0.0.2",
            tunnel_ip="172.31.50.1",
            psk="p",
            topology_name="lab1",
            bring_up=False,
        )
    lab.manager.remove_link("frr1", "frr2")
    assert lab.db.list_ipsec_tunnels() == []
    assert "conn" not in lab.nodes["frr1"].conf() and "conn" not in lab.nodes["frr2"].conf()
    assert lab.nodes["frr1"].vtis == set() and lab.nodes["frr2"].vtis == set()


def test_remove_link_with_a_missing_node_is_not_an_error(lab: SimpleNamespace) -> None:
    lab.manager.remove_link("frr1", "gone")


def test_activate_applies_a_link_through_apply_link(lab: SimpleNamespace, tmp_path: Path) -> None:
    """configure_topology step 9 uses the same creation as the route, so both name the tunnels alike."""
    calls: list[dict[str, Any]] = []

    class Recorder:
        def apply_link(self, **kwargs: Any) -> None:
            calls.append(kwargs)

    lab.db.create_network("transit", "10.0.0.0/24", "10.0.0.254", topology_name="lab1")
    for name, asn, ip, port in (("frr1", 65001, "192.168.70.11", 6001), ("frr2", 65002, "192.168.70.12", 6002)):
        lab.db.create_daemon(name, "frr", asn, ip, ip, port, topology_name="lab1")
    lab.db.add_daemon_network("frr1", "transit", "10.0.0.1")
    lab.db.add_daemon_network("frr2", "transit", "10.0.0.2")
    lab.db.create_ipsec_link("frr1", "frr2", "transit", "172.31.50.1", "172.31.50.2", topology_name="lab1")
    topology = load("managers.topology_manager").TopologyManager(
        SimpleNamespace(containers=FakeNodes({})),
        lab.db,
        daemon_manager=SimpleNamespace(reset_networking=lambda _name: {}),
        ipsec_manager=Recorder(),
    )
    results: dict[str, Any] = {
        "errors": [],
        "bgp_peers_configured": [],
        "routes_advertised": [],
        "ipsec_links_restored": [],
    }
    topology.configure_topology("lab1", results)
    assert results["errors"] == []
    assert [(c["container1"], c["container2"], c["container1_ip"], c["container2_ip"]) for c in calls] == [
        ("frr1", "frr2", "10.0.0.1", "10.0.0.2")
    ]


def test_deleting_a_link_through_the_api_takes_its_tunnels_out_of_the_nodes(
    client: TestClient, app_module: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The UI's route (/topologies/{t}/ipsec/links) used to delete only the row."""
    removed: list[tuple[str, str]] = []
    manager = app_module.container_manager
    monkeypatch.setattr(manager.ipsec_manager, "remove_link", lambda c1, c2: removed.append((c1, c2)))
    manager.db.create_topology("ipsecroute")
    first = manager.db.create_ipsec_link(
        "a1", "a2", "transit", "172.31.60.1", "172.31.60.2", topology_name="ipsecroute"
    )
    second = manager.db.create_ipsec_link(
        "b1", "b2", "transit", "172.31.61.1", "172.31.61.2", topology_name="ipsecroute"
    )

    assert client.delete(f"/topologies/ipsecroute/ipsec/links/{first}").status_code == 200
    response = client.request(
        "DELETE", "/topologies/ipsecroute/ipsec/links/by-containers", json={"container1": "b1", "container2": "b2"}
    )

    assert response.status_code == 200, response.text
    assert removed == [("a1", "a2"), ("b1", "b2")]
    assert manager.db.get_ipsec_link(first) is None and manager.db.get_ipsec_link(second) is None


def _link(lab: SimpleNamespace, daemons: dict[str, str], sa: bool = True) -> None:
    for number, (name, kind) in enumerate(daemons.items(), start=1):
        address = f"192.168.70.{number}"
        lab.db.create_daemon(name, kind, 65000 + number, address, address, 6000 + number, topology_name="lab1")
    lab.nodes["frr2"].sa_after_up = sa
    lab.manager.apply_link(
        "frr1", "frr2", "10.0.0.1", "10.0.0.2", "172.31.50.1", "172.31.50.2", "30", "psk", 2, "i", "e", "lab1"
    )


def test_a_link_with_its_sa_up_resets_the_bgp_neighbors_on_the_tunnel_addresses(lab: SimpleNamespace) -> None:
    _link(lab, {"frr1": "frr", "frr2": "gobgp"})
    assert any(c.endswith("172.31.50.2") and "clear bgp" in c for c in lab.nodes["frr1"].commands)
    assert any(c.endswith("172.31.50.1") and "gobgp neighbor" in c and "reset" in c for c in lab.nodes["frr2"].commands)


def test_a_link_without_an_sa_resets_nothing(lab: SimpleNamespace) -> None:
    _link(lab, {"frr1": "frr", "frr2": "frr"}, sa=False)
    assert not any("clear bgp" in c for node in lab.nodes.values() for c in node.commands)


def test_hosts_and_unknown_nodes_are_not_reset(lab: SimpleNamespace) -> None:
    assert lab.manager.reset_tunnel_neighbor("frr3", "172.31.50.9") is False
    assert lab.nodes["frr3"].commands == []
