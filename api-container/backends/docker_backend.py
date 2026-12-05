"""
Docker topology backend: today's behaviour, moved out of TopologyManager unchanged.

Containers and networks are created, removed and stopped directly through the Docker SDK. The managers' per-node
code (create, start, stop, connect, disconnect) is the Docker implementation of those operations, so the per-node
hooks here return None, which tells the manager to use that code.
"""

import logging
import os
from collections.abc import Callable
from typing import Any

import docker
from docker import DockerClient

from ..core.database import Database
from ..managers.base import unless_stopped
from .base import NodeKind

logger = logging.getLogger("container-api")


class DockerBackend:
    """Creates and wires lab nodes with the Docker SDK."""

    name = "docker"

    def __init__(self, client: DockerClient, db: Database, next_port: Callable[..., int]) -> None:
        self.client = client
        self.db = db
        self.get_next_available_port = next_port

    def info(self) -> dict[str, Any]:
        return {"backend": self.name}

    # -- topology level -------------------------------------------------------------------------------------------

    def materialize(self, topology_name: str, results: dict[str, Any], *, force_recreate: bool = False) -> None:
        """Standup steps 1 to 4: networks, daemons, extra networks and hosts, started and attached.

        Every node is removed and recreated whatever force_recreate says."""
        # Step 1: Create all networks for this topology
        networks = self.db.list_networks(topology_name=topology_name)
        for network in networks:
            try:
                # Check if network already exists
                try:
                    self.client.networks.get(network["name"])
                    logger.info(f"Network '{network['name']}' already exists, skipping")
                    continue
                except docker.errors.NotFound:
                    pass

                # Create network
                ipam_pool = docker.types.IPAMPool(subnet=network["subnet"], gateway=network["gateway"])
                ipam_config = docker.types.IPAMConfig(pool_configs=[ipam_pool])

                driver = network.get("driver", "bridge")
                driver_opts = {}

                # For macvlan/ipvlan networks, set the parent interface
                parent_interface = network.get("parent_interface")
                if driver in ["macvlan", "ipvlan"] and parent_interface:
                    driver_opts["parent"] = parent_interface
                    logger.info(
                        f"Creating {driver} network '{network['name']}' with parent interface '{parent_interface}'"
                    )

                self.client.networks.create(
                    name=network["name"],
                    driver=driver,
                    ipam=ipam_config,
                    check_duplicate=True,
                    options=driver_opts if driver_opts else None,
                )
                results["networks_created"].append(network["name"])
                logger.info(f"Created network: {network['name']} (driver={driver})")
            except Exception as e:
                logger.error(f"Failed to create network '{network['name']}': {e}")
                results["errors"].append({"type": "network", "name": network["name"], "error": str(e)})

        # Step 2: Create all daemons for this topology
        daemons = self.db.list_daemons(topology_name=topology_name)
        for daemon in daemons:
            try:
                # Check if daemon already exists
                try:
                    existing_daemon = self.client.containers.get(daemon["name"])
                    # For idempotence: always remove and recreate to ensure clean state
                    logger.info(
                        f"Daemon '{daemon['name']}' exists (status: '{existing_daemon.status}'), removing and "
                        f"recreating for idempotence"
                    )
                    try:
                        existing_daemon.remove(force=True)
                    except Exception as e:
                        logger.warning(f"Failed to remove daemon '{daemon['name']}': {e}")
                except docker.errors.NotFound:
                    pass

                # Determine image name
                image_map = {"gobgp": "gobgp-unified", "frr": "frr-unified", "exabgp": "exabgp-unified"}
                image = image_map.get(daemon["daemon_type"], "gobgp-unified")

                # Create container
                container = self.client.containers.create(
                    image=image,
                    name=daemon["name"],
                    hostname=daemon["name"],
                    detach=True,
                    environment={
                        "LOCAL_ASN": str(daemon["asn"]),
                        "LOCAL_ROUTER_ID": daemon["router_id"],
                        "NETFLOW_COLLECTOR": os.getenv("NETFLOW_COLLECTOR", ""),
                    },
                    labels={
                        "netstream.type": "daemon",
                        "netstream.daemon_type": daemon["daemon_type"],
                        "netstream.asn": str(daemon["asn"]),
                        "netstream.router_id": daemon["router_id"],
                        "netstream.ip_address": daemon["ip_address"],
                    },
                    ports={"5000/tcp": daemon["api_port"]},
                    privileged=True,
                    cap_add=["NET_ADMIN", "SYS_ADMIN", "NET_RAW"],
                    sysctls={"net.ipv4.ip_forward": "1", "net.ipv4.conf.all.forwarding": "1"},
                    restart_policy=unless_stopped(),
                )

                # Connect to primary network
                try:
                    network_obj = self.client.networks.get("netstream_lab_builder_network")
                    network_obj.connect(container, ipv4_address=daemon["ip_address"])
                except Exception as e:
                    container.remove(force=True)
                    raise Exception(f"Failed to connect to primary network: {str(e)}") from e

                # Start container
                container.start()
                results["daemons_created"].append(daemon["name"])
                self.db.set_daemon_desired_state(daemon["name"], "present")
                logger.info(f"Created daemon: {daemon['name']}")

            except Exception as e:
                logger.error(f"Failed to create daemon '{daemon['name']}': {e}")
                results["errors"].append({"type": "daemon", "name": daemon["name"], "error": str(e)})

        # Step 3: Connect daemons to additional networks
        for daemon in daemons:
            try:
                daemon_networks = self.db.get_daemon_networks(daemon["name"])
                for dn in daemon_networks:
                    try:
                        # Skip primary network (already connected)
                        if dn["name"] == "netstream_lab_builder_network":
                            continue

                        container = self.client.containers.get(daemon["name"])
                        network_obj = self.client.networks.get(dn["name"])

                        # Check if already connected
                        container.reload()
                        current_networks = container.attrs.get("NetworkSettings", {}).get("Networks", {})
                        if dn["name"] in current_networks:
                            continue

                        # Connect to network
                        if dn.get("ipv4_address"):
                            network_obj.connect(container, ipv4_address=dn["ipv4_address"])
                        else:
                            network_obj.connect(container)

                        results["daemon_networks_connected"].append({"daemon": daemon["name"], "network": dn["name"]})
                        logger.info(f"Connected daemon '{daemon['name']}' to network '{dn['name']}'")
                    except Exception as e:
                        logger.error(f"Failed to connect daemon '{daemon['name']}' to network '{dn['name']}': {e}")
                        results["errors"].append(
                            {
                                "type": "daemon_network",
                                "daemon": daemon["name"],
                                "network": dn["name"],
                                "error": str(e),
                            }
                        )
            except Exception as e:
                logger.debug(f"Could not get networks for daemon '{daemon['name']}': {e}")

        # Step 4: Create all hosts for this topology
        hosts = self.db.list_hosts(topology_name=topology_name)
        for host in hosts:
            try:
                # Check if host already exists
                try:
                    existing_host = self.client.containers.get(host["name"])
                    # For idempotence: always remove and recreate to ensure clean state
                    logger.info(
                        f"Host '{host['name']}' exists (status: '{existing_host.status}'), removing and recreating "
                        f"for idempotence"
                    )
                    try:
                        existing_host.remove(force=True)
                    except Exception as e:
                        logger.warning(f"Failed to remove host '{host['name']}': {e}")
                except docker.errors.NotFound:
                    pass

                # Auto-assign API port
                api_port = self.get_next_available_port(start_port=8000, end_port=9000)

                # Simple container creation - network config handled by reset_networking
                loopback_network = host.get("loopback_network", "24")

                # Create container (no custom command - use image entrypoint)
                container = self.client.containers.create(
                    image="host-netknight",
                    name=host["name"],
                    hostname=host["name"],
                    detach=True,
                    privileged=True,
                    cap_add=["NET_ADMIN", "SYS_ADMIN", "NET_RAW"],
                    labels={
                        "netstream.type": "host",
                        "netstream.gateway_daemon": host["gateway_daemon"],
                        "netstream.gateway_ip": host["gateway_ip"],
                        "netstream.loopback_ip": host["loopback_ip"],
                        "netstream.loopback_network": loopback_network,
                        "netstream.container_ip": host.get("container_ip", ""),
                        "netstream.api_port": str(api_port),
                    },
                    ports={"8000/tcp": api_port},
                    restart_policy=unless_stopped(),
                )

                # Connect to main network
                try:
                    network_obj = self.client.networks.get("netstream_lab_builder_network")
                    if host.get("container_ip"):
                        network_obj.connect(container, ipv4_address=host["container_ip"])
                    else:
                        network_obj.connect(container)
                except Exception as e:
                    container.remove(force=True)
                    raise Exception(f"Failed to connect to main network: {str(e)}") from e

                # Connect to gateway network (the network where the gateway IP resides)
                try:
                    gateway_ip = host["gateway_ip"]
                    # Find which network contains this gateway IP by checking daemon_networks
                    gateway_daemon = host["gateway_daemon"]
                    daemon_nets = self.db.get_daemon_networks(gateway_daemon)

                    for dn in daemon_nets:
                        # Check if gateway IP is in this network's subnet
                        if dn.get("ipv4_address") == gateway_ip:
                            # This is the gateway network, connect host to it
                            gateway_network_obj = self.client.networks.get(dn["name"])
                            gateway_network_obj.connect(container)  # Let Docker assign IP from the subnet
                            logger.info(f"Connected host '{host['name']}' to gateway network '{dn['name']}'")
                            break
                except Exception as e:
                    logger.warning(f"Failed to connect host '{host['name']}' to gateway network: {e}")
                    # Don't fail the whole creation, but log it

                # Start container
                container.start()
                results["hosts_created"].append(host["name"])
                self.db.set_host_desired_state(host["name"], "present")
                logger.info(f"Created host: {host['name']}")

            except Exception as e:
                logger.error(f"Failed to create host '{host['name']}': {e}")
                results["errors"].append({"type": "host", "name": host["name"], "error": str(e)})

    def ensure_started(self, topology_name: str) -> None:
        """Standup step 5: every daemon of the topology is running."""
        daemons = self.db.list_daemons(topology_name=topology_name)
        # Step 5: Start all daemons (they need to be running before configuring BGP)
        for daemon in daemons:
            try:
                container = self.client.containers.get(daemon["name"])
                # Check if it's running
                container.reload()
                if container.status != "running":
                    container.start()
                    logger.info(f"Started daemon: {daemon['name']}")

                # Wait a moment for daemon API to be ready
                import time

                time.sleep(2)
            except Exception as e:
                logger.warning(f"Failed to ensure daemon '{daemon['name']}' is running: {e}")

    def teardown(self, topology_name: str, results: dict[str, Any]) -> None:
        """Remove the topology's host and daemon containers and its networks; the definition stays in the database."""
        # Step 1: Remove all hosts in this topology
        hosts = self.db.list_hosts(topology_name=topology_name)
        for host in hosts:
            try:
                # Check if container exists in Docker
                try:
                    container = self.client.containers.get(host["name"])
                    # Stop and remove container
                    if container.status in ["running", "restarting"]:
                        container.kill()
                    container.remove(force=True)
                    results["hosts_removed"].append(host["name"])
                    logger.info(f"Removed host container: {host['name']}")
                except docker.errors.NotFound:
                    logger.info(f"Host container '{host['name']}' not found in Docker, nothing to remove")
                    results["hosts_removed"].append(host["name"])

                # Keep the definition, mark it as having no container
                self.db.set_host_desired_state(host["name"], "absent")
            except Exception as e:
                logger.error(f"Failed to remove host '{host['name']}': {e}")
                results["errors"].append({"type": "host", "name": host["name"], "error": str(e)})

        # Step 2: Remove all daemons in this topology
        daemons = self.db.list_daemons(topology_name=topology_name)
        for daemon in daemons:
            try:
                # Check if container exists in Docker
                try:
                    container = self.client.containers.get(daemon["name"])
                    # Stop and remove container
                    if container.status in ["running", "restarting"]:
                        container.stop(timeout=10)
                    container.remove(force=True)
                    results["daemons_removed"].append(daemon["name"])
                    logger.info(f"Removed daemon container: {daemon['name']}")
                except docker.errors.NotFound:
                    logger.info(f"Daemon container '{daemon['name']}' not found in Docker, nothing to remove")
                    results["daemons_removed"].append(daemon["name"])

                # Keep the definition, mark it as having no container
                self.db.set_daemon_desired_state(daemon["name"], "absent")
            except Exception as e:
                logger.error(f"Failed to remove daemon '{daemon['name']}': {e}")
                results["errors"].append({"type": "daemon", "name": daemon["name"], "error": str(e)})

        # Step 3: Remove all networks in this topology, except the management network: it is the compose network the
        # manager, monitoring and UI are attached to, and removing it would disconnect them
        management_network = (self.db.get_topology(topology_name) or {}).get(
            "management_network"
        ) or "netstream_lab_builder_network"
        networks = [n for n in self.db.list_networks(topology_name=topology_name) if n["name"] != management_network]
        for network in networks:
            try:
                # Check if network exists in Docker
                try:
                    network_obj = self.client.networks.get(network["name"])
                    # Check if network has any remaining containers
                    network_obj.reload()
                    containers = network_obj.attrs.get("Containers", {})
                    if containers:
                        logger.warning(
                            f"Network '{network['name']}' still has {len(containers)} containers attached, "
                            f"forcing disconnect"
                        )
                        for container_id in containers.keys():
                            try:
                                container = self.client.containers.get(container_id)
                                network_obj.disconnect(container, force=True)
                            except Exception as e:
                                logger.debug(f"Failed to disconnect container from network: {e}")

                    # Remove network
                    network_obj.remove()
                    results["networks_removed"].append(network["name"])
                    logger.info(f"Removed network: {network['name']}")
                except docker.errors.NotFound:
                    logger.info(f"Network '{network['name']}' not found in Docker, nothing to remove")
                    results["networks_removed"].append(network["name"])

                # The network definition stays in the database
            except Exception as e:
                logger.error(f"Failed to remove network '{network['name']}': {e}")
                results["errors"].append({"type": "network", "name": network["name"], "error": str(e)})

    def pause(self, topology_name: str, results: dict[str, Any]) -> None:
        """Stop the topology's containers; they and their definitions stay."""
        # Step 1: Stop all hosts in this topology
        hosts = self.db.list_hosts(topology_name=topology_name)
        for host in hosts:
            try:
                try:
                    container = self.client.containers.get(host["name"])
                    if container.status in ["running", "restarting"]:
                        container.stop(timeout=10)
                        results["hosts_stopped"].append(host["name"])
                        logger.info(f"Stopped host container: {host['name']}")
                    else:
                        logger.info(f"Host container '{host['name']}' already stopped (status: {container.status})")
                except docker.errors.NotFound:
                    logger.info(f"Host container '{host['name']}' not found in Docker")
            except Exception as e:
                logger.error(f"Failed to stop host '{host['name']}': {e}")
                results["errors"].append({"type": "host", "name": host["name"], "error": str(e)})

        # Step 2: Stop all daemons in this topology
        daemons = self.db.list_daemons(topology_name=topology_name)
        for daemon in daemons:
            try:
                try:
                    container = self.client.containers.get(daemon["name"])
                    if container.status in ["running", "restarting"]:
                        container.stop(timeout=10)
                        results["daemons_stopped"].append(daemon["name"])
                        logger.info(f"Stopped daemon container: {daemon['name']}")
                    else:
                        logger.info(f"Daemon container '{daemon['name']}' already stopped (status: {container.status})")
                except docker.errors.NotFound:
                    logger.info(f"Daemon container '{daemon['name']}' not found in Docker")
            except Exception as e:
                logger.error(f"Failed to stop daemon '{daemon['name']}': {e}")
                results["errors"].append({"type": "daemon", "name": daemon["name"], "error": str(e)})

    def purge(self, topology_name: str) -> None:
        """Nothing outside the database: teardown removed the containers and networks."""
        return None

    # -- per-node hooks: None / False means "use the manager's Docker code" ---------------------------------------

    owns_wiring = False

    def network_options(self, name: str, driver: str) -> dict[str, str] | None:
        return None

    def create_node(self, kind: NodeKind, spec: dict[str, Any]) -> dict[str, Any] | None:
        return None

    def ensure_node(self, kind: NodeKind, name: str) -> bool:
        return False

    def remove_node(self, kind: NodeKind, name: str, *, delete_definition: bool) -> bool:
        return False

    def attach(self, container_name: str, network_name: str, ipv4_address: str | None) -> dict[str, Any] | None:
        return None

    def detach(self, container_name: str, network_name: str) -> dict[str, Any] | None:
        return None

    def sync_wiring(self, node_name: str) -> None:
        return None

    def network_members(self, network_name: str) -> list[str]:
        return []

    def data_networks(self, container_name: str) -> list[dict[str, Any]]:
        return []

    def create_tap(self, tap: dict[str, Any]) -> dict[str, Any] | None:
        return None

    def delete_tap(self, container_name: str, network_name: str) -> dict[str, Any] | None:
        return None

    def set_tap_active(self, container_name: str, network_name: str, active: bool) -> dict[str, Any] | None:
        return None

    def reconcile_active(self) -> None:
        return None  # Docker restarts containers and re-attaches their networks itself (restart: unless-stopped)
