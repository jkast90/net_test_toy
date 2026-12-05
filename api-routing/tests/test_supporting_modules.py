import asyncio
import importlib
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

route_monitor = importlib.import_module("api-routing.gobgp.route_monitor")
event_handler = importlib.import_module("api-routing.gobgp.event_handler")
ws_module = importlib.import_module("api-routing.common.websocket_manager")
host_manager = importlib.import_module("api-routing.hosts.host_manager")
netflow_manager = importlib.import_module("api-routing.netflow_manager")
netflow_control = importlib.import_module("api-routing.netflow_control")
route_installer = importlib.import_module("api-routing.gobgp.route_installer")
gobgp_connection = importlib.import_module("api-routing.gobgp.connection_manager")


# --- route_monitor -----------------------------------------------------------------------


def criteria(match_type: Any, pattern: str) -> Any:
    return route_monitor.RouteCriteria(name="c", match_type=match_type, pattern=pattern)


def test_prefix_criteria_exact_subnet_and_regex() -> None:
    prefix = route_monitor.MatchType.PREFIX
    assert criteria(prefix, "10.0.0.0/24").matches({"prefix": "10.0.0.0/24"})
    assert criteria(prefix, "10.0.0.0/8").matches({"prefix": "10.1.2.0/24"})
    assert not criteria(prefix, "10.1.0.0/16").matches({"prefix": "10.0.0.0/8"})
    assert criteria(prefix, r"198\.51\..*").matches({"prefix": "198.51.100.0"})
    assert not criteria(prefix, "10.0.0.0/8").matches({"prefix": "2001:db8::/32"})


def test_as_path_community_and_next_hop_criteria() -> None:
    assert criteria(route_monitor.MatchType.AS_PATH, "64512").matches({"prefix": "x", "as_path": [65001, 64512]})
    assert criteria(route_monitor.MatchType.AS_PATH, "64512").matches({"attributes": {"as_path": ["64512"]}})
    assert not criteria(route_monitor.MatchType.AS_PATH, "^64512$").matches({"as_path": [65001, 64512]})
    assert criteria(route_monitor.MatchType.COMMUNITY, "65000:1").matches({"community": ["65000:1"]})
    assert criteria(route_monitor.MatchType.NEXT_HOP, r"^192\.0\.2\.").matches({"next_hop": "192.0.2.5"})
    assert not criteria(route_monitor.MatchType.NEXT_HOP, r"^192\.0\.2\.").matches(
        {"attributes": {"next_hop": "10.0.0.1"}}
    )


def test_policy_matches_all_or_any() -> None:
    first = criteria(route_monitor.MatchType.PREFIX, "10.0.0.0/8")
    second = criteria(route_monitor.MatchType.NEXT_HOP, "^1.1.1.1$")
    route = {"prefix": "10.0.0.0/24", "next_hop": "9.9.9.9"}
    action = route_monitor.RouteAction(route_monitor.ActionType.LOG, {})
    both = route_monitor.RoutePolicy(name="p", criteria=[first, second], actions=[action], match_all=True)
    either = route_monitor.RoutePolicy(name="p", criteria=[first, second], actions=[action], match_all=False)
    assert not both.matches(route)
    assert either.matches(route)
    both.enabled = False
    assert not both.matches({"prefix": "10.0.0.0/24", "next_hop": "1.1.1.1"})


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_reject_action_withdraws_the_route() -> None:
    gobgp = SimpleNamespace(asn=65003, calls=[])
    gobgp.withdraw_route = lambda prefix, cidr: gobgp.calls.append(("withdraw", prefix, cidr))
    action = route_monitor.RouteAction(route_monitor.ActionType.REJECT, {})
    result = run(action.execute({"prefix": "10.0.0.0/24"}, gobgp))
    assert result == {
        "action": "reject",
        "route": "10.0.0.0/24",
        "success": True,
        "message": "Route rejected and withdrawn",
    }
    assert gobgp.calls == [("withdraw", "10.0.0.0", "24")]


def test_prepend_as_action_readvertises_with_longer_path() -> None:
    advertised: list[tuple[Any, ...]] = []
    gobgp = SimpleNamespace(asn=65003)
    gobgp.advertise_route = lambda prefix, cidr, **kw: advertised.append((prefix, cidr, kw))
    route = {"prefix": "10.0.0.0/24", "next_hop": "192.0.2.1", "as_path": [65001], "community": ["65000:1"], "med": 7}
    action = route_monitor.RouteAction(route_monitor.ActionType.PREPEND_AS, {"count": 2})
    result = run(action.execute(route, gobgp))
    assert result["message"] == "Prepended AS 65003 x2"
    assert advertised == [
        ("10.0.0.0", "24", {"next_hop": "192.0.2.1", "as_path": "65003 65003 65001", "community": "65000:1", "med": 7})
    ]


