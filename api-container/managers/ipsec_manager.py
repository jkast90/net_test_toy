"""
IPsec Manager - Manages StrongSwan IPsec tunnel operations
"""

import hashlib
import logging
import re
import secrets
import time
from typing import Any

import docker
from fastapi import HTTPException

from .base import BaseManager, as_text

logger = logging.getLogger("container-manager")

# strongSwan installs a route for the peer's tunnel address in table 220, which beats the VTI route and sends the
# traffic in clear over the underlay. The VTI (key 100, mark=100) is what carries the traffic, so charon must not
# install routes of its own.
STRONGSWAN_SETTINGS_FILE = "/etc/strongswan.d/ntt-no-routes.conf"
STRONGSWAN_SETTINGS = "charon {\n    install_routes = no\n}"

# How long `ipsec up` may take. A first IKEv2 exchange between two nodes took about 20 s on the lab host (charon starts,
# the peer's first retransmit interval is 4 s), so the wait is generous and ends as soon as the SA exists.
IPSEC_UP_SECONDS = 60

# The files strongSwan's starter reads in the nodes (module constants, so the tests can aim the edits at a tmp dir)
IPSEC_CONF = "/etc/ipsec.conf"
IPSEC_SECRETS = "/etc/ipsec.secrets"


def vti_name(tunnel_name: str) -> str:
    """The VTI interface of a tunnel. Linux limits interface names to 15 characters, and cutting the tunnel name to 8
    made two tunnels on one node ('ipsec-frr1', 'ipsec-frr2') share a VTI, so the name carries a hash of the whole."""
    return f"vti-{hashlib.sha1(tunnel_name.encode()).hexdigest()[:8]}"


def link_tunnel_name(peer: str) -> str:
    """The tunnel a link creates on one node: named for the node it leads to."""
    return f"ipsec-{peer}"


def link_tunnel_names(local: str, peer: str) -> list[str]:
    """Every name a link's tunnel on `local` has had, so deleting a link also finds tunnels made by older code (the
    route used the peer's name cut to 8 characters, the activate step 'ipsec-<local>-<peer>')."""
    return [link_tunnel_name(peer), f"ipsec-{peer[:8]}", f"ipsec-{local}-{peer}"]


def _vti_names_for(tunnel_name: str) -> list[str]:
    """The current VTI name and the one older code made."""
    return [vti_name(tunnel_name), f"vti-{tunnel_name[:8]}"]


