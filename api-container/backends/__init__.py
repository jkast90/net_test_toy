"""Topology backends: how the lab's nodes are created and wired."""

import logging
import os
from collections.abc import Callable

from docker import DockerClient

from ..core.database import Database
from .base import TopologyBackend
from .clab_backend import ContainerlabBackend
from .clab_runner import EphemeralContainerRunner
from .docker_backend import DockerBackend

logger = logging.getLogger("container-api")

DEFAULT_BACKEND = "docker"
DEFAULT_CLAB_VERSION = "0.83.0"
DEFAULT_LABS_DIR = "/srv/ntt/labs"

__all__ = ["DEFAULT_BACKEND", "ContainerlabBackend", "DockerBackend", "TopologyBackend", "create_backend"]


def create_backend(
    client: DockerClient, db: Database, next_port: Callable[..., int], name: str | None = None
) -> TopologyBackend:
    """The backend named by TOPOLOGY_BACKEND (default docker).

    containerlab reads NTT_LABS_DIR (where topology files and lab directories live, mounted at the same path in
    the manager and the runner), CLAB_VERSION and CLAB_RUNNER_IMAGE (default ghcr.io/srl-labs/clab:<version>).
    """
    chosen = (name or os.getenv("TOPOLOGY_BACKEND") or DEFAULT_BACKEND).strip().lower()
    if chosen == "docker":
        return DockerBackend(client, db, next_port)
    if chosen == "containerlab":
        version = os.getenv("CLAB_VERSION", DEFAULT_CLAB_VERSION)
        labs_dir = os.getenv("NTT_LABS_DIR", DEFAULT_LABS_DIR)
        image = os.getenv("CLAB_RUNNER_IMAGE", f"ghcr.io/srl-labs/clab:{version}")
        runner = EphemeralContainerRunner(client, image, labs_dir)
        return ContainerlabBackend(
            client,
            db,
            next_port,
            runner,
            labs_dir,
            version=version,
            container_api_url=os.getenv("CLAB_CONTAINER_API_URL", "http://container-manager:5000"),
        )
    raise ValueError(f"Unknown TOPOLOGY_BACKEND '{chosen}' (expected docker or containerlab)")