def test_add_community_and_set_med_actions() -> None:
    advertised: list[dict[str, Any]] = []
    gobgp = SimpleNamespace(asn=1, advertise_route=lambda prefix, cidr, **kw: advertised.append(kw))
    route = {"prefix": "10.0.0.0/24", "community": ["65000:1"]}
    added = run(
        route_monitor.RouteAction(route_monitor.ActionType.ADD_COMMUNITY, {"community": "65000:2"}).execute(
            route, gobgp
        )
    )
    assert added["message"] == "Added community 65000:2 (total: 2)"
    assert advertised[0]["community"] == "65000:1 65000:2"
    run(route_monitor.RouteAction(route_monitor.ActionType.SET_MED, {"med": 99}).execute(route, gobgp))
    assert advertised[1]["med"] == 99


def test_generate_summary_requires_a_prefix() -> None:
    gobgp = SimpleNamespace(asn=65003)
    result = run(
        route_monitor.RouteAction(route_monitor.ActionType.GENERATE_SUMMARY, {}).execute(
            {"prefix": "10.0.0.0/24"}, gobgp
        )
    )
    assert result["success"] is False
    assert "summary_prefix parameter required" in result["error"]


def test_webhook_without_url_does_nothing() -> None:
    result = run(
        route_monitor.RouteAction(route_monitor.ActionType.WEBHOOK, {}).execute({"prefix": "10.0.0.0/24"}, None)
    )
    assert result["success"] is False


def test_monitor_checks_routes_against_policies() -> None:
    gobgp = SimpleNamespace(asn=1)
    monitor = route_monitor.RouteMonitor(gobgp)
    monitor.add_policy(
        route_monitor.RoutePolicy(
            name="tag",
            criteria=[criteria(route_monitor.MatchType.PREFIX, "10.0.0.0/8")],
            actions=[route_monitor.RouteAction(route_monitor.ActionType.ACCEPT, {})],
        )
    )
    assert monitor.get_policies() == [
        {"name": "tag", "enabled": True, "match_all": True, "criteria_count": 1, "actions_count": 1}
    ]
    results = run(monitor.check_route({"prefix": "10.1.0.0/16"}))
    assert results[0]["policy"] == "tag"
    assert results[0]["actions"][0]["message"] == "Route accepted"
    assert run(monitor.check_route({"prefix": "172.16.0.0/12"})) == []
    monitor.remove_policy("tag")
    assert monitor.get_policies() == []
    monitor.stop()
    assert monitor.running is False


# --- event handler -----------------------------------------------------------------------


