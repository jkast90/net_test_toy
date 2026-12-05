"""Topology backends: how the lab's nodes are created and wired."""

import logging
import os
from collections.abc import Callable

from docker import DockerClient

from ..core.database import Database
from .base import TopologyBackend
from .docker_backend import DockerBackend

logger = logging.getLogger("container-api")

DEFAULT_BACKEND = "docker"

__all__ = ["DEFAULT_BACKEND", "DockerBackend", "TopologyBackend", "create_backend"]


def create_backend(
    client: DockerClient, db: Database, next_port: Callable[..., int], name: str | None = None
) -> TopologyBackend:
    """The backend named by TOPOLOGY_BACKEND (default docker)."""
    chosen = (name or os.getenv("TOPOLOGY_BACKEND") or DEFAULT_BACKEND).strip().lower()
    if chosen == "docker":
        return DockerBackend(client, db, next_port)
    raise ValueError(f"Unknown TOPOLOGY_BACKEND '{chosen}' (expected docker)")
