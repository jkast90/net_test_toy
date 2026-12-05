"""
The topology backend seam.

A backend creates, wires and removes the lab nodes (daemon and host containers) and the networks between them. The
managers keep everything else: the database, the REST surface, and the in-container configuration (addresses, GRE,
IPsec, BGP, routes, NetFlow), which is done with Docker exec and the daemons' own APIs whichever backend made the
nodes. Lab nodes are ordinary Docker containers with the same names, labels and published ports either way.

Structural fields that read paths and the UI rely on stay stable across backends: container name == node name, the
``netstream.*`` labels, the published API ports, and the management network.
"""

from typing import Any, Literal, Protocol

NodeKind = Literal["daemon", "host"]


class TopologyBackend(Protocol):
    """What the topology manager asks of the backend that builds the lab."""

    name: str

    def info(self) -> dict[str, Any]:
        """What GET /info reports about the backend."""

    # Topology level: each appends to the results dict the manager returns to the API caller.
    def materialize(self, topology_name: str, results: dict[str, Any], *, force_recreate: bool = False) -> None:
        """Create the topology's networks and nodes and wire them (standup steps 1 to 4).

        The Docker backend always recreates every node; the containerlab backend converges the running lab and
        recreates everything only with force_recreate."""

    def ensure_started(self, topology_name: str) -> None:
        """Every node of the topology is running (standup step 5)."""

    def teardown(self, topology_name: str, results: dict[str, Any]) -> None:
        """Remove the topology's nodes and networks. The definition stays in the database."""

    def pause(self, topology_name: str, results: dict[str, Any]) -> None:
        """Stop the topology's nodes. They and their definitions stay."""

    def purge(self, topology_name: str) -> None:
        """Remove what the backend keeps outside the database for a topology that is being deleted (after
        teardown). Raises HTTPException when it cannot."""

    # Per node. Hooks return None / False when the manager should use its built-in Docker code for the operation.
    owns_wiring: bool
    """True when the backend, not Docker, attaches nodes to data networks (the managers then skip their own
    connect/disconnect code)."""

    def network_options(self, name: str, driver: str) -> dict[str, str] | None:
        """Extra Docker driver options for a new network (a stable bridge name), or None."""

    def create_node(self, kind: NodeKind, spec: dict[str, Any]) -> dict[str, Any] | None:
        """Create a node whose definition is not in the database yet. Returns {"id": ...} or None (Docker path)."""

    def ensure_node(self, kind: NodeKind, name: str) -> bool:
        """Bring a defined node's container up (create or start) and wire it. False: use the Docker path."""

    def remove_node(self, kind: NodeKind, name: str, *, delete_definition: bool) -> bool:
        """Remove a node's container (and its links). False: use the Docker path."""

    def attach(self, container_name: str, network_name: str, ipv4_address: str | None) -> dict[str, Any] | None:
        """Attach a node to a data network. None: use the Docker path."""

    def detach(self, container_name: str, network_name: str) -> dict[str, Any] | None:
        """Detach a node from a data network. None: use the Docker path."""

    def sync_wiring(self, node_name: str) -> None:
        """Converge the lab to the database before the manager applies the node's in-container configuration."""

    def network_members(self, network_name: str) -> list[str]:
        """Nodes wired to a network that Docker does not list as its containers (data networks of the lab)."""

    def data_networks(self, container_name: str) -> list[dict[str, Any]]:
        """The data networks a node is wired to that Docker does not know about: [{name, ips, ifname}]."""

    # Taps
    def create_tap(self, tap: dict[str, Any]) -> dict[str, Any] | None:
        """Create (or reactivate) a NetFlow tap. None: use the Docker path."""

    def delete_tap(self, container_name: str, network_name: str) -> dict[str, Any] | None:
        """Delete a tap. None: use the Docker path."""

    def set_tap_active(self, container_name: str, network_name: str, active: bool) -> dict[str, Any] | None:
        """Start or stop a tap. None: use the Docker path."""

    # Health
    def reconcile_active(self) -> None:
        """Converge the active topology's lab to the database (boot and every 30 seconds). No-op for Docker."""