def test_event_manager_filters_and_dispatches(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = event_handler.EventWebhookManager()
    sent: list[tuple[str, dict[str, Any]]] = []
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(manager, "_send_webhook", lambda url, event: sent.append((url, event)))

    def callback(event: dict[str, Any]) -> None:
        seen.append(event)

    manager.add_webhook("http://a/hook", peer_filter="192.0.2.1")
    manager.add_webhook("http://b/hook", events=["table"])
    manager.add_webhook("http://c/hook", enabled=False)
    manager.add_callback(callback)

    manager.handle_event({"type": "peer", "peer": {"address": "192.0.2.1"}})
    manager.handle_event({"type": "peer", "peer": {"address": "192.0.2.9"}})
    manager.handle_event({"type": "table", "paths": []})
    manager.handle_event({})

    assert [url for url, _ in sent] == ["http://a/hook", "http://a/hook", "http://b/hook"]
    assert len(seen) == 3
    assert all("timestamp" in event for event in seen)
    assert manager.list_webhooks()[0]["events"] == ["peer", "table"]
    manager.remove_webhook("http://a/hook")
    assert [w["url"] for w in manager.list_webhooks()] == ["http://b/hook", "http://c/hook"]


def test_event_manager_keeps_going_when_a_webhook_or_callback_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = event_handler.EventWebhookManager()

    def explode(url: str, event: dict[str, Any]) -> None:
        raise RuntimeError("down")

    monkeypatch.setattr(manager, "_send_webhook", explode)
    manager.add_webhook("http://a/hook")
    called: list[int] = []

    def bad(event: dict[str, Any]) -> None:
        raise RuntimeError("bad")

    def good(event: dict[str, Any]) -> None:
        called.append(1)

    manager.add_callback(bad)
    manager.add_callback(good)
    manager.handle_event({"type": "peer"})
    assert called == [1]


def test_send_webhook_posts_json(monkeypatch: pytest.MonkeyPatch) -> None:
    posted: list[dict[str, Any]] = []

    def fake_post(url: str, **kwargs: Any) -> Any:
        posted.append({"url": url, **kwargs})
        return SimpleNamespace(status_code=204, text="")

    monkeypatch.setattr(event_handler.requests, "post", fake_post)
    event_handler.EventWebhookManager()._send_webhook("http://a/hook", {"type": "peer"})
    assert posted == [
        {
            "url": "http://a/hook",
            "json": {"type": "peer"},
            "headers": {"Content-Type": "application/json"},
            "timeout": 5,
        }
    ]


def test_event_watcher_start_and_stop() -> None:
    manager = event_handler.EventWebhookManager()
    watched: list[dict[str, Any]] = []
    gobgp = SimpleNamespace(start_event_watcher=lambda **kw: watched.append(kw))
    manager.start(gobgp, peer_address="192.0.2.1")
    assert manager.event_watcher_thread is not None
    manager.event_watcher_thread.join(timeout=5)
    assert watched == [{"callback": manager.handle_event, "peer_address": "192.0.2.1", "table_type": None}]
    manager.start(gobgp)  # already running: no second thread
    assert len(watched) == 1
    manager.stop()
    assert manager.is_running is False


# --- websocket manager -------------------------------------------------------------------


class FakeSocket:
    def __init__(self, fail: bool = False) -> None:
        self.accepted = False
        self.sent: list[str] = []
        self.fail = fail

    async def accept(self) -> None:
        self.accepted = True

    async def send_text(self, text: str) -> None:
        if self.fail:
            raise RuntimeError("closed")
        self.sent.append(text)


async def test_ws_manager_broadcasts_to_channel_and_all_subscribers() -> None:
    manager = ws_module.ConnectionManager()
    routes, everything, other = FakeSocket(), FakeSocket(), FakeSocket()
    await manager.connect(routes, "routes")
    await manager.connect(everything, "all")
    await manager.connect(other, "bmp")
    await manager.broadcast_route_update({"prefix": "10.0.0.0/8"}, backend="gobgp", action="withdraw")
    assert routes.accepted
    assert len(routes.sent) == 1 and len(everything.sent) == 1 and other.sent == []
    message = json.loads(routes.sent[0])
    assert message["type"] == "route_update"
    assert (message["action"], message["backend"], message["data"]) == ("withdraw", "gobgp", {"prefix": "10.0.0.0/8"})
    assert "timestamp" in message
    assert manager.get_stats() == {
        "total_connections": 3,
        "by_channel": {"neighbors": 0, "routes": 1, "bmp": 1, "all": 1},
    }


async def test_ws_manager_drops_dead_connections_and_unknown_channels_become_all() -> None:
    manager = ws_module.ConnectionManager()
    dead, alive = FakeSocket(fail=True), FakeSocket()
    await manager.connect(dead, "neighbors")
    await manager.connect(alive, "not-a-channel")
    assert manager.get_stats()["by_channel"]["all"] == 1
    await manager.broadcast_neighbor_update({"neighbor_ip": "192.0.2.1"}, backend="frr")
    assert manager.get_stats()["by_channel"]["neighbors"] == 0
    manager.disconnect(alive, "all")
    assert manager.get_stats()["total_connections"] == 0
    await manager.broadcast_bmp_event({"x": 1}, "peer_up")
    await manager.send_personal_message("hi", alive)
    assert alive.sent[-1] == "hi"


async def test_flat_connection_manager_broadcast_removes_failed_sockets() -> None:
    manager = gobgp_connection.ConnectionManager()

    class Sock:
        def __init__(self, fail: bool) -> None:
            self.fail = fail
            self.got: list[dict[str, Any]] = []

        async def accept(self) -> None:
            return None

        async def send_json(self, message: dict[str, Any]) -> None:
            if self.fail:
                raise RuntimeError("x")
            self.got.append(message)

    good, bad = Sock(False), Sock(True)
    await manager.connect(good)
    await manager.connect(bad)
    await manager.broadcast({"n": 1})
    assert good.got == [{"n": 1}]
    assert manager.active_connections == [good]


# --- host manager ------------------------------------------------------------------------


class FakeContainer:
    def __init__(self, name: str, labels: dict[str, str]) -> None:
        self.id = "abcdef1234567890"
        self.name = name
        self.status = "running"
        self.labels = labels
        self.attrs = {"Created": "2026-01-01T00:00:00Z"}
        self.image = SimpleNamespace(tags=["bullseye-base:latest"])
        self.stopped = False
        self.removed = False

    def stop(self, timeout: int) -> None:
        self.stopped = True

    def remove(self) -> None:
        self.removed = True


HOST_LABELS = {
    "netstream.type": "host",
    "netstream.gateway": "10.0.0.1",
    "netstream.gateway_daemon": "frr1",
    "netstream.loopback_ip": "10.9.0.1",
    "netstream.loopback_network": "24",
    "netstream.container_ip": "10.0.0.50",
}


@pytest.fixture
def hosts(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, FakeContainer]:
    container = FakeContainer("h1", HOST_LABELS)
    docker_client = SimpleNamespace(
        containers=SimpleNamespace(
            list=lambda all, filters: [container],
            get=lambda name: container,
            create=lambda **kwargs: container,
        ),
        networks=SimpleNamespace(get=lambda name: SimpleNamespace(connect=lambda c, ipv4_address: None)),
    )
    monkeypatch.setattr(host_manager.docker, "from_env", lambda: docker_client)
    return host_manager.HostManager(), container


def test_list_hosts_maps_labels(hosts: tuple[Any, FakeContainer]) -> None:
    manager, _ = hosts
    assert manager.list_hosts() == [
        {
            "id": "abcdef123456",
            "name": "h1",
            "status": "running",
            "gateway": "10.0.0.1",
            "gateway_daemon": "frr1",
            "loopback_ip": "10.9.0.1",
            "loopback_network": "24",
            "container_ip": "10.0.0.50",
            "created": "2026-01-01T00:00:00Z",
        }
    ]


def test_get_host_includes_the_image(hosts: tuple[Any, FakeContainer]) -> None:
    manager, container = hosts
    assert manager.get_host("h1")["image"] == "bullseye-base:latest"
    container.labels = {"netstream.type": "other"}
    with pytest.raises(HTTPException) as exc:
        manager.get_host("h1")
    assert exc.value.status_code == 400


def test_delete_host_stops_and_removes(hosts: tuple[Any, FakeContainer]) -> None:
    manager, container = hosts
    assert manager.delete_host("h1") == {"message": "Host 'h1' deleted successfully"}
    assert container.stopped and container.removed


def test_create_host_refuses_an_existing_name(hosts: tuple[Any, FakeContainer]) -> None:
    manager, _ = hosts
    with pytest.raises(HTTPException) as exc:
        manager.create_host("h1", "10.0.0.1", "frr1", "10.0.0.50", "10.9.0.1")
    assert exc.value.status_code == 409


def test_create_host_builds_and_starts_a_container(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[dict[str, Any]] = []
    started: list[bool] = []
    container = SimpleNamespace(id="0123456789abcdef", start=lambda: started.append(True))

    def not_found(name: str) -> Any:
        raise host_manager.docker.errors.NotFound("no such container")

    def create(**kwargs: Any) -> Any:
        created.append(kwargs)
        return container

    client = SimpleNamespace(
        containers=SimpleNamespace(get=not_found, create=create),
        networks=SimpleNamespace(get=lambda name: SimpleNamespace(connect=lambda c, ipv4_address: None)),
    )
    monkeypatch.setattr(host_manager.docker, "from_env", lambda: client)
    result = host_manager.HostManager().create_host("h2", "10.0.0.1", "frr1", "10.0.0.51", "10.9.0.2", "16")
    assert result["id"] == "0123456789ab"
    assert result["status"] == "created"
    assert started == [True]
    assert created[0]["image"] == "bullseye-base"
    assert created[0]["cap_add"] == ["NET_ADMIN"]
    assert created[0]["labels"]["netstream.loopback_network"] == "16"
    assert "ip addr add 10.9.0.2/16 dev lo" in created[0]["command"]
    assert "ip route add default via 10.0.0.1" in created[0]["command"]


# --- netflow_manager / netflow_control ---------------------------------------------------


@pytest.fixture
def flow_manager(tmp_path: Path) -> Any:
    manager = netflow_manager.NetFlowManager.__new__(netflow_manager.NetFlowManager)
    manager.config_file = tmp_path / "netflow" / "config.json"
    manager.pid_dir = tmp_path / "run"
    manager.running_processes = {}
    manager.config_file.parent.mkdir()
    manager.pid_dir.mkdir()
    return manager


def test_netflow_manager_config_round_trip(flow_manager: Any) -> None:
    assert flow_manager.load_config() is None
    flow_manager.save_config({"enabled": True, "collector_address": "10.9.9.9"})
    assert flow_manager.load_config() == {"enabled": True, "collector_address": "10.9.9.9"}
    flow_manager.config_file.write_text("not json")
    assert flow_manager.load_config() is None


def test_netflow_manager_interfaces_skip_virtual_ones(flow_manager: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    output = "1: lo: <LOOPBACK>\n2: eth0@if5: <UP>\n3: tunl0@NONE: <X>\n4: eth1: <UP>\n"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=output))
    assert flow_manager.get_available_interfaces() == ["eth0", "eth1"]

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("ip")

    monkeypatch.setattr(subprocess, "run", boom)
    assert flow_manager.get_available_interfaces() == ["eth0", "eth1"]


def test_netflow_manager_starts_softflowd_with_the_right_command(
    flow_manager: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []

    class Proc:
        pid = 321

        def poll(self) -> None:
            return None

    def popen(cmd: list[str], **kwargs: Any) -> Proc:
        commands.append(cmd)
        return Proc()

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(netflow_manager.time, "sleep", lambda seconds: None)
    assert flow_manager.start_softflowd("eth0", "10.9.9.9", 2055, version=9, sampling_rate=4)
    assert commands == [
        [
            "softflowd",
            "-i",
            "eth0",
            "-n",
            "10.9.9.9:2055",
            "-v",
            "9",
            "-t",
            "maxlife=60",
            "-t",
            "expint=15",
            "-p",
            str(flow_manager.pid_dir / "softflowd-eth0.pid"),
            "-s",
            "4",
        ]
    ]
    assert flow_manager.running_processes == {"eth0": 321}
    assert flow_manager.start_softflowd("eth0", "10.9.9.9", 2055)  # already running: not started again
    assert len(commands) == 1


def test_netflow_manager_stop_and_dead_process_tracking(flow_manager: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    killed: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: killed.append((pid, sig)))
    flow_manager.running_processes = {"eth0": 11}
    assert flow_manager.stop_softflowd("eth0")
    assert killed[0][0] == 11
    assert flow_manager.running_processes == {}
    assert flow_manager.stop_softflowd("eth9")  # nothing to stop

    def gone(pid: int, sig: int) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(os, "kill", gone)
    flow_manager.running_processes = {"eth1": 12}
    flow_manager.check_processes()
    assert flow_manager.running_processes == {}


def test_netflow_manager_status_and_disable(flow_manager: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    flow_manager.save_config({"enabled": True, "collector_address": "10.9.9.9", "collector_port": 2055, "version": 9})
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)
    flow_manager.running_processes = {"eth0": 5}
    status = flow_manager.get_status()
    assert status["collector"] == "10.9.9.9:2055"
    assert status["processes"] == [{"interface": "eth0", "pid": 5, "status": "running"}]
    flow_manager.apply_config({"enabled": False})
    assert flow_manager.running_processes == {}


def test_netflow_control_status_parses_supervisorctl(monkeypatch: pytest.MonkeyPatch) -> None:
    output = "netflow:softflowd-eth0   RUNNING   pid 1\nnetflow:softflowd-eth1   STOPPED\n"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=output, returncode=0, stderr=""))
    monkeypatch.setenv("NETFLOW_COLLECTOR", "10.9.9.9:2055")
    monkeypatch.setenv("NETFLOW_VERSION", "5")
    assert netflow_control.get_status() == {
        "configured": True,
        "enabled": True,
        "collector": "10.9.9.9:2055",
        "version": 5,
        "processes": [{"name": "softflowd-eth0", "status": "RUNNING"}, {"name": "softflowd-eth1", "status": "STOPPED"}],
        "running_count": 1,
    }


def test_netflow_control_disable_stops_supervisor(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: calls.append(cmd))
    assert netflow_control.configure_netflow({"enabled": False}) == {"status": "success", "message": "NetFlow disabled"}
    assert calls == [["supervisorctl", "stop", "netflow:*"]]


# --- route_installer ----------------------------------------------------------------------


def test_route_installer_bgp_routes_come_from_the_rib() -> None:
    installer = route_installer.RouteInstaller()
    assert installer.get_bgp_routes() == {}  # not connected
    installer.gobgp = SimpleNamespace(
        get_rib=lambda: [
            {"prefix": "10.0.0.0/24", "attributes": {"next_hop": "192.0.2.1", "best": True}},
            {"prefix": "10.1.0.0/24", "attributes": {"next_hop": "192.0.2.2", "best": False}},
            {"attributes": {"next_hop": "192.0.2.3", "best": True}},
        ]
    )
    routes = installer.get_bgp_routes()
    assert routes.get("10.0.0.0/24") == "192.0.2.1"
    assert "10.1.0.0/24" not in routes
