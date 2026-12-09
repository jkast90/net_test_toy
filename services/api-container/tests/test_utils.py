"""The utils helpers, with a faked Docker network and a tmp database."""

import importlib
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

# Every test needs the app imported first (with Docker faked and the database in a tmp dir):
# the package has an import cycle that only resolves when core.container_api is loaded first.
pytestmark = pytest.mark.usefixtures("app_module")


def load(name: str) -> Any:
    return importlib.import_module(f"api-container.{name}")


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Any]:
    database = load("core.database").Database(str(tmp_path / "t.db"))
    yield database
    database.close()


def monitoring_container(make_container: Callable[..., Any]) -> Any:
    ports: dict[str, Any] = {
        "5002/tcp": [{"HostPort": "5002"}],
        "11019/tcp": [{"HostPort": "11019"}],
        "2055/udp": [{"HostPort": "2055"}],
    }
    return make_container("netstream-monitoring", attrs={"NetworkSettings": {"Ports": ports}})


def test_discover_monitoring_services_finds_nothing(fake_client: Any) -> None:
    info = load("utils").discover_monitoring_services(fake_client, "localhost")
    assert info == {"url": None, "bmp_tcp_port": None, "netflow_udp_port": None}


def test_discover_monitoring_services_reads_ports(fake_client: Any, make_container: Callable[..., Any]) -> None:
    fake_client.containers.items = [make_container("other"), monitoring_container(make_container)]
    info = load("utils").discover_monitoring_services(fake_client, "localhost")
    assert info == {"url": "http://netstream-monitoring:5002", "bmp_tcp_port": 11019, "netflow_udp_port": 2055}


def raise_docker_down() -> list[Any]:
    raise RuntimeError("docker is down")


def test_discover_monitoring_services_returns_none_on_failure() -> None:
    broken = SimpleNamespace(containers=SimpleNamespace(list=raise_docker_down))
    assert load("utils").discover_monitoring_services(broken, "localhost") is None


def test_container_utils_next_port_skips_used_and_blocked_ports(
    fake_client: Any, make_container: Callable[..., Any], db: Any
) -> None:
    used = make_container("a", attrs={"NetworkSettings": {"Ports": {"6001/tcp": [{"HostPort": "6001"}]}}})
    fake_client.containers.items = [used]
    container_utils = load("managers.utils").ContainerUtils(fake_client, db)
    assert container_utils.get_next_available_port() == 6002


def test_container_utils_next_port_exhausted(fake_client: Any, tmp_path: Path) -> None:
    container_utils = load("managers.utils").ContainerUtils(fake_client, db)
    with pytest.raises(HTTPException) as caught:
        container_utils.get_next_available_port(start_port=6000, end_port=6001)
    assert caught.value.status_code == 500


def test_as_text_decodes_exec_output() -> None:
    assert load("managers.base").as_text(b"hello") == "hello"


def test_stdout_text_reads_demuxed_stdout() -> None:
    assert load("managers.base").stdout_text((b"out", b"err")) == "out"
    assert load("managers.base").stdout_text((None, b"err")) == ""


def test_database_starts_empty(db: Any) -> None:
    assert db.list_daemons() == []
    assert db.list_hosts() == []
