"""The runner container: how containerlab is started through the Docker socket."""

import importlib
from types import SimpleNamespace
from typing import Any

import pytest

pytestmark = pytest.mark.usefixtures("app_module")


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


class FakeRunContainer:
    def __init__(self, status: int = 0, wait_error: Exception | None = None) -> None:
        self.status = status
        self.wait_error = wait_error
        self.killed = False
        self.removed = False

    def wait(self, timeout: float) -> dict[str, int]:
        if self.wait_error:
            raise self.wait_error
        return {"StatusCode": self.status}

    def logs(self, stdout: bool, stderr: bool) -> bytes:
        return b"out line\n" if stdout else b"err 1\nerr 2\n"

    def kill(self) -> None:
        self.killed = True

    def remove(self, force: bool = False) -> None:
        self.removed = True


def runner_with(container: FakeRunContainer) -> tuple[Any, dict[str, Any]]:
    seen: dict[str, Any] = {}

    def run(image: str, **kwargs: Any) -> FakeRunContainer:
        seen["image"] = image
        seen.update(kwargs)
        return container

    client = SimpleNamespace(containers=SimpleNamespace(run=run))
    return load("backends.clab_runner").EphemeralContainerRunner(
        client, "ghcr.io/srl-labs/clab:0.83.0", "/srv/ntt/labs"
    ), seen


def test_runs_containerlab_in_a_privileged_host_namespace_container() -> None:
    container = FakeRunContainer()
    runner, seen = runner_with(container)
    result = runner.run(["deploy", "-t", "x.clab.yml"], workdir="/srv/ntt/labs/ntt_lab1")
    assert seen["command"] == ["containerlab", "deploy", "-t", "x.clab.yml"]  # the image has no entrypoint
    assert seen["image"] == "ghcr.io/srl-labs/clab:0.83.0"
    assert (seen["privileged"], seen["pid_mode"], seen["network_mode"]) == (True, "host", "host")
    assert seen["working_dir"] == "/srv/ntt/labs/ntt_lab1"
    assert seen["volumes"]["/srv/ntt/labs"] == {"bind": "/srv/ntt/labs", "mode": "rw"}
    assert "/etc/hosts" not in seen["volumes"] and "/var/lib/docker/containers" not in seen["volumes"]
    assert result.ok and result.stdout == "out line\n"
    assert container.removed


def test_a_failure_carries_the_tail_of_stderr() -> None:
    runner, _ = runner_with(FakeRunContainer(status=1))
    result = runner.run(["deploy"], workdir="/srv/ntt/labs")
    assert not result.ok and result.exit_code == 1
    assert result.tail == "err 1\nerr 2"


def test_a_timeout_kills_and_removes_the_runner() -> None:
    container = FakeRunContainer(wait_error=TimeoutError("too slow"))
    runner, _ = runner_with(container)
    result = runner.run(["deploy"], workdir="/srv/ntt/labs", timeout=1)
    assert result.exit_code == 124 and "too slow" in result.stderr
    assert container.killed and container.removed


def test_remove_tree_runs_rm_in_the_image_with_only_the_lab_directory() -> None:
    container = FakeRunContainer()
    runner, seen = runner_with(container)
    result = runner.remove_tree("/srv/ntt/labs/ntt_lab1")
    assert result.ok and container.removed
    assert seen["command"] == ["rm", "-rf", "/srv/ntt/labs/ntt_lab1"]
    assert seen["volumes"] == {"/srv/ntt/labs": {"bind": "/srv/ntt/labs", "mode": "rw"}}
    assert (seen["privileged"], seen["network_mode"]) == (False, "none")


def test_remove_tree_failure_carries_stderr() -> None:
    runner, _ = runner_with(FakeRunContainer(status=1))
    result = runner.remove_tree("/srv/ntt/labs/ntt_lab1")
    assert not result.ok and result.tail == "err 1\nerr 2"
