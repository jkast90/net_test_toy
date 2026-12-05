import importlib
import os
import signal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

exabgp_manager = importlib.import_module("api-routing.exabgp.exabgp_manager")
exabgp_http_api = importlib.import_module("api-routing.exabgp.exabgp_http_api")

CONFIG = """\
neighbor 192.0.2.1 {
    router-id 192.0.2.254;
    peer-as 65001;
    local-as 65002;
    description "edge";
}
neighbor 192.0.2.2 {
    peer-as 65003;
    local-as 65002;
    shutdown;
}
"""


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    path = tmp_path / "exabgp.conf"
    path.write_text(CONFIG)
    return path


@pytest.fixture
def manager(config_file: Path) -> Any:
    return exabgp_manager.ExaBGPManager(asn=65002, router_id="192.0.2.254", config_path=str(config_file))


# --- command formatting (ExaBGP reads commands from our stdout) -----------------------


def test_advertise_route_writes_announce_command(manager: Any, capsys: pytest.CaptureFixture[str]) -> None:
    manager.advertise_route("198.51.100.0", "24", next_hop="192.0.2.1", community="65000:1 65000:2", med=50)
    assert capsys.readouterr().out == (
        "announce route 198.51.100.0/24 next-hop 192.0.2.1 community [65000:1,65000:2] med 50\n"
    )


def test_advertise_route_with_as_path_only(manager: Any, capsys: pytest.CaptureFixture[str]) -> None:
    manager.advertise_route("198.51.100.0", "24", as_path="65001 65002")
    assert capsys.readouterr().out == "announce route 198.51.100.0/24 as-path [65001,65002]\n"


def test_advertise_route_zero_med_is_kept(manager: Any, capsys: pytest.CaptureFixture[str]) -> None:
    manager.advertise_route("10.0.0.0", "8", next_hop="self", med=0)
    assert capsys.readouterr().out == "announce route 10.0.0.0/8 next-hop self med 0\n"


def test_withdraw_route_writes_withdraw_command(manager: Any, capsys: pytest.CaptureFixture[str]) -> None:
    manager.withdraw_route("198.51.100.0", "24")
    assert capsys.readouterr().out == "withdraw route 198.51.100.0/24\n"


# --- static answers ---------------------------------------------------------------------


def test_config_based_features_are_not_implemented(manager: Any) -> None:
    with pytest.raises(NotImplementedError):
        manager.create_or_update_policy("P", object())
    with pytest.raises(NotImplementedError):
        manager.delete_policy("P")
    with pytest.raises(NotImplementedError):
        manager.create_or_update_prefix_list("L", object())
    with pytest.raises(NotImplementedError):
        manager.delete_prefix_list("L")
    with pytest.raises(NotImplementedError):
        manager.configure_neighbor("192.0.2.1", 65001, 65002)


def test_static_listings(manager: Any) -> None:
    assert manager.list_route_maps() == []
    assert manager.list_prefix_lists() == []
    assert manager.get_neighbor_routes("192.0.2.1") == {"advertised": [], "received": []}
    assert manager.get_route_status("198.51.100.0", "24") == "ExaBGP route status not available"
    assert manager.save_config() == "ExaBGP uses file-based configuration"


# --- config edits ------------------------------------------------------------------------


def test_delete_neighbor_removes_only_that_block(
    manager: Any, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manager, "_reload_config", lambda: None, raising=False)
    manager.delete_neighbor("192.0.2.1")
    text = config_file.read_text()
    assert "192.0.2.1" not in text
    assert "neighbor 192.0.2.2 {" in text