class IPsecManager(BaseManager):
    """Manages StrongSwan IPsec tunnel operations for containers"""

    def _generate_psk(self, length: int = 32) -> str:
        """Generate a secure pre-shared key"""
        return secrets.token_urlsafe(length)

    def _generate_swanctl_config(
        self,
        tunnel_name: str,
        local_ip: str,
        remote_ip: str,
        tunnel_ip: str,
        tunnel_network: str,
        psk: str,
        ike_version: int = 2,
        ike_cipher: str = "aes256-sha256-modp2048",
        esp_cipher: str = "aes256-sha256",
        ike_lifetime: int = 86400,
        sa_lifetime: int = 3600,
        dpd_delay: int = 30,
        dpd_timeout: int = 120,
    ) -> str:
        """Generate swanctl.conf configuration for a tunnel"""
        config = f"""connections {{
    {tunnel_name} {{
        version = {ike_version}
        local_addrs = {local_ip}
        remote_addrs = {remote_ip}

        local {{
            auth = psk
            id = {local_ip}
        }}
        remote {{
            auth = psk
            id = {remote_ip}
        }}

        children {{
            {tunnel_name}-child {{
                local_ts = {tunnel_ip}/{tunnel_network}
                remote_ts = 0.0.0.0/0
                esp_proposals = {esp_cipher}
                start_action = start
                dpd_action = restart
            }}
        }}

        proposals = {ike_cipher}
        dpd_delay = {dpd_delay}s
        rekey_time = {ike_lifetime}s
    }}
}}

secrets {{
    ike-{tunnel_name} {{
        id = {remote_ip}
        secret = "{psk}"
    }}
}}
"""
        return config

    def _generate_ipsec_conf(
        self,
        tunnel_name: str,
        local_ip: str,
        remote_ip: str,
        tunnel_ip: str,
        remote_tunnel_ip: str,
        psk: str,
        ike_version: int = 2,
    ) -> str:
        """Generate ipsec.conf configuration (legacy format) with VTI support"""
        # Use point-to-point tunnel IPs as traffic selectors - this is what VTI expects
        config = f"""conn {tunnel_name}
    type=tunnel
    keyexchange=ikev{ike_version}
    left={local_ip}
    leftid={local_ip}
    leftsubnet={tunnel_ip}/32
    right={remote_ip}
    rightid={remote_ip}
    rightsubnet={remote_tunnel_ip}/32
    authby=secret
    auto=route
    ike=aes256-sha256-modp2048!
    esp=aes256-sha256!
    dpdaction=restart
    dpddelay=30s
    dpdtimeout=120s
    mark=100
"""
        return config

    # ------------------------------------------------------------------------------------------------------------
    # In-node configuration. Each helper is idempotent: running it twice leaves one conn, one secret, one VTI.
    # ------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _sh(container: Any, script: str, *args: str) -> tuple[int, str]:
        """Run a shell script in the node with positional arguments ($1...), so no value is ever quoted into it."""
        result = container.exec_run(["sh", "-c", script, "sh", *args])
        return int(result.exit_code or 0), as_text(result.output) if result.output else ""

    def _ensure_charon_settings(self, container: Any) -> bool:
        """Write the charon settings the lab needs (no routes of its own). True when the file changed."""
        script = 'test "$(cat "$1" 2>/dev/null)" = "$2" || { printf "%s\\n" "$2" > "$1"; exit 3; }'
        exit_code, output = self._sh(container, script, STRONGSWAN_SETTINGS_FILE, STRONGSWAN_SETTINGS)
        if exit_code not in (0, 3):
            raise Exception(f"Failed to write {STRONGSWAN_SETTINGS_FILE}: {output}")
        return exit_code == 3

    def _write_conn(self, container: Any, tunnel_name: str, ipsec_conf: str) -> None:
        """Replace the tunnel's `conn` in ipsec.conf (a repeated create used to append a second copy)."""
        self._drop_conn(container, tunnel_name)
        exit_code, output = self._sh(container, f'printf "%s\\n" "$1" >> {IPSEC_CONF}', ipsec_conf)
        if exit_code != 0:
            raise Exception(f"Failed to write ipsec.conf: {output or 'Unknown error'}")

    def _drop_conn(self, container: Any, tunnel_name: str) -> None:
        """Remove `conn <name>` and its indented lines from ipsec.conf (the legacy file has no markers)."""
        script = (
            f'touch {IPSEC_CONF} && awk -v n="$1" \'skip && /^[ \\t]/ {{next}} {{skip=0}} '
            f'$0 == "conn " n {{skip=1; next}} {{print}}\' {IPSEC_CONF} > {IPSEC_CONF}.new '
            f"&& cat {IPSEC_CONF}.new > {IPSEC_CONF} && rm -f {IPSEC_CONF}.new"
        )
        exit_code, output = self._sh(container, script, tunnel_name)
        if exit_code != 0:
            raise Exception(f"Failed to edit ipsec.conf: {output}")

    def _drop_secret(self, container: Any, local_ip: str, remote_ip: str) -> None:
        script = (
            f'touch {IPSEC_SECRETS} && awk -v l="$1" -v r="$2" '
            f"'!($1 == l && $2 == r && $3 == \":\") {{print}}' {IPSEC_SECRETS} > {IPSEC_SECRETS}.new "
            f"&& cat {IPSEC_SECRETS}.new > {IPSEC_SECRETS} && rm -f {IPSEC_SECRETS}.new"
        )
        exit_code, output = self._sh(container, script, local_ip, remote_ip)
        if exit_code != 0:
            raise Exception(f"Failed to edit ipsec.secrets: {output}")

    def _write_secret(self, container: Any, local_ip: str, remote_ip: str, psk: str) -> None:
        self._drop_secret(container, local_ip, remote_ip)
        exit_code, output = self._sh(
            container,
            f'printf "%s %s : PSK \\"%s\\"\\n" "$1" "$2" "$3" >> {IPSEC_SECRETS}',
            local_ip,
            remote_ip,
            psk,
        )
        if exit_code != 0:
            raise Exception(f"Failed to write ipsec.secrets: {output}")

    def _setup_vti(
        self, container: Any, vti: str, local_ip: str, remote_ip: str, tunnel_ip: str, tunnel_network: str
    ) -> None:
        """Create (or re-point) the VTI interface for the route-based tunnel."""
        script = (
            'ip link show "$1" >/dev/null 2>&1 && ip tunnel del "$1"; '
            'ip tunnel add "$1" mode vti local "$2" remote "$3" key 100 && ip addr add "$4/$5" dev "$1" '
            '&& ip link set "$1" up && sysctl -qw net.ipv4.conf.all.forwarding=1 '
            '&& sysctl -qw "net.ipv4.conf.$1.disable_policy=1" && sysctl -qw "net.ipv4.conf.$1.rp_filter=0"'
        )
        exit_code, output = self._sh(container, script, vti, local_ip, remote_ip, tunnel_ip, tunnel_network)
        if exit_code != 0:
            raise Exception(f"Failed to set up {vti}: {output}")

    def _existing_vti(self, container: Any, tunnel_name: str) -> str:
        """The VTI a tunnel has in the node: the current name, or the one older code made."""
        for candidate in _vti_names_for(tunnel_name):
            if container.exec_run(["ip", "link", "show", candidate]).exit_code == 0:
                return candidate
        return vti_name(tunnel_name)

    def _sa_installed(self, container: Any, remote_ip: str) -> bool:
        """The kernel holds an ESP state with the peer: the SA is up (swanctl needs vici, which the nodes lack)."""
        exit_code, output = self._sh(container, "ip xfrm state")
        return exit_code == 0 and remote_ip in output

    def _bring_up(self, container: Any, tunnel_name: str, remote_ip: str) -> tuple[bool, str]:
        """`ipsec up`, then wait for the kernel's SA. IKE took about 20 s on the lab host, so `timeout 5` was too
        short; this waits up to IPSEC_UP_SECONDS and returns as soon as the SA exists."""
        if self._sa_installed(container, remote_ip):
            return True, ""
        deadline = time.monotonic() + IPSEC_UP_SECONDS
        output = ""
        while True:
            remaining = max(1, int(deadline - time.monotonic()))
            _, output = self._sh(container, 'timeout "$1" ipsec up "$2"', str(remaining), tunnel_name)
            if self._sa_installed(container, remote_ip):
                return True, output
            if time.monotonic() >= deadline:
                logger.warning(f"[IPsecManager] No SA for '{tunnel_name}' after {IPSEC_UP_SECONDS} s: {output[-300:]}")
                return False, output
            time.sleep(2)

    def _remove_from_node(self, container: Any, tunnel_name: str, tunnel: dict[str, Any] | None) -> None:
        """Take a tunnel out of a running node: the SA and its routed policies, the conn, the secret and the VTI."""
        container.exec_run(["ipsec", "down", tunnel_name])
        container.exec_run(["ipsec", "unroute", tunnel_name])
        self._drop_conn(container, tunnel_name)
        if tunnel:
            self._drop_secret(container, tunnel["local_ip"], tunnel["remote_ip"])
        container.exec_run("ipsec reload")  # charon unloads the conn that is no longer in the file
        for vti in _vti_names_for(tunnel_name):
            self._sh(container, 'if ip link show "$1" >/dev/null 2>&1; then ip tunnel del "$1"; fi', vti)

    def apply_link(
        self,
        container1: str,
        container2: str,
        container1_ip: str,
        container2_ip: str,
        tunnel_ip1: str,
        tunnel_ip2: str,
        tunnel_network: str,
        psk: str | None,
        ike_version: int,
        ike_cipher: str,
        esp_cipher: str,
        topology_name: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Create both ends of an IPsec link. The first end only configures; the second one initiates and waits, so
        the peer's conn exists when the IKE exchange starts."""
        first = self.create_ipsec_tunnel(
            container_name=container1,
            tunnel_name=link_tunnel_name(container2),
            local_ip=container1_ip,
            remote_ip=container2_ip,
            tunnel_ip=tunnel_ip1,
            tunnel_network=tunnel_network,
            psk=psk,
            ike_version=ike_version,
            ike_cipher=ike_cipher,
            esp_cipher=esp_cipher,
            topology_name=topology_name,
            bring_up=False,
        )
        second = self.create_ipsec_tunnel(
            container_name=container2,
            tunnel_name=link_tunnel_name(container1),
            local_ip=container2_ip,
            remote_ip=container1_ip,
            tunnel_ip=tunnel_ip2,
            tunnel_network=tunnel_network,
            psk=psk,
            ike_version=ike_version,
            ike_cipher=ike_cipher,
            esp_cipher=esp_cipher,
            topology_name=topology_name,
            bring_up=True,
        )
        if second.get("sa_established"):
            # the daemons applied their tunnel neighbors before the SA existed and sit in connect-retry (120 s in FRR)
            self.reset_tunnel_neighbor(container1, tunnel_ip2)
            self.reset_tunnel_neighbor(container2, tunnel_ip1)
        return first, second

    def reset_tunnel_neighbor(self, container_name: str, neighbor_ip: str) -> bool:
        """The SA is up: restart the BGP session to a tunnel address now, rather than at the daemon's next connect
        retry. A session that is already Established is left alone; a node without that neighbor is not an error.
        True when a reset was sent."""
        daemon = self.db.get_daemon(container_name)
        scripts = {
            "frr": 'vtysh -c "show bgp neighbors $1" | grep -qi "state = established" || vtysh -c "clear bgp $1"',
            "gobgp": 'gobgp neighbor "$1" | grep -qi "state = established" || gobgp neighbor "$1" reset',
        }
        script = scripts.get(str(daemon.get("daemon_type", "")) if daemon else "")
        if script is None:
            return False
        try:
            container = self.client.containers.get(container_name)
            exit_code, output = self._sh(container, script, neighbor_ip)
        except Exception as e:
            logger.warning(f"[IPsecManager] Could not reset the BGP neighbor {neighbor_ip} on '{container_name}': {e}")
            return False
        logger.info(f"[IPsecManager] Reset BGP neighbor {neighbor_ip} on '{container_name}' (exit {exit_code})")
        return exit_code == 0

    def remove_link(self, container1: str, container2: str) -> None:
        """Delete both ends of a link, whichever name an older version gave the tunnel. A missing tunnel or node is
        not an error: the link is going away either way."""
        for local, peer in ((container1, container2), (container2, container1)):
            for tunnel_name in link_tunnel_names(local, peer):
                if self.db.get_ipsec_tunnel(local, tunnel_name) is None and not self._conn_in_node(local, tunnel_name):
                    continue
                self.delete_ipsec_tunnel(local, tunnel_name)

    def _conn_in_node(self, container_name: str, tunnel_name: str) -> bool:
        try:
            container = self.client.containers.get(container_name)
        except docker.errors.NotFound:
            return False
        if container.status != "running":
            return False
        exit_code, _ = self._sh(container, 'grep -qx "conn $1" /etc/ipsec.conf', tunnel_name)
        return exit_code == 0

    def create_ipsec_tunnel(
        self,
        container_name: str,
        tunnel_name: str,
        local_ip: str,
        remote_ip: str,
        tunnel_ip: str,
        tunnel_network: str = "30",
        psk: str | None = None,
        ike_version: int = 2,
        ike_cipher: str = "aes256-sha256-modp2048",
        esp_cipher: str = "aes256-sha256",
        topology_name: str | None = None,
        bring_up: bool = True,
    ) -> dict[str, Any]:
        """
        Create an IPsec tunnel on a container using StrongSwan. Idempotent: the tunnel's conn, secret and VTI are
        replaced, never repeated.

        Args:
            container_name: Name of the container (daemon or host)
            tunnel_name: Name of the IPsec connection
            local_ip: Source IP for the IPsec tunnel
            remote_ip: Destination IP for the IPsec tunnel
            tunnel_ip: IP address to assign to the VTI interface
            tunnel_network: CIDR prefix length for tunnel IP (default: 30)
            psk: Pre-shared key (auto-generated if not provided)
            ike_version: IKE version (1 or 2, default: 2)
            ike_cipher: IKE cipher suite
            esp_cipher: ESP cipher suite
            topology_name: Name of the topology
            bring_up: initiate the IKE exchange now and wait (up to IPSEC_UP_SECONDS) for the SA. A link creates its
                first end with False, so the peer's conn exists when the second end initiates.

        Returns:
            Dict with tunnel details and status
        """
        logger.info(f"[IPsecManager] Creating IPsec tunnel '{tunnel_name}' on '{container_name}'")

        # Generate PSK if not provided
        if psk is None:
            psk = self._generate_psk()
            logger.info(f"[IPsecManager] Generated PSK for tunnel '{tunnel_name}'")

        try:
            # Check if container_name is an external node
            external_nodes = self.db.list_external_nodes()
            is_external_container = any(node["name"] == container_name for node in external_nodes)

            if is_external_container:
                logger.info(f"[IPsecManager] Container '{container_name}' is an external node, saving to database only")

                if topology_name is None:
                    topology_name = "default"

                self.db.create_ipsec_tunnel(
                    container_name=container_name,
                    tunnel_name=tunnel_name,
                    local_ip=local_ip,
                    remote_ip=remote_ip,
                    tunnel_ip=tunnel_ip,
                    tunnel_network=tunnel_network,
                    psk=psk,
                    ike_version=ike_version,
                    ike_cipher=ike_cipher,
                    esp_cipher=esp_cipher,
                    topology_name=topology_name,
                )

                return {
                    "container_name": container_name,
                    "tunnel_name": tunnel_name,
                    "local_ip": local_ip,
                    "remote_ip": remote_ip,
                    "tunnel_ip": tunnel_ip,
                    "tunnel_network": tunnel_network,
                    "psk": psk,
                    "status": "saved_to_database",
                    "is_external": True,
                    "message": "External node - tunnel configuration saved to database only",
                }

            # Get container
            container = self.client.containers.get(container_name)

            # Check if StrongSwan is installed
            exit_code, output = container.exec_run("which ipsec")
            if exit_code != 0:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"StrongSwan not installed on container '{container_name}'. Install with: apt-get install "
                        f"strongswan"
                    ),
                )

            settings_changed = self._ensure_charon_settings(container)

            # Calculate remote tunnel IP (assume point-to-point /30 network)
            # In a /30, if we have .1, the peer is .2 and vice versa
            tunnel_ip_parts = tunnel_ip.split(".")
            last_octet = int(tunnel_ip_parts[3])
            # For /30: x.x.x.1 pairs with x.x.x.2
            if last_octet % 2 == 1:
                remote_tunnel_ip = ".".join(tunnel_ip_parts[:3] + [str(last_octet + 1)])
            else:
                remote_tunnel_ip = ".".join(tunnel_ip_parts[:3] + [str(last_octet - 1)])

            ipsec_conf = self._generate_ipsec_conf(
                tunnel_name, local_ip, remote_ip, tunnel_ip, remote_tunnel_ip, psk, ike_version
            )
            self._write_conn(container, tunnel_name, ipsec_conf)
            self._write_secret(container, local_ip, remote_ip, psk)

            # Create VTI interface for route-based VPN
            vti = vti_name(tunnel_name)
            self._setup_vti(container, vti, local_ip, remote_ip, tunnel_ip, tunnel_network)

            # charon reads strongswan.conf only when it starts, so a changed setting needs a restart
            reloaded = not settings_changed and container.exec_run("ipsec reload").exit_code == 0
            if not reloaded:
                container.exec_run("ipsec restart")
                logger.info("IPsec service restarted")

            # Install the route policy (non-blocking)
            container.exec_run(f"ipsec route {tunnel_name}")

            ipsec_output = ""
            sa_established = False
            if bring_up:
                sa_established, ipsec_output = self._bring_up(container, tunnel_name, remote_ip)

            # Auto-detect topology if not provided
            if topology_name is None:
                daemon = self.db.get_daemon(container_name)
                if daemon:
                    topology_name = daemon.get("topology_name", "default")
                else:
                    host = self.db.get_host(container_name)
                    if host:
                        topology_name = host.get("topology_name", "default")
                    else:
                        topology_name = "default"

            # Save to database
            self.db.create_ipsec_tunnel(
                container_name=container_name,
                tunnel_name=tunnel_name,
                local_ip=local_ip,
                remote_ip=remote_ip,
                tunnel_ip=tunnel_ip,
                tunnel_network=tunnel_network,
                psk=psk,
                ike_version=ike_version,
                ike_cipher=ike_cipher,
                esp_cipher=esp_cipher,
                topology_name=topology_name,
            )

            # Get tunnel status
            exit_code, status_output = container.exec_run(f"ipsec status {tunnel_name}")
            status_info = as_text(status_output) if status_output else ""

            result = {
                "container_name": container_name,
                "tunnel_name": tunnel_name,
                "vti_interface": vti,
                "local_ip": local_ip,
                "remote_ip": remote_ip,
                "tunnel_ip": tunnel_ip,
                "tunnel_network": tunnel_network,
                "psk": psk,
                "ike_version": ike_version,
                "status": "created",
                "sa_established": sa_established,
                "ipsec_output": ipsec_output,
                "status_info": status_info,
            }

            logger.info(f"[IPsecManager] IPsec tunnel '{tunnel_name}' created on '{container_name}'")
            return result

        except docker.errors.NotFound:
            logger.error(f"[IPsecManager] Container '{container_name}' not found")
            raise HTTPException(status_code=404, detail=f"Container '{container_name}' not found") from None
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"[IPsecManager] Failed to create IPsec tunnel: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to create IPsec tunnel: {str(e)}") from e

    def delete_ipsec_tunnel(self, container_name: str, tunnel_name: str) -> dict[str, Any]:
        """
        Delete an IPsec tunnel from a container.

        Args:
            container_name: Name of the container
            tunnel_name: Name of the IPsec connection

        Returns:
            Dict with deletion status
        """
        logger.info(f"[IPsecManager] Deleting IPsec tunnel '{tunnel_name}' from '{container_name}'")

        try:
            try:
                container = self.client.containers.get(container_name)
                self._remove_from_node(container, tunnel_name, self.db.get_ipsec_tunnel(container_name, tunnel_name))
                logger.info(f"Deleted IPsec tunnel '{tunnel_name}' from container '{container_name}'")

            except docker.errors.NotFound:
                logger.warning(f"Container '{container_name}' not found, removing from database only")

            # Delete from database
            self.db.delete_ipsec_tunnel(container_name, tunnel_name)

            return {"container_name": container_name, "tunnel_name": tunnel_name, "status": "deleted"}

        except Exception as e:
            logger.error(f"[IPsecManager] Failed to delete IPsec tunnel: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to delete IPsec tunnel: {str(e)}") from e

    def list_ipsec_tunnels(self, container_name: str | None = None) -> list[dict[str, Any]]:
        """
        List IPsec tunnels, optionally filtered by container.

        Args:
            container_name: Optional container name to filter by

        Returns:
            List of IPsec tunnel configurations
        """
        return self.db.list_ipsec_tunnels(container_name)

    def get_ipsec_tunnel_state(self, container_name: str, tunnel_name: str) -> dict[str, Any]:
        """
        Get detailed state of an IPsec tunnel in a container.

        Args:
            container_name: Name of the container
            tunnel_name: Name of the IPsec connection

        Returns:
            Dict with tunnel state including IKE SA, Child SA, and connectivity status
        """
        logger.info(f"[IPsecManager] Getting state for IPsec tunnel '{tunnel_name}' on '{container_name}'")

        try:
            # Get DB configuration
            db_config = self.db.get_ipsec_tunnel(container_name, tunnel_name)

            try:
                container = self.client.containers.get(container_name)
            except docker.errors.NotFound:
                return {
                    "container_name": container_name,
                    "tunnel_name": tunnel_name,
                    "db_config": db_config,
                    "container_exists": False,
                    "tunnel_exists": False,
                    "status": "container_not_found",
                }

            # Get IPsec status
            exit_code, output = container.exec_run(f"ipsec status {tunnel_name}")
            status_output = as_text(output) if output else ""

            # Get detailed SA info
            exit_code, output = container.exec_run(f"ipsec statusall {tunnel_name}")
            statusall_output = as_text(output) if output else ""

            # Parse IKE SA state
            ike_established = "ESTABLISHED" in statusall_output
            child_installed = "INSTALLED" in statusall_output

            # Extract stats
            bytes_in = None
            bytes_out = None
            bytes_match = re.search(r"(\d+) bytes_i.*?(\d+) bytes_o", statusall_output)
            if bytes_match:
                bytes_in = int(bytes_match.group(1))
                bytes_out = int(bytes_match.group(2))

            # Get VTI interface state
            vti = self._existing_vti(container, tunnel_name)
            exit_code, vti_output = container.exec_run(f"ip addr show {vti}")
            vti_exists = exit_code == 0
            vti_info = as_text(vti_output) if vti_output else ""

            actual_state = {
                "ike_established": ike_established,
                "child_sa_installed": child_installed,
                "bytes_in": bytes_in,
                "bytes_out": bytes_out,
                "vti_exists": vti_exists,
                "vti_info": vti_info,
                "status_output": status_output,
                "statusall_output": statusall_output,
            }

            # Determine overall status
            if ike_established and child_installed:
                status = "established"
            elif ike_established:
                status = "ike_only"
            else:
                status = "down"

            return {
                "container_name": container_name,
                "tunnel_name": tunnel_name,
                "container_exists": True,
                "db_config": db_config,
                "actual_state": actual_state,
                "status": status,
            }

        except Exception as e:
            logger.error(f"[IPsecManager] Failed to get tunnel state: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to get tunnel state: {str(e)}") from e

    def restart_ipsec_tunnel(self, container_name: str, tunnel_name: str) -> dict[str, Any]:
        """
        Restart an IPsec tunnel connection.

        Args:
            container_name: Container with the tunnel
            tunnel_name: IPsec connection name

        Returns:
            Dict with operation status
        """
        logger.info(f"[IPsecManager] Restarting IPsec tunnel '{tunnel_name}' on '{container_name}'")

        try:
            container = self.client.containers.get(container_name)

            # Bring down then up
            container.exec_run(f"ipsec down {tunnel_name}")
            exit_code, output = container.exec_run(f"ipsec up {tunnel_name}")

            ipsec_output = as_text(output) if output else ""

            # Get new status
            exit_code, status_output = container.exec_run(f"ipsec status {tunnel_name}")
            status_info = as_text(status_output) if status_output else ""

            return {
                "container_name": container_name,
                "tunnel_name": tunnel_name,
                "action": "restarted",
                "output": ipsec_output,
                "status": status_info,
            }

        except docker.errors.NotFound:
            raise HTTPException(status_code=404, detail=f"Container '{container_name}' not found") from None
        except Exception as e:
            logger.error(f"[IPsecManager] Failed to restart tunnel: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to restart tunnel: {str(e)}") from e

    def test_ipsec_tunnel_connectivity(
        self, container_name: str, tunnel_name: str, remote_ip: str | None = None
    ) -> dict[str, Any]:
        """
        Test connectivity through an IPsec tunnel.

        Args:
            container_name: Name of the container with the tunnel
            tunnel_name: Name of the IPsec connection
            remote_ip: Optional remote IP to ping

        Returns:
            Dict with ping test results
        """
        logger.info(f"[IPsecManager] Testing connectivity for tunnel '{tunnel_name}' on '{container_name}'")

        try:
            container = self.client.containers.get(container_name)

            # Get remote IP from DB if not provided
            if not remote_ip:
                db_config = self.db.get_ipsec_tunnel(container_name, tunnel_name)
                if not db_config:
                    raise HTTPException(status_code=404, detail=f"Tunnel '{tunnel_name}' not found in database")
                remote_ip = db_config.get("remote_ip")

            # Ping through the tunnel
            exit_code, output = container.exec_run(f"sh -c 'ping -c 4 -W 2 {remote_ip}'", demux=False)

            ping_output = as_text(output) if output else ""

            # Parse ping statistics
            packets_match = re.search(r"(\d+) packets transmitted, (\d+) received", ping_output)
            rtt_match = re.search(r"rtt min/avg/max/mdev = ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms", ping_output)

            if packets_match:
                transmitted = int(packets_match.group(1))
                received = int(packets_match.group(2))
                loss_percent = ((transmitted - received) / transmitted * 100) if transmitted > 0 else 100
            else:
                transmitted = 0
                received = 0
                loss_percent = 100

            result: dict[str, Any] = {
                "container_name": container_name,
                "tunnel_name": tunnel_name,
                "remote_ip": remote_ip,
                "success": exit_code == 0,
                "packets_transmitted": transmitted,
                "packets_received": received,
                "packet_loss_percent": loss_percent,
                "output": ping_output,
            }

            if rtt_match:
                result["rtt"] = {
                    "min": float(rtt_match.group(1)),
                    "avg": float(rtt_match.group(2)),
                    "max": float(rtt_match.group(3)),
                    "mdev": float(rtt_match.group(4)),
                }

            return result

        except docker.errors.NotFound:
            raise HTTPException(status_code=404, detail=f"Container '{container_name}' not found") from None
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"[IPsecManager] Failed to test connectivity: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to test connectivity: {str(e)}") from e

    def diagnose_ipsec_tunnel(self, container_name: str, tunnel_name: str) -> dict[str, Any]:
        """
        Diagnose common IPsec tunnel issues.

        Args:
            container_name: Container with the tunnel
            tunnel_name: IPsec connection name

        Returns:
            Dict with diagnostic results and recommendations
        """
        logger.info(f"[IPsecManager] Diagnosing IPsec tunnel '{tunnel_name}' on '{container_name}'")

        try:
            container = self.client.containers.get(container_name)
            diagnostics: dict[str, Any] = {
                "container_name": container_name,
                "tunnel_name": tunnel_name,
                "issues": [],
                "recommendations": [],
                "status": "healthy",
            }

            # 1. Check if StrongSwan is running
            exit_code, output = container.exec_run("ipsec status")
            if exit_code != 0:
                diagnostics["issues"].append("StrongSwan daemon is not running")
                diagnostics["recommendations"].append("Start StrongSwan with: ipsec start")
                diagnostics["status"] = "critical"
                return diagnostics

            # 2. Check if connection exists in config
            exit_code, output = container.exec_run(f"ipsec status {tunnel_name}")
            status_output = as_text(output) if output else ""

            if "no matching" in status_output.lower() or exit_code != 0:
                diagnostics["issues"].append(f"Connection '{tunnel_name}' not found in IPsec configuration")
                diagnostics["recommendations"].append("Verify ipsec.conf contains the connection definition")
                diagnostics["status"] = "critical"
                return diagnostics

            # 3. Check IKE SA status
            exit_code, output = container.exec_run(f"ipsec statusall {tunnel_name}")
            statusall = as_text(output) if output else ""

            if "ESTABLISHED" not in statusall:
                diagnostics["issues"].append("IKE SA is not established")
                diagnostics["recommendations"].append("Check if remote peer is reachable and PSK matches")
                diagnostics["status"] = "warning"

            if "INSTALLED" not in statusall:
                diagnostics["issues"].append("Child SA (ESP) is not installed")
                diagnostics["recommendations"].append("Check traffic selectors and ESP proposals match")
                if diagnostics["status"] == "healthy":
                    diagnostics["status"] = "warning"

            # 4. Check VTI interface
            vti = self._existing_vti(container, tunnel_name)
            exit_code, output = container.exec_run(f"ip link show {vti}")
            if exit_code != 0:
                diagnostics["issues"].append(f"VTI interface '{vti}' does not exist")
                diagnostics["recommendations"].append("Recreate the VTI interface")
                if diagnostics["status"] == "healthy":
                    diagnostics["status"] = "warning"

            # 5. Get DB config and compare
            db_config = self.db.get_ipsec_tunnel(container_name, tunnel_name)
            if db_config:
                # Check if remote is reachable
                remote_ip = db_config.get("remote_ip")
                if remote_ip:
                    exit_code, _ = container.exec_run(f"ping -c 2 -W 2 {remote_ip}")
                    if exit_code != 0:
                        diagnostics["issues"].append(f"Cannot reach remote endpoint {remote_ip}")
                        diagnostics["recommendations"].append("Check network connectivity to remote peer")
                        if diagnostics["status"] == "healthy":
                            diagnostics["status"] = "warning"

            diagnostics["statusall"] = statusall

            if not diagnostics["issues"]:
                diagnostics["recommendations"].append("IPsec tunnel appears healthy")

            return diagnostics

        except docker.errors.NotFound:
            raise HTTPException(status_code=404, detail=f"Container '{container_name}' not found") from None
        except Exception as e:
            logger.error(f"[IPsecManager] Failed to diagnose tunnel: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to diagnose tunnel: {str(e)}") from e
