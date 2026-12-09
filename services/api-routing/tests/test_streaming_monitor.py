import importlib
from typing import Any

import pytest

streaming = importlib.import_module("api-routing.gobgp.streaming_monitor")


class RecordingWS:
    def __init__(self) -> None:
        self.routes: list[tuple[dict[str, Any], str, str]] = []
        self.neighbors: list[tuple[dict[str, Any], str]] = []

    async def broadcast_route_update(self, data: dict[str, Any], backend: str, action: str) -> None:
        self.routes.append((data, backend, action))

    async def broadcast_neighbor_update(self, data: dict[str, Any], backend: str) -> None:
        self.neighbors.append((data, backend))


@pytest.fixture
def ws(monkeypatch: pytest.MonkeyPatch) -> RecordingWS:
    recorder = RecordingWS()
    monkeypatch.setattr(streaming, "ws_manager", recorder)
    return recorder


async def test_table_event_is_broadcast_as_an_add(ws: RecordingWS) -> None:
    monitor = streaming.GoBGPStreamingMonitor()
    await monitor._process_table_event(
        {"path": {"nlri": {"prefix": "192.0.2.0/24"}, "next_hop": "10.0.0.1", "source_asn": 65000, "best": True}}
    )
    (data, backend, action) = ws.routes[0]
    assert (backend, action) == ("gobgp", "add")
    assert data == {
        "prefix": "192.0.2.0/24",
        "next_hop": "10.0.0.1",
        "source_asn": 65000,
        "as_path": [],
        "communities": [],
        "local_pref": None,
        "med": None,
        "origin": None,
        "best": True,
    }


async def test_withdrawn_table_event_is_a_withdraw(ws: RecordingWS) -> None:
    monitor = streaming.GoBGPStreamingMonitor()
    await monitor._process_table_event({"is_withdraw": True})
    assert ws.routes[0][0]["prefix"] == "unknown"
    assert ws.routes[0][2] == "withdraw"


async def test_peer_event_is_broadcast_as_a_neighbor_update(ws: RecordingWS) -> None:
    monitor = streaming.GoBGPStreamingMonitor()
    await monitor._process_peer_event({"peer_address": "192.0.2.1", "state": 6, "remote_as": 65001})
    assert ws.neighbors == [
        (
            {"neighbor_ip": "192.0.2.1", "state": 6, "remote_as": 65001, "uptime": None, "fsm_state": None},
            "gobgp",
        )
    ]


def test_streaming_monitor_starts_stopped_and_is_a_singleton(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(streaming, "gobgp_stream_monitor", None)
    monitor = streaming.get_streaming_monitor()
    assert monitor is streaming.get_streaming_monitor()
    assert (monitor.host, monitor.port) == ("localhost", 50051)
    assert monitor._stopped() is True
    monitor.running = True
    assert monitor._stopped() is False


async def test_stop_without_a_task_just_clears_running() -> None:
    monitor = streaming.GoBGPStreamingMonitor()
    monitor.running = True
    await monitor.stop()
    assert monitor.running is False
