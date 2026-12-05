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
    def materialize(self, topology_name: str, results: dict[str, Any]) -> None:
        """Create the topology's networks and nodes and wire them (standup steps 1 to 4)."""

    def ensure_started(self, topology_name: str) -> None:
        """Every node of the topology is running (standup step 5)."""

    def teardown(self, topology_name: str, results: dict[str, Any]) -> None:
        """Remove the topology's nodes and networks. The definition stays in the database."""

    def pause(self, topology_name: str, results: dict[str, Any]) -> None:
        """Stop the topology's nodes. They and their definitions stay."""

    # Per node. Each returns None when the manager should use its built-in Docker code for the operation, or
    # the API response when the backend did it.
    def ensure_node(self, kind: NodeKind, name: str) -> dict[str, Any] | None:
        """Create the container for a defined node, or start it."""

    def remove_node(self, kind: NodeKind, name: str, *, delete_definition: bool) -> dict[str, Any] | None:
        """Remove the node's container; the definition stays unless delete_definition."""

    def set_attachment(
        self, container_name: str, network_name: str, ipv4_address: str | None, *, present: bool
    ) -> dict[str, Any] | None:
        """Attach a node to, or detach it from, a data network."""
