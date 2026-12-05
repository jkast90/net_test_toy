"""
Containerlab backend state: the interface each node has on each data network, and what was last applied.

An allocation is made once per (topology, node, network) and kept while the attachment exists, so a node's
interface names (eth1..N) and the bridge-side veth ends (l<id>) are stable from one rendered topology file to the
next. The id is AUTOINCREMENT, so a host-side name is never reused by another attachment.
"""

import logging
import sqlite3
from typing import Any

logger = logging.getLogger(__name__)


class ClabRepository:
    """Repository for endpoint_allocations and clab_lab_state."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def allocate(self, topology_name: str, node_name: str, network_name: str, via: str = "clab") -> dict[str, Any]:
        """The allocation for the attachment, made on first use (lowest free ethN, N >= 1, for the node)."""
        existing = self.get(topology_name, node_name, network_name)
        if existing:
            return existing
        taken = {a["ifname"] for a in self.list_for_node(topology_name, node_name)}
        number = 1
        while f"eth{number}" in taken:
            number += 1
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT INTO endpoint_allocations (topology_name, node_name, network_name, ifname, via) "
            "VALUES (?, ?, ?, ?, ?)",
            (topology_name, node_name, network_name, f"eth{number}", via),
        )
        allocation_id = cursor.lastrowid
        host_ifname = f"l{allocation_id}" if via == "clab" else None
        cursor.execute("UPDATE endpoint_allocations SET host_ifname = ? WHERE id = ?", (host_ifname, allocation_id))
        self.conn.commit()
        allocation = self.get(topology_name, node_name, network_name)
        if allocation is None:
            raise RuntimeError("allocation vanished after insert")
        return allocation

    def get(self, topology_name: str, node_name: str, network_name: str) -> dict[str, Any] | None:
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT * FROM endpoint_allocations WHERE topology_name = ? AND node_name = ? AND network_name = ?",
            (topology_name, node_name, network_name),
        )
        row = cursor.fetchone()
        return dict(row) if row else None

    def list_for_topology(self, topology_name: str) -> list[dict[str, Any]]:
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM endpoint_allocations WHERE topology_name = ? ORDER BY id", (topology_name,))
        return [dict(row) for row in cursor.fetchall()]

    def list_for_node(self, topology_name: str, node_name: str) -> list[dict[str, Any]]:
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT * FROM endpoint_allocations WHERE topology_name = ? AND node_name = ? ORDER BY id",
            (topology_name, node_name),
        )
        return [dict(row) for row in cursor.fetchall()]

    def list_for_network(self, topology_name: str, network_name: str) -> list[dict[str, Any]]:
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT * FROM endpoint_allocations WHERE topology_name = ? AND network_name = ? ORDER BY id",
            (topology_name, network_name),
        )
        return [dict(row) for row in cursor.fetchall()]

    def release(self, topology_name: str, node_name: str, network_name: str) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            "DELETE FROM endpoint_allocations WHERE topology_name = ? AND node_name = ? AND network_name = ?",
            (topology_name, node_name, network_name),
        )
        self.conn.commit()

    def release_node(self, topology_name: str, node_name: str) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            "DELETE FROM endpoint_allocations WHERE topology_name = ? AND node_name = ?", (topology_name, node_name)
        )
        self.conn.commit()

    # -- lab state ------------------------------------------------------------------------------------------------

    def get_state(self, topology_name: str) -> dict[str, Any] | None:
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM clab_lab_state WHERE topology_name = ?", (topology_name,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def set_state(
        self,
        topology_name: str,
        lab_name: str,
        topo_sha256: str | None,
        last_plan: str | None = None,
        last_error: str | None = None,
    ) -> None:
        """Record an apply: a hash with no error, or an error (which clears the hash so the next apply retries)."""
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO clab_lab_state (topology_name, lab_name, topo_sha256, applied_at, last_plan, last_error)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP, ?, ?)
            ON CONFLICT(topology_name) DO UPDATE SET
                lab_name = excluded.lab_name,
                topo_sha256 = excluded.topo_sha256,
                applied_at = excluded.applied_at,
                last_plan = excluded.last_plan,
                last_error = excluded.last_error
        """,
            (topology_name, lab_name, topo_sha256, last_plan, last_error),
        )
        self.conn.commit()

    def clear_state(self, topology_name: str) -> None:
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM clab_lab_state WHERE topology_name = ?", (topology_name,))
        self.conn.commit()
