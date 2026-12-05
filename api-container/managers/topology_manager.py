"""
Topology Manager - Manages topology lifecycle operations
"""

import logging
from typing import TYPE_CHECKING, Any

from docker import DockerClient
from fastapi import HTTPException

from ..backends import DockerBackend, TopologyBackend
from ..core.database import Database
from .base import BaseManager

if TYPE_CHECKING:
    from ..managers.daemon_manager import DaemonManager
    from ..managers.host_manager import HostManager
    from ..managers.ipsec_manager import IPsecManager

logger = logging.getLogger("container-api")

# Ports blocked by browsers for security reasons
BROWSER_BLOCKED_PORTS = {
    6000,  # X11 forwarding
    6665,
    6666,
    6667,
    6668,
    6669,  # IRC
}


class TopologyManager(BaseManager):
    """Manages topology standup, teardown, and details"""

    def __init__(
        self,
        client: DockerClient | None = None,
        db: Database | None = None,
        daemon_manager: "DaemonManager | None" = None,
        host_manager: "HostManager | None" = None,
        ipsec_manager: "IPsecManager | None" = None,
        backend: "TopologyBackend | None" = None,
    ) -> None:
        """
        Initialize TopologyManager with Docker client, database, and other managers.
        """
        super().__init__(client, db)
        self.daemon_manager = daemon_manager
        self.host_manager = host_manager
        self.ipsec_manager = ipsec_manager
        self.backend: TopologyBackend = backend or DockerBackend(self.client, self.db, self.get_next_available_port)

    def _require_host_manager(self) -> "HostManager":
        if self.host_manager is None:
            raise RuntimeError("TopologyManager was created without a host_manager")
        return self.host_manager

    def _require_daemon_manager(self) -> "DaemonManager":
        if self.daemon_manager is None:
            raise RuntimeError("TopologyManager was created without a daemon_manager")
        return self.daemon_manager

    # ============================================================================
    # Topology Management Methods
    # ============================================================================

    def teardown_topology(self, topology_name: str) -> dict[str, Any]:
        """
        Teardown a topology by stopping and removing all its containers and networks.
        The definition stays in the database (daemons and hosts are marked desired_state 'absent'), so the topology
        can be stood up again; deleting a topology is DELETE /topologies/{name}.
        Returns a summary of what was torn down.
        """
        logger.info(f"[TopologyManager] Tearing down topology '{topology_name}'...")

        results: dict[str, Any] = {"hosts_removed": [], "daemons_removed": [], "networks_removed": [], "errors": []}

        try:
            self.backend.teardown(topology_name, results)

            logger.info(
                f"[TopologyManager] Teardown complete for '{topology_name}': "
                f"{len(results['hosts_removed'])} hosts, {len(results['daemons_removed'])} daemons, "
                f"{len(results['networks_removed'])} networks removed, {len(results['errors'])} errors"
            )

            return results

        except Exception as e:
            logger.error(f"[TopologyManager] Topology teardown failed: {e}")
            raise HTTPException(status_code=500, detail=f"Topology teardown failed: {str(e)}") from e

    def delete_topology(self, topology_name: str) -> dict[str, Any]:
        """
        Delete a topology: tear its lab down first (nodes, networks, and with containerlab the lab and its
        directory), then delete its rows. When the lab cannot be removed the rows stay, so the delete can be
        repeated; deleting only the rows would leave running containers the manager no longer knows about.
        """
        if self.db.get_topology(topology_name) is not None:
            results = self.teardown_topology(topology_name)
            if results["errors"]:
                raise HTTPException(
                    status_code=502,
                    detail=f"Topology '{topology_name}' was not deleted; its lab could not be removed: "
                    f"{results['errors']}",
                )
            self.backend.purge(topology_name)
        self.db.delete_topology(topology_name)
        return {"message": f"Topology '{topology_name}' deleted"}

    def stop_topology(self, topology_name: str) -> dict[str, Any]:
        """
        Stop a topology by stopping all its containers but leaving them in the topology definition.
        Unlike teardown, this does NOT remove containers from Docker or delete from database.
        Returns a summary of what was stopped.
        """
        logger.info(f"[TopologyManager] Stopping topology '{topology_name}'...")

        results: dict[str, Any] = {"hosts_stopped": [], "daemons_stopped": [], "errors": []}

        try:
            self.backend.pause(topology_name, results)

            logger.info(
                f"[TopologyManager] Stop complete for '{topology_name}': "
                f"{len(results['hosts_stopped'])} hosts, {len(results['daemons_stopped'])} daemons stopped, "
                f"{len(results['errors'])} errors"
            )

            return results

        except Exception as e:
            logger.error(f"[TopologyManager] Topology stop failed: {e}")
            raise HTTPException(status_code=500, detail=f"Topology stop failed: {str(e)}") from e

    def standup_topology(self, topology_name: str, force_recreate: bool = False) -> dict[str, Any]:
        """
        Standup a topology by creating all its networks, daemons, and hosts from database.
        Returns a summary of what was created.
        """
        logger.info(f"[TopologyManager] Standing up topology '{topology_name}'...")

        results: dict[str, Any] = {
            "networks_created": [],
            "daemons_created": [],
            "hosts_created": [],
            "daemon_networks_connected": [],
            "bgp_peers_configured": [],
            "routes_advertised": [],
            "ipsec_links_restored": [],
            "errors": [],
        }

        try:
            self.backend.materialize(topology_name, results, force_recreate=force_recreate)
            hosts = self.db.list_hosts(topology_name=topology_name)

            # Step 4.5: Call reset_networking on all hosts to ensure full network config
            # This connects to mgmt_network and configures networking per topology spec
            for host in hosts:
                try:
                    self._require_host_manager().reset_networking(host["name"])
                    logger.info(f"Reset networking for host: {host['name']}")
                except Exception as e:
                    logger.warning(f"Failed to reset networking for host '{host['name']}': {e}")
                    results["errors"].append({"type": "host_reset_networking", "host": host["name"], "error": str(e)})

            self.backend.ensure_started(topology_name)

            self.configure_topology(topology_name, results)

            logger.info(
                f"[TopologyManager] Standup complete for '{topology_name}': "
                f"{len(results['networks_created'])} networks, {len(results['daemons_created'])} daemons, "
                f"{len(results['hosts_created'])} hosts created, {len(results['bgp_peers_configured'])} BGP peers "
                f"configured, "
                f"{len(results['routes_advertised'])} routes advertised, "
                f"{len(results['ipsec_links_restored'])} IPsec links restored, "
                f"{len(results['errors'])} errors"
            )

            return results

        except Exception as e:
            logger.error(f"[TopologyManager] Topology standup failed: {e}")
            raise HTTPException(status_code=500, detail=f"Topology standup failed: {str(e)}") from e

    def configure_topology(self, topology_name: str, results: dict[str, Any]) -> None:
        """
        Standup steps 5.5 to 9: reset networking on the daemons, then BGP peers, route advertisements, host network
        advertisements and IPsec links. Shared by every backend and run after the nodes exist and are wired.
        """
        daemons = self.db.list_daemons(topology_name=topology_name)
        # Step 5.5: Call reset_networking on all daemons to ensure full network config
        # This connects to mgmt_network and configures all networking per topology spec
        for daemon in daemons:
            try:
                self._require_daemon_manager().reset_networking(daemon["name"])
                logger.info(f"Reset networking for daemon: {daemon['name']}")
            except Exception as e:
                logger.warning(f"Failed to reset networking for daemon '{daemon['name']}': {e}")
                results["errors"].append({"type": "daemon_reset_networking", "daemon": daemon["name"], "error": str(e)})

        # Step 6: Configure BGP peers on running daemons via unified daemon API
        import requests

        for daemon in daemons:
            try:
                peers = self.db.get_daemon_peers(daemon["name"])
                for peer in peers:
                    if self.db.resolve_peer_local(daemon["name"], peer["peer_ip"])[1] is not None:
                        continue  # a BGP session owns this peer: step 5.5 (reset_networking) configured it
                    try:
                        # Deploy peer via daemon's unified API
                        api_url = f"http://{daemon['name']}:5000/neighbor/{peer['peer_ip']}"
                        # Rows the daemons saved themselves carry no ASN or address: take them from the daemon and
                        # the session (the same values reset_networking sends)
                        row_asn, row_ip = self.db.resolve_peer_local(daemon["name"], peer["peer_ip"])
                        payload: dict[str, Any] = {
                            "remote_asn": peer["peer_asn"],
                            "local_asn": peer.get("local_asn") or row_asn or daemon["asn"],
                        }
                        local_address = peer.get("local_ip") or row_ip
                        if local_address:
                            payload["local_address"] = local_address

                        response = requests.post(api_url, json=payload, timeout=10)

                        if response.status_code in [200, 201, 409]:
                            # Success or already exists
                            results["bgp_peers_configured"].append(
                                {"daemon": daemon["name"], "peer_ip": peer["peer_ip"], "peer_asn": peer["peer_asn"]}
                            )
                            logger.info(
                                f"BGP peer {peer['peer_ip']} (AS{peer['peer_asn']}) deployed on {daemon['name']}"
                            )
                        else:
                            error_msg = f"HTTP {response.status_code}: {response.text}"
                            logger.error(
                                f"Failed to deploy BGP peer {peer['peer_ip']} on {daemon['name']}: {error_msg}"
                            )
                            results["errors"].append(
                                {
                                    "type": "bgp_peer",
                                    "daemon": daemon["name"],
                                    "peer_ip": peer["peer_ip"],
                                    "error": error_msg,
                                }
                            )
                    except requests.exceptions.RequestException as e:
                        logger.error(f"Failed to deploy BGP peer {peer['peer_ip']} on {daemon['name']}: {e}")
                        results["errors"].append(
                            {
                                "type": "bgp_peer",
                                "daemon": daemon["name"],
                                "peer_ip": peer["peer_ip"],
                                "error": str(e),
                            }
                        )
            except Exception as e:
                logger.debug(f"Could not get peers for daemon '{daemon['name']}': {e}")

        # Step 7: Deploy route advertisements to running daemons via unified daemon API
        from ..repositories.topology_config_repository import TopologyConfigRepository

        with TopologyConfigRepository(self.db.db_path) as config_repo:
            route_advertisements = config_repo.get_route_advertisements(topology_name)

        for ad in route_advertisements:
            try:
                daemon_name = ad["target_daemon"]
                prefix = ad["prefix"]
                cidr = ad["cidr"]
                route = f"{prefix}/{cidr}"

                # Deploy route via daemon's unified API
                api_url = f"http://{daemon_name}:5000/route/{route}"
                payload = {}

                # Add optional attributes
                if ad.get("next_hop"):
                    payload["next_hop"] = ad["next_hop"]
                if ad.get("communities"):
                    payload["communities"] = ad["communities"]
                if ad.get("med") is not None:
                    payload["med"] = ad["med"]
                if ad.get("as_path"):
                    payload["as_path"] = ad["as_path"]

                response = requests.post(api_url, json=payload, timeout=10)

                if response.status_code in [200, 201, 409]:
                    # Success or already exists
                    results["routes_advertised"].append({"daemon": daemon_name, "route": route})
                    logger.info(f"Route {route} advertised on {daemon_name}")
                else:
                    error_msg = f"HTTP {response.status_code}: {response.text}"
                    logger.error(f"Failed to advertise route {route} on {daemon_name}: {error_msg}")
                    results["errors"].append(
                        {"type": "route_advertisement", "daemon": daemon_name, "route": route, "error": error_msg}
                    )
            except requests.exceptions.RequestException as e:
                logger.error(f"Failed to advertise route {route} on {daemon_name}: {e}")
                results["errors"].append(
                    {"type": "route_advertisement", "daemon": daemon_name, "route": route, "error": str(e)}
                )
            except Exception as e:
                logger.error(f"Error processing route advertisement: {e}")
                results["errors"].append({"type": "route_advertisement", "error": str(e)})

        # Step 8: Auto-advertise host network prefixes from their gateway daemons
        # This ensures that networks where hosts are connected get advertised via BGP
        hosts = self.db.list_hosts(topology_name=topology_name)
        for host in hosts:
            try:
                gateway_daemon = host["gateway_daemon"]

                # Get the host's connected networks (from host_networks table)
                host_networks = self.db.get_host_networks(host["name"])

                for hn in host_networks:
                    network_name = hn["name"]
                    # Get the network's subnet
                    host_network_info = self.db.get_network(network_name)
                    if not host_network_info or not host_network_info.get("subnet"):
                        continue

                    subnet = host_network_info["subnet"]  # e.g., "10.0.1.0/24"
                    prefix, cidr = subnet.split("/")
                    route = subnet

                    # Advertise this network from the gateway daemon
                    api_url = f"http://{gateway_daemon}:5000/route/{route}"

                    try:
                        response = requests.post(api_url, json={}, timeout=10)

                        if response.status_code in [200, 201, 409]:
                            results["routes_advertised"].append(
                                {
                                    "daemon": gateway_daemon,
                                    "route": route,
                                    "auto": True,
                                    "reason": f"host_network:{host['name']}",
                                }
                            )
                            logger.info(
                                f"Auto-advertised host network {route} from {gateway_daemon} for host {host['name']}"
                            )
                        else:
                            logger.warning(
                                f"Failed to auto-advertise {route} from {gateway_daemon}: HTTP {response.status_code}"
                            )
                    except requests.exceptions.RequestException as e:
                        logger.warning(f"Failed to auto-advertise {route} from {gateway_daemon}: {e}")

            except Exception as e:
                logger.warning(f"Error auto-advertising networks for host '{host['name']}': {e}")

        # Step 9: Restore IPsec VPN links between daemons
        self.restore_ipsec_links(topology_name, results)

    def restore_ipsec_links(
        self, topology_name: str, results: dict[str, Any], only_nodes: set[str] | None = None
    ) -> None:
        """Apply the topology's IPsec links in the nodes (step 9). With only_nodes, just the links that end on one of
        them: the reconcile re-creates a node without its tunnels."""
        if self.ipsec_manager:
            ipsec_links = self.db.list_ipsec_links(topology_name=topology_name)
            for link in ipsec_links:
                if only_nodes is not None and not ({link["container1"], link["container2"]} & only_nodes):
                    continue
                try:
                    container1 = link["container1"]
                    container2 = link["container2"]
                    network = link["network"]
                    tunnel_ip1 = link["tunnel_ip1"]
                    tunnel_ip2 = link["tunnel_ip2"]
                    tunnel_network = link.get("tunnel_network", "30")
                    psk = link.get("psk")
                    ike_version = link.get("ike_version", 2)

                    # Get container IPs on the shared network
                    container1_ip = None
                    container2_ip = None

                    daemon1_networks = self.db.get_daemon_networks(container1)
                    daemon2_networks = self.db.get_daemon_networks(container2)

                    for net in daemon1_networks:
                        if net.get("name") == network or net.get("network_name") == network:
                            container1_ip = net["ipv4_address"]
                            break

                    for net in daemon2_networks:
                        if net.get("name") == network or net.get("network_name") == network:
                            container2_ip = net["ipv4_address"]
                            break

                    if not container1_ip or not container2_ip:
                        raise Exception(f"Could not find IPs for containers on network '{network}'")

                    self.ipsec_manager.apply_link(
                        container1=container1,
                        container2=container2,
                        container1_ip=container1_ip,
                        container2_ip=container2_ip,
                        tunnel_ip1=tunnel_ip1,
                        tunnel_ip2=tunnel_ip2,
                        tunnel_network=tunnel_network,
                        psk=psk,
                        ike_version=ike_version,
                        ike_cipher=link.get("ike_cipher") or "aes256-sha256-modp2048",
                        esp_cipher=link.get("esp_cipher") or "aes256-sha256",
                        topology_name=topology_name,
                    )

                    results["ipsec_links_restored"].append(
                        {
                            "container1": container1,
                            "container2": container2,
                            "tunnel_ip1": tunnel_ip1,
                            "tunnel_ip2": tunnel_ip2,
                        }
                    )
                    logger.info(f"Restored IPsec VPN link between {container1} and {container2}")

                except Exception as e:
                    logger.error(
                        f"Failed to restore IPsec link between {link.get('container1')} and "
                        f"{link.get('container2')}: {e}"
                    )
                    results["errors"].append(
                        {
                            "type": "ipsec_link",
                            "container1": link.get("container1"),
                            "container2": link.get("container2"),
                            "error": str(e),
                        }
                    )

    def get_topology_details(self, topology_name: str) -> dict[str, Any]:
        """
        Get comprehensive details about a specific topology including all its resources.
        This is used to preview a topology before activating it.
        """
        logger.info(f"[TopologyManager] Getting details for topology '{topology_name}'...")

        try:
            # Get topology info
            topology = self.db.get_topology(topology_name)
            if not topology:
                raise HTTPException(status_code=404, detail=f"Topology '{topology_name}' not found")

            # Get all networks in this topology
            networks = self.db.list_networks(topology_name=topology_name)

            # Get all daemons in this topology
            daemons_db = self.db.list_daemons(topology_name=topology_name)
            daemons = []
            for daemon in daemons_db:
                # Get networks for this daemon
                daemon_networks = self.db.get_daemon_networks(daemon["name"])

                # Build interface info from network associations
                interfaces = []
                for network in daemon_networks:
                    interfaces.append(
                        {
                            "name": network.get("interface_name", ""),  # Interface name like 'eth1', 'eth2'
                            "network": network["name"],
                            "ipv4": network.get("ipv4_address", ""),
                            "gateway": network.get("gateway", ""),
                            "mac": "",
                        }
                    )

                daemons.append(
                    {
                        "name": daemon["name"],
                        "type": daemon["daemon_type"],
                        "asn": daemon["asn"],
                        "router_id": daemon["router_id"],
                        "ip_address": daemon["ip_address"],
                        "networks": [n["name"] for n in daemon_networks],
                        "interfaces": interfaces,  # Add interfaces array
                        "map_x": daemon.get("map_x"),
                        "map_y": daemon.get("map_y"),
                        "color": daemon.get("color"),
                    }
                )

            # Get all hosts in this topology
            hosts_db = self.db.list_hosts(topology_name=topology_name)
            hosts = []
            for host in hosts_db:
                # Get networks for this host
                host_networks = self.db.get_host_networks(host["name"])

                # Build interface info from actual network associations
                interfaces = []
                for network in host_networks:
                    interfaces.append(
                        {
                            "name": network.get("interface_name", ""),  # Interface name like 'eth0', 'eth1'
                            "network": network["name"],
                            "ipv4": network.get("ipv4_address", ""),
                            "gateway": network.get("gateway", ""),
                            "mac": "",
                        }
                    )

                hosts.append(
                    {
                        "name": host["name"],
                        "gateway_daemon": host["gateway_daemon"],
                        "gateway_ip": host["gateway_ip"],
                        "loopback_ip": host["loopback_ip"],
                        "loopback_network": host.get("loopback_network", "24"),
                        "interfaces": interfaces,
                        "map_x": host.get("map_x"),
                        "map_y": host.get("map_y"),
                        "color": host.get("color"),
                    }
                )

            # Get BGP peers for daemons
            bgp_peers = []
            for daemon in daemons_db:
                peers = self.db.get_daemon_peers(daemon["name"])
                for peer in peers:
                    bgp_peers.append(
                        {
                            "local_daemon": daemon["name"],
                            "local_asn": peer.get("local_asn"),
                            "local_ip": peer.get("local_ip"),
                            "peer_ip": peer["peer_ip"],
                            "peer_asn": peer["peer_asn"],
                            "peer_router_id": peer.get("peer_router_id"),
                            "address_families": peer.get("address_families"),
                            "auth_key": peer.get("auth_key"),
                            "description": peer.get("description"),
                        }
                    )

            # Get external nodes (needed for BGP peer fetching)
            external_nodes_db = self.db.list_external_nodes(topology_name=topology_name)

            # Get BGP peers for external nodes
            for ext_node in external_nodes_db:
                peers = self.db.get_daemon_peers(ext_node["name"])
                for peer in peers:
                    bgp_peers.append(
                        {
                            "local_daemon": ext_node["name"],
                            "local_asn": peer.get("local_asn"),
                            "local_ip": peer.get("local_ip"),
                            "peer_ip": peer["peer_ip"],
                            "peer_asn": peer["peer_asn"],
                            "peer_router_id": peer.get("peer_router_id"),
                            "address_families": peer.get("address_families"),
                            "auth_key": peer.get("auth_key"),
                            "description": peer.get("description"),
                        }
                    )

            # Get BGP routes
            bgp_routes = []
            for daemon in daemons_db:
                routes = self.db.get_daemon_routes(daemon["name"])
                for route in routes:
                    bgp_routes.append(
                        {"local_daemon": daemon["name"], "prefix": route["prefix"], "next_hop": route.get("next_hop")}
                    )

            # Format external nodes for response (already fetched above for BGP peers)
            external_nodes = []
            for node in external_nodes_db:
                external_nodes.append(
                    {"name": node["name"], "x": node.get("map_x"), "y": node.get("map_y"), "color": node.get("color")}
                )

            # Get BGP sessions (new model)
            bgp_sessions = self.db.list_bgp_sessions(topology_name=topology_name)

            # Get GRE links (new model)
            gre_links = self.db.list_gre_links(topology_name=topology_name)

            # Get IPsec links
            ipsec_links = self.db.list_ipsec_links(topology_name=topology_name)

            # Get legacy GRE tunnels (for backward compatibility during migration)
            gre_tunnels = self.db.list_gre_tunnels(topology_name=topology_name)

            # Get topology taps
            taps = self.db.list_topology_taps(topology_name=topology_name)

            # Get triggers using the config repository
            from ..repositories.topology_config_repository import TopologyConfigRepository

            config_repo = TopologyConfigRepository(self.db.db_path)
            triggers = config_repo.get_triggers(topology_name)

            # Get unified nodes (new model - combines daemons, hosts, external nodes)
            nodes_db = self.db.list_nodes(topology_name=topology_name)
            nodes = []
            for node in nodes_db:
                # Get networks for this node
                node_networks = self.db.get_node_networks(node["name"], topology_name=topology_name)

                # Build interface info from network associations
                interfaces = []
                for network in node_networks:
                    interfaces.append(
                        {
                            "name": network.get("interface_name", ""),
                            "network": network["name"],
                            "ipv4": network.get("ipv4_address", ""),
                            "gateway": network.get("gateway", ""),
                            "mac": "",
                        }
                    )

                nodes.append(
                    {
                        "name": node["name"],
                        "node_type": node["node_type"],
                        "status": node.get("status"),
                        "map_x": node.get("map_x"),
                        "map_y": node.get("map_y"),
                        "color": node.get("color"),
                        # Daemon-specific fields
                        "daemon_type": node.get("daemon_type"),
                        "asn": node.get("asn"),
                        "router_id": node.get("router_id"),
                        "ip_address": node.get("ip_address"),
                        "api_port": node.get("api_port"),
                        "location": node.get("location"),
                        "docker_image": node.get("docker_image"),
                        # Host-specific fields
                        "gateway_node": node.get("gateway_node"),
                        "gateway_ip": node.get("gateway_ip"),
                        "container_ip": node.get("container_ip"),
                        "loopback_ip": node.get("loopback_ip"),
                        "loopback_network": node.get("loopback_network"),
                        # Networks/interfaces
                        "networks": [n["name"] for n in node_networks],
                        "interfaces": interfaces,
                    }
                )

            # Add external nodes to the unified nodes array
            for ext_node in external_nodes_db:
                nodes.append(
                    {
                        "name": ext_node["name"],
                        "node_type": "external",
                        "status": None,
                        "map_x": ext_node.get("map_x"),
                        "map_y": ext_node.get("map_y"),
                        "color": ext_node.get("color"),
                        "interfaces": [],
                    }
                )

            details = {
                "topology": topology,
                "networks": networks,
                "nodes": nodes,  # New unified model
                "daemons": daemons,  # Legacy - kept for backward compatibility
                "hosts": hosts,  # Legacy - kept for backward compatibility
                "bgp_sessions": bgp_sessions,  # New model
                "bgp_peers": bgp_peers,  # Legacy - kept for backward compatibility
                "bgp_routes": bgp_routes,
                "external_nodes": external_nodes,  # Legacy - kept for backward compatibility
                "gre_links": gre_links,  # New model
                "ipsec_links": ipsec_links,  # IPsec VPN links
                "gre_tunnels": gre_tunnels,  # Legacy - kept for backward compatibility
                "taps": taps,
                "triggers": triggers,
            }

            return details

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"[TopologyManager] Failed to get topology details: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to get topology details: {str(e)}") from e

    def get_next_available_port(self, start_port: int = 6000, end_port: int = 7000) -> int:
        """Get next available host port"""
        try:
            # Get all containers
            containers = self.client.containers.list(all=True)

            # Extract used ports
            used_ports = set()
            for container in containers:
                if container.attrs.get("NetworkSettings", {}).get("Ports"):
                    for _internal, external in container.attrs["NetworkSettings"]["Ports"].items():
                        if external:
                            for mapping in external:
                                used_ports.add(int(mapping["HostPort"]))

            # Find first available port (skipping browser-blocked ports)
            for port in range(start_port, end_port):
                if port not in used_ports and port not in BROWSER_BLOCKED_PORTS:
                    return port

            raise HTTPException(status_code=500, detail="No available ports")

        except Exception as e:
            logger.error(f"[TopologyManager] Failed to get available port: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to get available port: {str(e)}") from e
