"""
The containerlab topology backend.

Containerlab creates and wires the lab nodes; nothing else changes. The nodes are ordinary Docker containers with the
names, labels and published ports the Docker backend gives them, so reads, exec, logs and every in-container
configuration path keep using the Docker SDK and the daemons' own APIs.

How a change reaches the lab (DESIGN.md 2.4): the manager renders the complete desired topology from the database and
runs ``containerlab deploy`` against the running lab, which since 0.78 reconciles in place (it adds and removes nodes
and links and recreates only nodes whose tracked definition changed).
Verified on the lab host (docs/validation/containerlab-prototype.md):
unrelated nodes keep their container id and start time; ``labels`` and ``sysctls`` changes are not applied to an
existing node; a vanished container is re-created with its links; an exited container makes ``deploy`` fail, so the
manager removes exited lab containers before it applies.

The configure step (interface addresses) runs by Docker exec after every apply; BGP, GRE, IPsec, routes, loopback,
gateway and NetFlow stay in the managers' existing, idempotent code.
"""

import ipaddress
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import docker
from docker import DockerClient
from fastapi import HTTPException

from ..core.database import Database
from .base import NodeKind
from .clab_render import Rendered, Snapshot, bridge_name_for, lab_name, render, with_prefix
from .clab_runner import ClabRunner

logger = logging.getLogger("container-api")


def _text(output: Any) -> str:
    """Docker exec output (bytes unless demuxed) as text."""
    return cast(bytes, output).decode(errors="replace")


DEFAULT_MANAGEMENT_NETWORK = "netstream_lab_builder_network"
BRIDGE_OPTION = "com.docker.network.bridge.name"
IFNAME_OPTION = "com.docker.network.endpoint.ifname"
SECOND_FOR_API = 120


class ClabError(Exception):
    """containerlab (or the runner) failed; the message carries the tail of its output."""


@dataclass
class ApplyResult:
    skipped: bool = False
    plan: dict[str, Any] = field(default_factory=dict)
    drift: list[str] = field(default_factory=list)


