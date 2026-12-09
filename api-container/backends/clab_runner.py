"""
Runs containerlab. The manager is itself a container with no containerlab binary and no business holding root, so each
operation is a short-lived privileged container of the pinned ``ghcr.io/srl-labs/clab`` image, started through the
Docker socket the manager already has (DESIGN.md 2.8, option R1).

Findings from the lab host that shape the invocation (docs/validation/containerlab-prototype.md):
  * the image has no entrypoint, so the command starts with ``containerlab``;
  * the lab directory is mounted at the same absolute path as on the host and in the manager, because bind sources in
    a topology file are host paths as the Docker daemon sees them;
  * ``/etc/hosts`` and ``/var/lib/docker/containers`` are deliberately not mounted: containerlab then edits only the
    runner's own /etc/hosts, and the host path is not where Docker keeps containers on every install.
"""

import logging
from dataclasses import dataclass
from typing import Protocol

import docker
from docker import DockerClient

logger = logging.getLogger("container-api")

RUNNER_LABEL = "ntt.clab-runner"


@dataclass(frozen=True)
class RunResult:
    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    @property
    def tail(self) -> str:
        """The last lines of output, for an error message."""
        text = (self.stderr or self.stdout).strip()
        return "\n".join(text.splitlines()[-15:])


class ClabRunner(Protocol):
    def run(self, args: list[str], *, workdir: str, timeout: float = 300) -> RunResult:
        """Run ``containerlab <args>`` with workdir as the current directory."""

    def remove_tree(self, path: str, *, timeout: float = 120) -> RunResult:
        """Remove a directory containerlab wrote (as root) under the lab directory."""


class EphemeralContainerRunner:
    """Starts the clab image per call (R1)."""

    def __init__(self, client: DockerClient, image: str, labs_dir: str) -> None:
        self.client = client
        self.image = image
        self.labs_dir = labs_dir

    def run(self, args: list[str], *, workdir: str, timeout: float = 300) -> RunResult:
        volumes = {
            "/var/run/docker.sock": {"bind": "/var/run/docker.sock", "mode": "rw"},
            "/var/run/netns": {"bind": "/var/run/netns", "mode": "rw"},
            self.labs_dir: {"bind": self.labs_dir, "mode": "rw"},
        }
        return self._start(["containerlab", *args], workdir, volumes, timeout, host_access=True)

    def remove_tree(self, path: str, *, timeout: float = 120) -> RunResult:
        """containerlab writes the lab directory as root, so the manager removes it the way containerlab ran: in a
        short-lived container of the same image with only the lab directory mounted."""
        volumes = {self.labs_dir: {"bind": self.labs_dir, "mode": "rw"}}
        return self._start(["rm", "-rf", path], self.labs_dir, volumes, timeout, host_access=False)

    def _start(
        self, command: list[str], workdir: str, volumes: dict[str, dict[str, str]], timeout: float, *, host_access: bool
    ) -> RunResult:
        logger.info(f"[ClabRunner] {' '.join(command)} (in {workdir})")
        container = self.client.containers.run(
            self.image,
            command=command,
            detach=True,
            privileged=host_access,
            pid_mode="host" if host_access else None,
            network_mode="host" if host_access else "none",
            volumes=volumes,
            working_dir=workdir,
            labels={RUNNER_LABEL: "true"},
        )
        try:
            status = container.wait(timeout=timeout)
            stdout = container.logs(stdout=True, stderr=False).decode(errors="replace")
            stderr = container.logs(stdout=False, stderr=True).decode(errors="replace")
            return RunResult(int(status.get("StatusCode", 1)), stdout, stderr)
        except Exception as e:
            logger.error(f"[ClabRunner] runner failed or timed out: {e}")
            try:
                container.kill()
            except docker.errors.APIError:
                pass
            return RunResult(124, "", f"runner failed: {e}")
        finally:
            try:
                container.remove(force=True)
            except docker.errors.APIError as e:
                logger.warning(f"[ClabRunner] could not remove runner container: {e}")