def test_shut_down_neighbor_adds_shutdown_and_reloads(
    manager: Any, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloads: list[str] = []
    monkeypatch.setattr(manager, "_reload_exabgp", lambda: reloads.append("reload"))
    manager.shut_down_neighbor("192.0.2.1")
    first_block = config_file.read_text().split("neighbor 192.0.2.2")[0]
    assert "    shutdown;" in first_block
    assert reloads == ["reload"]


def test_bring_up_neighbor_removes_shutdown(manager: Any, config_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(manager, "_reload_exabgp", lambda: None)
    manager.bring_up_neighbor("192.0.2.2", 65003)
    assert "shutdown;" not in config_file.read_text()


def test_missing_config_raises(tmp_path: Path) -> None:
    mgr = exabgp_manager.ExaBGPManager(asn=1, router_id="1.1.1.1", config_path=str(tmp_path / "missing.conf"))
    with pytest.raises(Exception, match="Failed to read config"):
        mgr.shut_down_neighbor("192.0.2.1")


def test_reload_signals_the_pid_from_the_environment(manager: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, int]] = []
    monkeypatch.setenv("EXABGP_PID", "4242")
    monkeypatch.setattr(os, "kill", lambda pid, sig: sent.append((pid, sig)))
    manager._reload_exabgp()
    assert sent == [(4242, signal.SIGUSR1)]


def test_pid_file_is_used_without_the_environment(
    manager: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EXABGP_PID", raising=False)
    manager.pid_file = str(tmp_path / "pid")
    (tmp_path / "pid").write_text("77\n")
    assert manager._get_exabgp_pid() == 77
    manager.pid_file = str(tmp_path / "nope")
    with pytest.raises(Exception, match="Cannot determine ExaBGP PID"):
        manager._get_exabgp_pid()


# --- ExaBGP HTTP API -----------------------------------------------------------------------


@pytest.fixture
def client(config_file: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(exabgp_http_api, "CONFIG_PATH", str(config_file))
    exabgp_http_api.neighbor_uptimes.clear()
    return TestClient(exabgp_http_api.app)


def test_http_neighbors_are_parsed_from_the_config(client: TestClient) -> None:
    body = client.get("/neighbors").json()
    first, second = body["neighbors"]
    assert first["neighbor_ip"] == "192.0.2.1"
    assert (first["remote_as"], first["local_as"]) == (65001, 65002)
    assert first["description"] == "edge"
    assert first["router_id"] == "192.0.2.254"
    assert first["state"] == "Unknown"
    assert first["admin_shutdown"] is False
    assert second["state"] == "Shutdown"
    assert second["admin_shutdown"] is True
    assert second["router_id"] == ""


def test_http_neighbor_uptime_marks_it_established(client: TestClient) -> None:
    exabgp_http_api.neighbor_uptimes["192.0.2.1"] = exabgp_http_api.time.time() - 125
    first = client.get("/neighbors").json()["neighbors"][0]
    assert first["state"] == "Established"
    assert first["uptime_str"] in ("02:05", "02:06")


def test_http_neighbors_without_a_config_is_500(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(exabgp_http_api, "CONFIG_PATH", "/nonexistent/exabgp.conf")
    resp = client.get("/neighbors")
    assert resp.status_code == 500
    assert "Failed to read config" in resp.json()["detail"]


def test_http_command_is_echoed_to_stdout(client: TestClient, capsys: pytest.CaptureFixture[str]) -> None:
    resp = client.post("/", data={"command": "announce route 10.0.0.0/8 next-hop self"})
    assert resp.status_code == 200
    assert resp.text == "announce route 10.0.0.0/8 next-hop self\n"
    assert capsys.readouterr().out == "announce route 10.0.0.0/8 next-hop self\n"


def test_http_command_requires_the_form_field(client: TestClient) -> None:
    assert client.post("/", data={}).status_code == 422


def test_http_unknown_route_is_404(client: TestClient) -> None:
    assert client.get("/nope").status_code == 404


def test_http_disable_and_enable_edit_the_config(
    client: TestClient, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloads: list[str] = []
    monkeypatch.setattr(exabgp_http_api, "reload_exabgp", lambda: reloads.append("x"))
    resp = client.post("/neighbor/192.0.2.1/disable")
    assert resp.status_code == 200
    assert "disabled" in resp.text
    assert "shutdown;" in config_file.read_text().split("neighbor 192.0.2.2")[0]
    resp = client.post("/neighbor/192.0.2.2/enable")
    assert resp.status_code == 200
    assert "shutdown;" not in config_file.read_text().split("neighbor 192.0.2.2")[1]
    assert reloads == ["x", "x"]


def test_http_get_exabgp_pid(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(exabgp_http_api, "PID_ENV", "99")
    assert exabgp_http_api.get_exabgp_pid() == 99
    monkeypatch.setattr(exabgp_http_api, "PID_ENV", None)
    monkeypatch.setattr(exabgp_http_api, "PID_FILE", str(tmp_path / "missing"))
    with pytest.raises(exabgp_http_api.HTTPException) as exc:
        exabgp_http_api.get_exabgp_pid()
    assert exc.value.status_code == 500


def test_format_uptime_bands() -> None:
    assert exabgp_http_api.format_uptime(0) == "00:00:00"
    assert exabgp_http_api.format_uptime(65) == "01:05"
    assert exabgp_http_api.format_uptime(3661) == "01:01:01"
    assert exabgp_http_api.format_uptime(2 * 86400 + 3600 + 60) == "2d 1h 1m"