class ContainerlabBackend:
    """Builds the lab with containerlab, driven through a runner container."""

    name = "containerlab"
    owns_wiring = True

    def __init__(
        self,
        client: DockerClient,
        db: Database,
        next_port: Any,
        runner: ClabRunner,
        labs_dir: str,
        *,
        version: str = "0.83.0",
        container_api_url: str = "http://container-manager:5000",
        api_wait_seconds: float = SECOND_FOR_API,
        iface_wait_seconds: float = 20,
        poll_seconds: float = 1,
    ) -> None:
        self.client = client
        self.db = db
        self.get_next_available_port = next_port
        self.runner = runner
        self.labs_dir = labs_dir.rstrip("/")
        self.version = version
        self.container_api_url = container_api_url
        self.api_wait_seconds = api_wait_seconds
        self.iface_wait_seconds = iface_wait_seconds
        self.poll_seconds = poll_seconds
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()
        # Called with (topology, node names) after a reconcile re-created or re-linked nodes; set by ContainerManager
        self.on_recovered: Callable[[str, list[str]], None] | None = None

    def info(self) -> dict[str, Any]:
        return {"backend": self.name, "clab_version": self.version}

    # ------------------------------------------------------------------------------------------------------------
    # Paths, locks
    # ------------------------------------------------------------------------------------------------------------

    def lab_dir(self, topology: str) -> Path:
        return Path(self.labs_dir) / lab_name(topology)

    def topo_file(self, topology: str) -> Path:
        return self.lab_dir(topology) / f"{lab_name(topology)}.clab.yml"

    def _lock(self, topology: str) -> threading.RLock:
        with self._locks_guard:
            return self._locks.setdefault(topology, threading.RLock())

    # ------------------------------------------------------------------------------------------------------------
    # Docker networks (the L2 segments stay Docker network objects: IPAM, GET /networks and the host gateway
    # address are unchanged; containerlab attaches nodes to the Linux bridge behind them)
    # ------------------------------------------------------------------------------------------------------------

    def network_options(self, name: str, driver: str) -> dict[str, str] | None:
        if driver != "bridge":
            return None
        return {BRIDGE_OPTION: bridge_name_for(self._active_topology_name(), name)}

    def _active_topology_name(self) -> str:
        active = self.db.get_active_topology()
        return str(active["name"]) if active else "default"

    def _network_facts(self, name: str) -> dict[str, Any] | None:
        """subnet, gateway and bridge device of an existing Docker network."""
        try:
            network = self.client.networks.get(name)
        except docker.errors.NotFound:
            return None
        config = (network.attrs.get("IPAM", {}).get("Config") or [{}])[0]
        options = network.attrs.get("Options") or {}
        bridge = options.get(BRIDGE_OPTION) or f"br-{str(network.attrs.get('Id', network.id))[:12]}"
        return {"subnet": config.get("Subnet", ""), "gateway": config.get("Gateway", ""), "bridge": bridge}

    def _ensure_networks(self, topology: str, mgmt: str) -> None:
        """Every bridge or ipvlan network exists in Docker, and bridge networks have a recorded device."""
        for net in self.db.list_networks(topology_name=topology):
            if net["name"] == mgmt:
                continue
            driver = net.get("driver") or "bridge"
            if driver == "macvlan":
                continue  # a containerlab link to the parent interface; no Docker network
            facts = self._network_facts(net["name"])
            if facts is None:
                facts = self._create_network(topology, net, driver)
            if driver == "bridge" and net.get("bridge_name") != facts["bridge"]:
                self.db.set_network_bridge_name(net["name"], facts["bridge"])

    def _create_network(self, topology: str, net: dict[str, Any], driver: str) -> dict[str, Any]:
        options: dict[str, str] = {}
        if driver == "bridge":
            options[BRIDGE_OPTION] = net.get("bridge_name") or bridge_name_for(topology, net["name"])
        elif driver in ("ipvlan", "macvlan") and net.get("parent_interface"):
            options["parent"] = net["parent_interface"]
            if driver == "ipvlan":
                options["ipvlan_mode"] = "l2"
        pool = docker.types.IPAMPool(subnet=net["subnet"], gateway=net["gateway"])
        created = self.client.networks.create(
            name=net["name"],
            driver=driver,
            ipam=docker.types.IPAMConfig(pool_configs=[pool]),
            check_duplicate=True,
            options=options or None,
        )
        logger.info(f"[ContainerlabBackend] Created network '{net['name']}' (driver={driver})")
        facts = self._network_facts(net["name"])
        if facts is None:
            raise ClabError(f"network '{net['name']}' vanished after creation ({created.short_id})")
        return facts

    # ------------------------------------------------------------------------------------------------------------
    # The snapshot the renderer reads
    # ------------------------------------------------------------------------------------------------------------

    def _management_network(self, topology: str) -> str:
        row = self.db.get_topology(topology) or {}
        return str(row.get("management_network") or DEFAULT_MANAGEMENT_NETWORK)

    def _used_ports(self) -> set[int]:
        used = {int(d["api_port"]) for d in self.db.list_daemons() if d.get("api_port")}
        used |= {int(h["api_port"]) for h in self.db.list_hosts() if h.get("api_port")}
        return used

    def _host_api_port(self, host: dict[str, Any]) -> int:
        """A host's API port, chosen once and stored (the Docker path reads it back from the container's labels)."""
        if host.get("api_port"):
            return int(host["api_port"])
        used = self._used_ports()
        port = int(self.get_next_available_port(start_port=8000, end_port=9000))
        while port in used:
            port = int(self.get_next_available_port(start_port=port + 1, end_port=9000))
        self.db.set_host_api_port(host["name"], port)
        return port

    def _free_address(self, topology: str, network: dict[str, Any]) -> str:
        """The first free host address of a network (the database is the address authority for data networks)."""
        taken = {network.get("gateway", "")}
        for d in self.db.list_daemons(topology_name=topology):
            taken |= {
                n.get("ipv4_address") for n in self.db.get_daemon_networks(d["name"]) if n["name"] == network["name"]
            }
        for h in self.db.list_hosts(topology_name=topology):
            taken |= {
                n.get("ipv4_address") for n in self.db.get_host_networks(h["name"]) if n["name"] == network["name"]
            }
        taken_ips = {t.split("/")[0] for t in taken if t}
        for candidate in ipaddress.ip_network(network["subnet"], strict=False).hosts():
            if str(candidate) not in taken_ips:
                return str(candidate)
        raise ClabError(f"network '{network['name']}' has no free address")

    def _prune_allocations(self, topology: str, daemons: list[dict[str, Any]], hosts: list[dict[str, Any]]) -> None:
        """Interface allocations follow the memberships in the database: one whose membership is gone (a deleted
        topology, network or node, or a removed attachment) is released so a later attachment starts clean."""
        wanted = {(d["name"], m["name"]) for d in daemons for m in self.db.get_daemon_networks(d["name"])}
        wanted |= {(h["name"], m["name"]) for h in hosts for m in self.db.get_host_networks(h["name"])}
        for allocation in self.db.clab.list_for_topology(topology):
            if (allocation["node_name"], allocation["network_name"]) not in wanted:
                self.db.clab.release(topology, allocation["node_name"], allocation["network_name"])

    def snapshot(self, topology: str) -> Snapshot:
        mgmt = self._management_network(topology)
        self._ensure_networks(topology, mgmt)
        mgmt_facts = self._network_facts(mgmt) or {"subnet": "", "gateway": ""}
        networks = [
            {
                "name": n["name"],
                "subnet": n["subnet"],
                "gateway": n["gateway"],
                "driver": n.get("driver") or "bridge",
                "bridge_name": (self._network_facts(n["name"]) or {}).get("bridge") or n.get("bridge_name"),
                "parent_interface": n.get("parent_interface"),
            }
            for n in self.db.list_networks(topology_name=topology)
            if n["name"] != mgmt
        ]
        net_by_name = {n["name"]: n for n in networks}
        daemons = self.db.list_daemons(topology_name=topology)
        hosts = [{**h, "api_port": self._host_api_port(h)} for h in self.db.list_hosts(topology_name=topology)]
        self._prune_allocations(topology, daemons, hosts)

        attachments: list[dict[str, Any]] = []
        present = [d for d in daemons if d.get("desired_state") != "absent"] + [
            h for h in hosts if h.get("desired_state") != "absent"
        ]
        for node in present:
            memberships = (
                self.db.get_daemon_networks(node["name"])
                if "daemon_type" in node
                else self.db.get_host_networks(node["name"])
            )
            for membership in sorted(memberships, key=lambda m: str(m["name"])):
                net = net_by_name.get(membership["name"])
                if net is None:
                    continue
                via = "docker" if net["driver"] == "ipvlan" else "clab"
                allocation = self.db.clab.allocate(topology, node["name"], net["name"], via)
                address = membership.get("ipv4_address")
                if not address and via == "clab":
                    address = self._free_address(topology, net)
                    if "daemon_type" in node:
                        self.db.add_daemon_network(node["name"], net["name"], address)
                    else:
                        self.db.add_host_network(node["name"], net["name"], address)
                attachments.append(
                    {
                        "id": allocation["id"],
                        "node": node["name"],
                        "network": net["name"],
                        "ifname": allocation["ifname"],
                        "host_ifname": allocation["host_ifname"],
                        "via": via,
                        "ipv4": with_prefix(address, net["subnet"]) if address else None,
                    }
                )
        taps = self.db.list_topology_taps(topology_name=topology)
        return Snapshot(
            topology=topology,
            labs_dir=self.labs_dir,
            management_network=mgmt,
            mgmt_subnet=mgmt_facts["subnet"],
            mgmt_gateway=mgmt_facts["gateway"],
            container_api_url=self.container_api_url,
            netflow_collector=os.getenv("NETFLOW_COLLECTOR", ""),
            networks=networks,
            daemons=daemons,
            hosts=hosts,
            attachments=attachments,
            taps=taps,
        )

    # ------------------------------------------------------------------------------------------------------------
    # Apply
    # ------------------------------------------------------------------------------------------------------------

    def _lab_containers(self, topology: str) -> list[Any]:
        return list(self.client.containers.list(all=True, filters={"label": f"containerlab={lab_name(topology)}"}))

    def drift(self, topology: str, rendered: Rendered) -> list[str]:
        """Differences between the rendered topology and the running lab (containers and interfaces)."""
        problems: list[str] = []
        running = {c.name: c for c in self._lab_containers(topology)}
        for node, definition in rendered.document["topology"]["nodes"].items():
            if definition["kind"] == "bridge":
                continue
            container = running.get(node)
            if container is None:
                problems.append(f"{node}: no container")
            elif container.status != "running":
                problems.append(f"{node}: {container.status}")
        wanted: dict[str, set[str]] = {}
        for link in rendered.document["topology"]["links"]:
            endpoints = link.get("endpoints") or []
            if link.get("type") == "macvlan":
                endpoints = [f"{link['endpoint']['node']}:{link['endpoint']['interface']}"]
            for endpoint in endpoints[:1]:
                node, _, interface = endpoint.partition(":")
                wanted.setdefault(node, set()).add(interface)
        for node, interfaces in sorted(wanted.items()):
            container = running.get(node)
            if container is None or container.status != "running":
                continue
            present = self._interfaces(container)
            for interface in sorted(interfaces - present):
                problems.append(f"{node}: interface {interface} missing")
        return problems

    @staticmethod
    def _interfaces(container: Any) -> set[str]:
        result = container.exec_run(["ls", "/sys/class/net"])
        if result.exit_code != 0:
            return set()
        return set(_text(result.output).split())

    def _write_topology(self, topology: str, rendered: Rendered) -> Path:
        path = self.topo_file(topology)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(rendered.text)
        temporary.replace(path)
        return path

    def _run(self, topology: str, args: list[str], *, timeout: float = 420) -> str:
        result = self.runner.run(args, workdir=str(self.lab_dir(topology)), timeout=timeout)
        if not result.ok:
            raise ClabError(f"containerlab {' '.join(args[:1])} failed (exit {result.exit_code}): {result.tail}")
        return result.stdout

    def plan(self, topology: str) -> dict[str, Any]:
        """containerlab's reconciliation plan for the current database (nothing is changed)."""
        with self._lock(topology):
            rendered = render(self.snapshot(topology))
            path = self._write_topology(topology, rendered)
            return self._dry_run(topology, path)

    def _dry_run(self, topology: str, path: Path) -> dict[str, Any]:
        result = self.runner.run(
            ["deploy", "-t", path.name, "--dry-run", "--format", "json"], workdir=str(self.lab_dir(topology))
        )
        if not result.ok:
            raise ClabError(f"containerlab dry-run failed (exit {result.exit_code}): {result.tail}")
        try:
            plan = json.loads(result.stdout)
        except json.JSONDecodeError:
            logger.warning("[ContainerlabBackend] dry-run output was not JSON")
            return {}
        return plan if isinstance(plan, dict) else {}

    def apply(
        self,
        topology: str,
        *,
        force: bool = False,
        reconfigure: bool = False,
        expect_recreate: frozenset[str] = frozenset(),
    ) -> ApplyResult:
        """Converge the lab to the database. Cheap when nothing changed."""
        with self._lock(topology):
            rendered = render(self.snapshot(topology))
            state = self.db.clab.get_state(topology)
            unchanged = bool(state and state.get("topo_sha256") == rendered.sha256 and not state.get("last_error"))
            problems = self.drift(topology, rendered) if unchanged else []
            if unchanged and not problems and not reconfigure and not force:
                self._reattach_docker_networks(topology)
                return ApplyResult(skipped=True)
            lab = lab_name(topology)
            has_nodes = any(n["kind"] != "bridge" for n in rendered.document["topology"]["nodes"].values())
            try:
                if not has_nodes:
                    self._destroy(topology)
                    plan: dict[str, Any] = {}
                else:
                    path = self._write_topology(topology, rendered)
                    if reconfigure:
                        self._run(topology, ["deploy", "-t", path.name, "--reconfigure"])
                        plan = {"reconfigure": True}
                    else:
                        self._remove_exited(topology)
                        plan = self._dry_run(topology, path)
                        surprise = [n for n in (plan.get("recreated-nodes") or []) if n not in expect_recreate]
                        if surprise and not force:
                            raise HTTPException(
                                status_code=409,
                                detail=(
                                    f"Applying lab '{lab}' would recreate {surprise}, which this change did not ask "
                                    "for. Repeat with force to allow it."
                                ),
                            )
                        self._run(topology, ["deploy", "-t", path.name])
            except HTTPException:
                raise
            except ClabError as e:
                self.db.clab.set_state(topology, lab, None, last_error=str(e))
                raise
            self.db.clab.set_state(topology, lab, rendered.sha256, last_plan=json.dumps(plan))
            self._reattach_docker_networks(topology)
            self.configure(topology, rendered)
            return ApplyResult(plan=plan, drift=problems)

    def _remove_exited(self, topology: str) -> None:
        """deploy cannot reconcile a stopped node; removing it lets deploy re-create it with its links."""
        for container in self._lab_containers(topology):
            if container.status != "running":
                logger.info(f"[ContainerlabBackend] Removing {container.status} lab container '{container.name}'")
                container.remove(force=True)

    def _destroy(self, topology: str) -> None:
        path = self.topo_file(topology)
        if path.exists() or self._lab_containers(topology):
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("")
            self._run(topology, ["destroy", "-t", path.name, "--keep-mgmt-net"])

    # ------------------------------------------------------------------------------------------------------------
    # Configure step: addresses (idempotent, by Docker exec)
    # ------------------------------------------------------------------------------------------------------------

    def configure(self, topology: str, rendered: Rendered) -> None:
        for entry in rendered.addresses:
            try:
                container = self.client.containers.get(entry["node"])
            except docker.errors.NotFound:
                continue
            if container.status != "running":
                continue
            self._ensure_address(container, entry["iface"], entry["cidr"])

    def _ensure_address(self, container: Any, interface: str, cidr: str) -> None:
        deadline = time.monotonic() + self.iface_wait_seconds
        while interface not in self._interfaces(container):
            if time.monotonic() > deadline:
                logger.warning(f"[ContainerlabBackend] {container.name}: interface {interface} did not appear")
                return
            time.sleep(self.poll_seconds)
        current = container.exec_run(["ip", "-o", "-4", "addr", "show", "dev", interface])
        if cidr not in _text(current.output):
            result = container.exec_run(["ip", "addr", "replace", cidr, "dev", interface])
            if result.exit_code != 0:
                logger.warning(f"[ContainerlabBackend] {container.name}: ip addr {cidr} failed: {result.output!r}")
        container.exec_run(["ip", "link", "set", interface, "up"])

    def wait_for_api(self, container_name: str, port: int) -> bool:
        """The images run pip install at start; their API is not up for a while."""
        deadline = time.monotonic() + self.api_wait_seconds
        probe = f"import socket;socket.create_connection(('127.0.0.1',{port}),1)"
        while time.monotonic() < deadline:
            try:
                container = self.client.containers.get(container_name)
                if container.status == "running" and container.exec_run(["python3", "-c", probe]).exit_code == 0:
                    return True
            except docker.errors.APIError:
                pass
            time.sleep(self.poll_seconds)
        logger.warning(f"[ContainerlabBackend] {container_name}: API on port {port} not up after the wait")
        return False

    # ------------------------------------------------------------------------------------------------------------
    # Networks that Docker attaches (ipvlan: containerlab has no link type for it)
    # ------------------------------------------------------------------------------------------------------------

    def _docker_attach(self, topology: str, node: str, network: str, ipv4: str | None) -> str | None:
        """docker network connect with the interface name from the allocation (so it cannot clash with clab's)."""
        allocation = self.db.clab.allocate(topology, node, network, "docker")
        container = self.client.containers.get(node)
        container.reload()
        if network in container.attrs.get("NetworkSettings", {}).get("Networks", {}):
            return ipv4
        docker_network = self.client.networks.get(network)
        kwargs: dict[str, Any] = {"driver_opt": {IFNAME_OPTION: allocation["ifname"]}}
        if ipv4:
            kwargs["ipv4_address"] = ipv4.split("/")[0]
        docker_network.connect(container, **kwargs)
        container.reload()
        info = container.attrs["NetworkSettings"]["Networks"].get(network, {})
        return str(info.get("IPAddress") or ipv4 or "") or None

    def _reattach_docker_networks(self, topology: str) -> None:
        """A recreated node loses the networks Docker attached to it (containerlab does not know them): reattach."""
        for allocation in self.db.clab.list_for_topology(topology):
            if allocation["via"] != "docker":
                continue
            try:
                node = allocation["node_name"]
                membership = self._membership(node, allocation["network_name"])
                if membership is None or self._node_row(node).get("desired_state") == "absent":
                    continue
                container = self.client.containers.get(node)
                if container.status != "running":
                    continue
                self._docker_attach(topology, node, allocation["network_name"], membership.get("ipv4_address"))
            except (docker.errors.APIError, ClabError) as e:
                logger.warning(f"[ContainerlabBackend] could not reattach {allocation['node_name']}: {e}")

    # ------------------------------------------------------------------------------------------------------------
    # The seam: topology level
    # ------------------------------------------------------------------------------------------------------------

    def materialize(self, topology_name: str, results: dict[str, Any], *, force_recreate: bool = False) -> None:
        for d in self.db.list_daemons(topology_name=topology_name):
            if d.get("desired_state") == "absent":
                self.db.set_daemon_desired_state(d["name"], "present")
        for h in self.db.list_hosts(topology_name=topology_name):
            if h.get("desired_state") == "absent":
                self.db.set_host_desired_state(h["name"], "present")
        mgmt = self._management_network(topology_name)
        for net in self.db.list_networks(topology_name=topology_name):
            if net["name"] != mgmt and self._network_facts(net["name"]) is None and net.get("driver") != "macvlan":
                results["networks_created"].append(net["name"])
        try:
            self.apply(topology_name, reconfigure=force_recreate)
        except ClabError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        results["daemons_created"].extend(d["name"] for d in self.db.list_daemons(topology_name=topology_name))
        results["hosts_created"].extend(h["name"] for h in self.db.list_hosts(topology_name=topology_name))

    def ensure_started(self, topology_name: str) -> None:
        for d in self.db.list_daemons(topology_name=topology_name):
            self.wait_for_api(d["name"], 5000)

    def teardown(self, topology_name: str, results: dict[str, Any]) -> None:
        with self._lock(topology_name):
            try:
                self._destroy(topology_name)
            except ClabError as e:
                results["errors"].append({"type": "lab", "name": lab_name(topology_name), "error": str(e)})
            for d in self.db.list_daemons(topology_name=topology_name):
                results["daemons_removed"].append(d["name"])
                self.db.set_daemon_desired_state(d["name"], "absent")
            for h in self.db.list_hosts(topology_name=topology_name):
                results["hosts_removed"].append(h["name"])
                self.db.set_host_desired_state(h["name"], "absent")
            mgmt = self._management_network(topology_name)
            for net in self.db.list_networks(topology_name=topology_name):
                if net["name"] == mgmt or (net.get("driver") == "macvlan"):
                    continue
                try:
                    self.client.networks.get(net["name"]).remove()
                    results["networks_removed"].append(net["name"])
                except docker.errors.NotFound:
                    results["networks_removed"].append(net["name"])
                except docker.errors.APIError as e:
                    results["errors"].append({"type": "network", "name": net["name"], "error": str(e)})
            self.db.clab.clear_state(topology_name)

    def purge(self, topology_name: str) -> None:
        """Remove the lab directory (containerlab's own files in it are root's, so the runner does it)."""
        with self._lock(topology_name):
            directory = self.lab_dir(topology_name)
            if not directory.exists():
                return
            result = self.runner.remove_tree(str(directory))
            if not result.ok:
                raise HTTPException(
                    status_code=502, detail=f"Could not remove the lab directory {directory}: {result.tail}"
                )

    def pause(self, topology_name: str, results: dict[str, Any]) -> None:
        """Take the lab down but keep every definition. A stopped node cannot be re-wired by containerlab (and the
        reconcile loop would restart it), so pausing removes the nodes and activate brings them back."""
        stopped = {"daemons": results["daemons_stopped"], "hosts": results["hosts_stopped"]}
        for d in self.db.list_daemons(topology_name=topology_name):
            self.db.set_daemon_desired_state(d["name"], "absent")
            stopped["daemons"].append(d["name"])
        for h in self.db.list_hosts(topology_name=topology_name):
            self.db.set_host_desired_state(h["name"], "absent")
            stopped["hosts"].append(h["name"])
        try:
            self.apply(topology_name)
        except ClabError as e:
            results["errors"].append({"type": "lab", "name": lab_name(topology_name), "error": str(e)})

    # ------------------------------------------------------------------------------------------------------------
    # The seam: per node
    # ------------------------------------------------------------------------------------------------------------

    def _node_row(self, name: str) -> dict[str, Any]:
        return self.db.get_daemon(name) or self.db.get_host(name) or {}

    def _topology_of(self, name: str) -> str:
        row = self._node_row(name)
        return str(row.get("topology_name") or self._active_topology_name())

    def _membership(self, node: str, network: str) -> dict[str, Any] | None:
        rows = self.db.get_daemon_networks(node) if self.db.get_daemon(node) else self.db.get_host_networks(node)
        return next((r for r in rows if r["name"] == network), None)

    def create_node(self, kind: NodeKind, spec: dict[str, Any]) -> dict[str, Any] | None:
        topology = spec.get("topology_name") or self._active_topology_name()
        name = spec["name"]
        if kind == "daemon":
            self.db.create_daemon(
                name=name,
                daemon_type=spec["daemon_type"],
                asn=spec["asn"],
                router_id=spec["router_id"],
                ip_address=spec["ip_address"],
                api_port=spec["api_port"],
                docker_image=f"{spec['daemon_type']}-unified",
                topology_name=topology,
            )
            self.db.set_daemon_desired_state(name, "present")
            self.db.add_daemon_network(
                daemon_name=name,
                network_name=spec.get("network") or self._management_network(topology),
                ipv4_address=spec["ip_address"],
            )
        else:
            self.db.create_host(
                name=name,
                gateway_daemon=spec["gateway_daemon"],
                gateway_ip=spec["gateway_ip"],
                container_ip=spec.get("container_ip") or "auto",
                loopback_ip=spec["loopback_ip"],
                loopback_network=spec["loopback_network"],
                topology_name=topology,
            )
            self.db.set_host_desired_state(name, "present")
            if spec.get("api_port"):
                self.db.set_host_api_port(name, spec["api_port"])
            self.db.add_host_network(
                host_name=name, network_name=spec["network"], ipv4_address=spec.get("container_ip")
            )
        try:
            self.apply(topology)
        except ClabError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        container = self.client.containers.get(name)
        container.reload()
        result: dict[str, Any] = {"id": container.short_id}
        if kind == "host" and not spec.get("container_ip"):
            nets = container.attrs.get("NetworkSettings", {}).get("Networks", {})
            mgmt = spec.get("network") or self._management_network(topology)
            result["container_ip"] = (nets.get(mgmt) or {}).get("IPAddress") or "auto"
        return result

    def ensure_node(self, kind: NodeKind, name: str) -> bool:
        topology = self._topology_of(name)
        (self.db.set_daemon_desired_state if kind == "daemon" else self.db.set_host_desired_state)(name, "present")
        try:
            self.apply(topology)
        except ClabError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        if kind == "daemon":
            self.wait_for_api(name, 5000)
        return True

    def remove_node(self, kind: NodeKind, name: str, *, delete_definition: bool) -> bool:
        topology = self._topology_of(name)
        (self.db.set_daemon_desired_state if kind == "daemon" else self.db.set_host_desired_state)(name, "absent")
        try:
            self.apply(topology)
        except ClabError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        # containerlab reconciles only the nodes it is told about: one it no longer knows (the manager stopped it
        # first, or its topology is gone) is left behind, stopped, so it is removed here
        try:
            self.client.containers.get(name).remove(force=True)
        except docker.errors.NotFound:
            pass
        if delete_definition:
            self.db.clab.release_node(topology, name)
        return True

    def attach(self, container_name: str, network_name: str, ipv4_address: str | None) -> dict[str, Any] | None:
        topology = self._topology_of(container_name)
        if network_name == self._management_network(topology):
            return None  # eth0 is Docker's, as before
        network = self.db.get_network(network_name)
        if network is None:
            raise HTTPException(status_code=404, detail=f"Network '{network_name}' is not defined in the topology")
        is_daemon = self.db.get_daemon(container_name) is not None
        (self.db.add_daemon_network if is_daemon else self.db.add_host_network)(
            container_name, network_name, ipv4_address
        )
        try:
            if (network.get("driver") or "bridge") == "ipvlan":
                self._ensure_networks(topology, self._management_network(topology))
                address = self._docker_attach(topology, container_name, network_name, ipv4_address)
            else:
                self.apply(topology)
                allocation = self.db.clab.get(topology, container_name, network_name)
                address = ipv4_address
                if not address and allocation:
                    member = self._membership(container_name, network_name) or {}
                    address = member.get("ipv4_address")
        except ClabError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        (self.db.add_daemon_network if is_daemon else self.db.add_host_network)(container_name, network_name, address)
        return {"ipv4": address}

    def detach(self, container_name: str, network_name: str) -> dict[str, Any] | None:
        topology = self._topology_of(container_name)
        if network_name == self._management_network(topology):
            return None
        allocation = self.db.clab.get(topology, container_name, network_name)
        is_daemon = self.db.get_daemon(container_name) is not None
        (self.db.remove_daemon_network if is_daemon else self.db.remove_host_network)(container_name, network_name)
        self.db.clab.release(topology, container_name, network_name)
        try:
            if allocation and allocation["via"] == "docker":
                container = self.client.containers.get(container_name)
                self.client.networks.get(network_name).disconnect(container)
            else:
                self.apply(topology)
        except ClabError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return {}

    def sync_wiring(self, node_name: str) -> None:
        topology = self._topology_of(node_name)
        try:
            self.apply(topology)
        except (ClabError, HTTPException) as e:
            logger.warning(f"[ContainerlabBackend] could not converge lab for '{node_name}': {e}")

    def network_members(self, network_name: str) -> list[str]:
        members = [
            d["name"]
            for d in self.db.list_daemons()
            if d.get("desired_state") != "absent"
            and any(m["name"] == network_name for m in self.db.get_daemon_networks(d["name"]))
        ]
        members += [
            h["name"]
            for h in self.db.list_hosts()
            if h.get("desired_state") != "absent"
            and any(m["name"] == network_name for m in self.db.get_host_networks(h["name"]))
        ]
        return sorted(members)

    def data_networks(self, container_name: str) -> list[dict[str, Any]]:
        topology = self._topology_of(container_name)
        try:
            container = self.client.containers.get(container_name)
        except docker.errors.NotFound:
            return []
        networks: list[dict[str, Any]] = []
        for allocation in self.db.clab.list_for_node(topology, container_name):
            if allocation["via"] != "clab" or self._membership(container_name, allocation["network_name"]) is None:
                continue
            ips: list[str] = []
            if container.status == "running":
                result = container.exec_run(["ip", "-o", "-4", "addr", "show", "dev", allocation["ifname"]])
                if result.exit_code == 0:
                    ips = [line.split()[3] for line in _text(result.output).splitlines() if "inet " in line]
            networks.append({"name": allocation["network_name"], "ips": ips, "ifname": allocation["ifname"]})
        return networks

    # ------------------------------------------------------------------------------------------------------------
    # Taps: sidecar nodes that share the target's network namespace (verified: recreated with their target)
    # ------------------------------------------------------------------------------------------------------------

    def create_tap(self, tap: dict[str, Any]) -> dict[str, Any] | None:
        topology = tap.get("topology_name") or self._topology_of(tap["container_name"])
        name = f"tap-{tap['container_name']}-{tap['network_name']}"
        self.db.create_topology_tap(
            name,
            topology,
            tap["container_name"],
            tap["network_name"],
            tap["collector_ip"],
            tap.get("collector_port", 2055),
            tap.get("netflow_version", 5),
        )
        try:
            self.apply(topology)
        except ClabError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return {"status": "success", "message": f"Tap '{name}' created", "tap_name": name}

    def _is_lab_tap(self, topology: str, container_name: str, network_name: str) -> bool:
        """A tap on a network the lab wired is a sidecar node; others (the management network) are Docker-run."""
        allocation = self.db.clab.get(topology, container_name, network_name)
        return allocation is not None and allocation["via"] == "clab"

    def delete_tap(self, container_name: str, network_name: str) -> dict[str, Any] | None:
        topology = self._topology_of(container_name)
        if not self._is_lab_tap(topology, container_name, network_name):
            return None
        self.db.delete_topology_tap(topology, container_name, network_name)
        try:
            self.apply(topology)
        except ClabError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return {"status": "success", "message": f"Tap 'tap-{container_name}-{network_name}' deleted"}

    def set_tap_active(self, container_name: str, network_name: str, active: bool) -> dict[str, Any] | None:
        topology = self._topology_of(container_name)
        if not self._is_lab_tap(topology, container_name, network_name):
            return None
        if self.db.get_topology_tap(topology, container_name, network_name) is None:
            return None
        self.db.update_topology_tap_status(topology, container_name, network_name, "active" if active else "stopped")
        try:
            self.apply(topology)
        except ClabError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        verb = "started" if active else "stopped"
        return {"status": "success", "message": f"Tap 'tap-{container_name}-{network_name}' {verb}"}

    # ------------------------------------------------------------------------------------------------------------
    # Health: boot and every 30 s
    # ------------------------------------------------------------------------------------------------------------

    def reconcile_active(self) -> None:
        """Converge the active topology's lab: restart what died, re-add lost links, reattach Docker networks.

        A node the reconcile had to re-create (or re-link) comes back without its in-container configuration, and
        its daemon restores peers from the database without the address it peers over, so `on_recovered` is told
        which nodes and applies the configuration again (reset_networking, IPsec)."""
        active = self.db.get_active_topology()
        if not active:
            return
        try:
            result = self.apply(active["name"])
        except (ClabError, HTTPException) as e:
            logger.warning(f"[ContainerlabBackend] Reconcile of '{active['name']}' failed: {e}")
            return
        if result.skipped:
            return
        logger.info(f"[ContainerlabBackend] Reconciled '{active['name']}' (drift: {result.drift})")
        recovered = sorted({problem.partition(":")[0] for problem in result.drift})
        if recovered and self.on_recovered is not None:
            try:
                self.on_recovered(active["name"], recovered)
            except Exception as e:
                logger.warning(f"[ContainerlabBackend] Could not restore the configuration of {recovered}: {e}")
