"""Helpers for the live suites, which run against a running lab stack on the lab host (or through its Docker socket).

    NTT_LIVE=1 NTT_API=http://localhost:5010 NTT_BACKEND=docker pytest services/api-container/tests/live -m live
    NTT_LIVE=1 NTT_API=http://localhost:5010 NTT_BACKEND=containerlab pytest services/api-container/tests/live -m live

NTT_BACKEND names the backend the stack runs (checked against GET /info) and selects the documented differences
(restart policy, labels, environment). NTT_KEEP=1 leaves the lab running. Every test id starts with the id of its
parity-matrix row (docs/containerlab.md, docs/validation/backend-parity.md).
"""

import os
import time
from collections.abc import Callable
from typing import Any, cast

import docker
import requests

API = os.environ.get("NTT_API", "http://localhost:5010")
BACKEND = os.environ.get("NTT_BACKEND", "docker")
TOPO = "parity"
MGMT = "netstream_lab_builder_network"
LIVE = os.environ.get("NTT_LIVE") == "1"


def call(method: str, path: str, **kwargs: Any) -> requests.Response:
    return requests.request(method, f"{API}{path}", timeout=kwargs.pop("timeout", 300), **kwargs)


def ok(method: str, path: str, **kwargs: Any) -> Any:
    response = call(method, path, **kwargs)
    assert response.status_code < 300, f"{method} {path} -> {response.status_code} {response.text[:400]}"
    return response.json() if response.content else None


def poll(fn: Callable[[], Any], timeout: float = 120, every: float = 2, what: str = "condition") -> Any:
    deadline = time.time() + timeout
    last: Any = None
    while time.time() < deadline:
        try:
            last = fn()
            if last:
                return last
        except (requests.RequestException, docker.errors.DockerException, AssertionError) as e:
            last = e
        time.sleep(every)
    raise AssertionError(f"timeout waiting for {what}; last={last!r}")


def output_text(output: Any) -> str:
    """Docker exec output (bytes unless demuxed) as text."""
    return cast(bytes, output).decode(errors="replace")


def dexec(name: str, cmd: str) -> tuple[int, str]:
    result = docker.from_env().containers.get(name).exec_run(["sh", "-c", cmd])
    return int(result.exit_code or 0), output_text(result.output)


def image_tag(container: Any) -> str:
    return str(container.image.tags[0]) if container.image and container.image.tags else ""
