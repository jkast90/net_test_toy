"""
Daemon Repository
Handles daemon-related database operations
"""

import logging
import sqlite3
from collections.abc import Callable, Iterable
from typing import Any

logger = logging.getLogger(__name__)


class DaemonRepository:
    """Repository for daemon database operations"""

    def __init__(self, conn: sqlite3.Connection, get_active_topology_func: Callable[[], dict[str, Any] | None]) -> None:
        self.conn = conn
        self._get_active_topology = get_active_topology_func

    def _row_to_dict(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return dict(row)

    def _rows_to_list(self, rows: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
        return [dict(row) for row in rows]

    def create(
        self,
        name: str,
        daemon_type: str,
        asn: int,
        router_id: str,
        ip_address: str,
        api_port: int,
        location: str = "Local",
        docker_id: str | None = None,
        docker_image: str | None = None,
        topology_name: str | None = None,
        color: str | None = None,
    ) -> None:
        if topology_name is None:
            active_topo = self._get_active_topology()
            topology_name = active_topo["name"] if active_topo else "default"

        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO daemons (name, topology_name, daemon_type, asn, router_id,
                ip_address, api_port, location, docker_id, docker_image, color)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                topology_name = excluded.topology_name,
                daemon_type = excluded.daemon_type,
                asn = excluded.asn,
                router_id = excluded.router_id,
                ip_address = excluded.ip_address,
                api_port = excluded.api_port,
                location = excluded.location,
                docker_id = excluded.docker_id,
                docker_image = excluded.docker_image,
                color = excluded.color,
                updated_at = CURRENT_TIMESTAMP
        """,
            (
                name,
                topology_name,
                daemon_type,
                asn,
                router_id,
                ip_address,
                api_port,
                location,
                docker_id,
                docker_image,
                color,
            ),
        )
        self.conn.commit()
        logger.info(f"Daemon '{name}' saved to database")

    def get(self, name: str) -> dict[str, Any] | None:
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM daemons WHERE name = ?", (name,))
        return self._row_to_dict(cursor.fetchone())

    def list_all(self, topology_name: str | None = None) -> list[dict[str, Any]]:
        cursor = self.conn.cursor()
        if topology_name:
            cursor.execute("SELECT * FROM daemons WHERE topology_name = ? ORDER BY created_at", (topology_name,))
        else:
            cursor.execute("SELECT * FROM daemons ORDER BY created_at")
        return self._rows_to_list(cursor.fetchall())

    def update_status(self, name: str, status: str) -> None:
        cursor = self.conn.cursor()
        cursor.execute("UPDATE daemons SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE name = ?", (status, name))
        self.conn.commit()

    def set_desired_state(self, name: str, desired_state: str) -> None:
        """'present': a container should exist for this definition; 'absent': kept, but its container is gone."""
        cursor = self.conn.cursor()
        cursor.execute(
            "UPDATE daemons SET desired_state = ?, updated_at = CURRENT_TIMESTAMP WHERE name = ?",
            (desired_state, name),
        )
        self.conn.commit()

    def set_bmp(self, name: str, address: str | None, port: int | None) -> None:
        """Remember where the daemon's BMP session points (port None forgets it; address None = discover it)."""
        cursor = self.conn.cursor()
        cursor.execute(
            "UPDATE daemons SET bmp_address = ?, bmp_port = ?, updated_at = CURRENT_TIMESTAMP WHERE name = ?",
            (address, port, name),
        )
        self.conn.commit()

    def update_position(self, name: str, x: float, y: float) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            "UPDATE daemons SET map_x = ?, map_y = ?, updated_at = CURRENT_TIMESTAMP WHERE name = ?", (x, y, name)
        )
        self.conn.commit()

    def update_properties(self, name: str, color: str | None = None) -> None:
        """Update daemon properties like color"""
        cursor = self.conn.cursor()
        updates = []
        params = []

        if color is not None:
            updates.append("color = ?")
            params.append(color)

        if updates:
            updates.append("updated_at = CURRENT_TIMESTAMP")
            params.append(name)
            sql = f"UPDATE daemons SET {', '.join(updates)} WHERE name = ?"
            cursor.execute(sql, params)
            self.conn.commit()
            logger.info(f"Daemon '{name}' properties updated")

    def update(
        self, name: str, asn: int | None = None, router_id: str | None = None, ip_address: str | None = None
    ) -> None:
        """Update the ASN, router id and address of a daemon; None leaves a field as it is."""
        fields = {"asn": asn, "router_id": router_id, "ip_address": ip_address}
        changes = {column: value for column, value in fields.items() if value is not None}
        if not changes:
            return
        assignments = ", ".join(f"{column} = ?" for column in changes)
        cursor = self.conn.cursor()
        cursor.execute(
            f"UPDATE daemons SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE name = ?",
            (*changes.values(), name),
        )
        self.conn.commit()
        logger.info(f"Daemon '{name}' updated")

    def delete(self, name: str) -> None:
        cursor = self.conn.cursor()
        # bgp_peers has no foreign key, so its rows would stay and be inherited by the next daemon of this name
        cursor.execute("DELETE FROM bgp_peers WHERE local_daemon = ?", (name,))
        cursor.execute("DELETE FROM daemons WHERE name = ?", (name,))
        self.conn.commit()
        logger.info(f"Daemon '{name}' deleted")

    def add_network(
        self, daemon_name: str, network_name: str, ipv4_address: str | None = None, interface_name: str | None = None
    ) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO daemon_networks (daemon_name, network_name, ipv4_address, interface_name)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(daemon_name, network_name) DO UPDATE SET
                ipv4_address = excluded.ipv4_address,
                interface_name = excluded.interface_name
        """,
            (daemon_name, network_name, ipv4_address, interface_name),
        )
        self.conn.commit()

    def get_networks(self, daemon_name: str) -> list[dict[str, Any]]:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT n.*, dn.ipv4_address, dn.interface_name
            FROM networks n
            JOIN daemon_networks dn ON n.name = dn.network_name
            WHERE dn.daemon_name = ?
        """,
            (daemon_name,),
        )
        return self._rows_to_list(cursor.fetchall())

    def remove_network(self, daemon_name: str, network_name: str) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            "DELETE FROM daemon_networks WHERE daemon_name = ? AND network_name = ?", (daemon_name, network_name)
        )
        self.conn.commit()

    def remove_all_networks(self, daemon_name: str) -> None:
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM daemon_networks WHERE daemon_name = ?", (daemon_name,))
        self.conn.commit()

    def list_networks(self, topology_name: str | None = None) -> list[dict[str, Any]]:
        cursor = self.conn.cursor()
        if topology_name:
            cursor.execute(
                """
                SELECT dn.* FROM daemon_networks dn
                JOIN daemons d ON dn.daemon_name = d.name
                WHERE d.topology_name = ?
            """,
                (topology_name,),
            )
        else:
            cursor.execute("SELECT * FROM daemon_networks")
        return self._rows_to_list(cursor.fetchall())
