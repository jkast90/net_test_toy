import importlib
import logging
import socket
import struct
from collections import defaultdict
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

nf = importlib.import_module("api-routing.netflow.netflow_collector")


@pytest.fixture(autouse=True)
def clean_state() -> Iterator[None]:
    def reset() -> None:
        nf.flows_storage.clear()
        nf.triggers_storage.clear()
        nf.triggered_events.clear()
        nf.recent_notifications.clear()
        nf.flow_stats.update(
            total_flows=0,
            total_packets=0,
            total_bytes=0,
            exporters={},
            protocols=defaultdict(int),
            top_talkers=defaultdict(lambda: {"bytes": 0, "packets": 0, "flows": 0}),
        )

    reset()
    yield
    reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(nf.app)


def v5_header(count: int, version: int = 5) -> bytes:
    return struct.pack("!HHIIIIBBH", version, count, 123456, 1_700_000_000, 0, 77, 1, 2, 0)


def v5_record(
    src: str = "10.0.0.1",
    dst: str = "10.0.0.2",
    packets: int = 10,
    octets: int = 15000,
    first: int = 1000,
    last: int = 3000,
    sport: int = 40000,
    dport: int = 443,
    proto: int = 6,
) -> bytes:
    return struct.pack(
        "!IIIHHIIIIHHBBBBHHBBH",
        struct.unpack("!I", socket.inet_aton(src))[0],
        struct.unpack("!I", socket.inet_aton(dst))[0],
        struct.unpack("!I", socket.inet_aton("10.0.0.254"))[0],
        3,  # input ifindex
        4,  # output ifindex
        packets,
        octets,
        first,
        last,
        sport,
        dport,
        0,  # pad
        0x1B,  # tcp flags
        proto,
        8,  # tos
        65001,
        65002,
        24,
        16,
        0,
    )


def flow(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "src_addr": "10.0.0.1",
        "dst_addr": "10.0.0.2",
        "src_port": 40000,
        "dst_port": 443,
        "protocol": 6,
        "packets": 10,
        "bytes": 15000,
        "first": 1000,
        "last": 3000,
        "exporter": "192.0.2.9",
    }
    base.update(overrides)
    return base


# --- NetFlow v5 --------------------------------------------------------------------


def test_v5_parses_records() -> None:
    packet = v5_header(2) + v5_record() + v5_record(src="10.0.0.3", dst="10.0.0.4", proto=17, dport=53)
    flows = nf.NetFlowV5Parser.parse(packet, "192.0.2.9")
    assert len(flows) == 2
    first = flows[0]
    assert first["version"] == 5
    assert first["exporter"] == "192.0.2.9"
    assert first["src_addr"] == "10.0.0.1"
    assert first["dst_addr"] == "10.0.0.2"
    assert first["next_hop"] == "10.0.0.254"
    assert (first["input_snmp"], first["output_snmp"]) == (3, 4)
    assert (first["packets"], first["bytes"]) == (10, 15000)
    assert (first["first"], first["last"]) == (1000, 3000)
    assert (first["src_port"], first["dst_port"]) == (40000, 443)
    assert (first["tcp_flags"], first["protocol"], first["tos"]) == (0x1B, 6, 8)
    assert (first["src_as"], first["dst_as"]) == (65001, 65002)
    assert (first["src_mask"], first["dst_mask"]) == (24, 16)
    assert flows[1]["protocol"] == 17
    assert flows[1]["dst_port"] == 53


def test_v5_truncated_record_is_dropped(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="api-routing.netflow.netflow_collector")
    packet = v5_header(2) + v5_record() + v5_record()[:30]
    flows = nf.NetFlowV5Parser.parse(packet, "192.0.2.9")
    assert len(flows) == 1
    assert "Truncated NetFlow v5 packet at record 1" in caplog.text


def test_v5_short_and_wrong_version() -> None:
    assert nf.NetFlowV5Parser.parse(b"\x00\x05", "x") == []
    assert nf.NetFlowV5Parser.parse(v5_header(1, version=7) + v5_record(), "x") == []
    assert nf.NetFlowV5Parser.parse(v5_header(0), "x") == []


def test_v5_sizes_match_formats() -> None:
    assert struct.calcsize(nf.NetFlowV5Parser.HEADER_FORMAT) == nf.NetFlowV5Parser.HEADER_SIZE
    assert struct.calcsize(nf.NetFlowV5Parser.RECORD_FORMAT) == nf.NetFlowV5Parser.RECORD_SIZE


# --- NetFlow v9 / IPFIX (header recognition only: no template decoding yet) --------


def v9_packet(version: int = 9) -> bytes:
    header = struct.pack("!HHIIII", version, 2, 5000, 1_700_000_000, 1, 0)
    template = struct.pack("!HHHH", 0, 16, 256, 2) + struct.pack("!HHHH", 8, 4, 12, 4)  # src, dst IPv4
    data = struct.pack("!HH", 256, 12) + socket.inet_aton("10.0.0.1") + socket.inet_aton("10.0.0.2")
    return header + template + data


@pytest.mark.parametrize("version", [9, 10])
def test_v9_and_ipfix_are_recognised_but_yield_no_flows(version: int, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="api-routing.netflow.netflow_collector")
    assert nf.NetFlowV9Parser.parse(v9_packet(version), "192.0.2.9") == []
    assert f"Received NetFlow v{version} packet from 192.0.2.9 with 2 FlowSets" in caplog.text


def test_v9_rejects_short_or_other_versions() -> None:
    assert nf.NetFlowV9Parser.parse(b"\x00\x09" + b"\x00" * 10, "x") == []
    assert nf.NetFlowV9Parser.parse(v9_packet(5), "x") == []


# --- metrics -----------------------------------------------------------------------


def test_calculate_flow_metrics() -> None:
    metrics = nf.calculate_flow_metrics({"first": 1000, "last": 3000, "bytes": 25000, "packets": 20})
    assert metrics == {"duration_ms": 2000, "bps": 100000.0, "kbps": 100.0, "mbps": 0.1, "pps": 10.0}


def test_calculate_flow_metrics_zero_duration() -> None:
    assert nf.calculate_flow_metrics({"first": 5, "last": 5, "bytes": 1, "packets": 1}) == {
        "duration_ms": 0,
        "bps": 0,
        "kbps": 0.0,
        "mbps": 0.0,
        "pps": 0.0,
    }


def test_enrich_flow_does_not_mutate() -> None:
    original = flow()
    enriched = nf.enrich_flow(original)
    assert "kbps" not in original
    assert enriched["kbps"] == 60.0
    assert enriched["src_addr"] == "10.0.0.1"


def test_utc_now_iso_is_naive() -> None:
    stamp = nf.utc_now_iso()
    assert "+" not in stamp
    assert stamp[4] == "-"


# --- triggers ----------------------------------------------------------------------


def test_evaluate_trigger_conditions() -> None:
    f = nf.enrich_flow(flow())  # 60 kbps, 15000 bytes, 10 packets
    assert nf.evaluate_trigger({"conditions": {}}, f)
    assert not nf.evaluate_trigger({"enabled": False, "conditions": {}}, f)
    assert nf.evaluate_trigger({"conditions": {"min_kbps": 60}}, f)
    assert not nf.evaluate_trigger({"conditions": {"min_kbps": 61}}, f)
    assert nf.evaluate_trigger({"conditions": {"min_bytes": 15000, "protocol": 6}}, f)
    assert not nf.evaluate_trigger({"conditions": {"protocol": 17}}, f)
    assert nf.evaluate_trigger({"conditions": {"src_addr": "10.0.0.1", "dst_addr": "10.0.0.2"}}, f)
    assert not nf.evaluate_trigger({"conditions": {"dst_addr": "10.9.9.9"}}, f)
    assert nf.evaluate_trigger({"conditions": {"src_or_dst_addr": "10.0.0.2"}}, f)
    assert not nf.evaluate_trigger({"conditions": {"src_or_dst_addr": "10.9.9.9"}}, f)
    assert nf.evaluate_trigger({"conditions": {"min_pps": 5.0, "min_mbps": 0.05}}, f)
    assert not nf.evaluate_trigger({"conditions": {"min_mbps": 1}}, f)


def test_execute_trigger_action_log_records_event_and_respects_cooldown() -> None:
    trigger = {"id": "t1", "name": "watch", "action": {"type": "log"}}
    f = nf.enrich_flow(flow())
    nf.execute_trigger_action(trigger, f)
    nf.execute_trigger_action(trigger, f)  # inside the 60 s cooldown: skipped
    assert len(nf.triggered_events) == 1
    event = nf.triggered_events[0]
    assert event["trigger_id"] == "t1"
    assert event["action_type"] == "log"
    assert event["action_result"] == "logged"
    assert event["flow"]["dst_port"] == 443
    nf.execute_trigger_action({**trigger, "cooldown_seconds": 0}, f)
    assert len(nf.triggered_events) == 2


def test_execute_trigger_action_alert_and_unknown() -> None:
    f = nf.enrich_flow(flow())
    nf.execute_trigger_action({"id": "a", "action": {"type": "alert", "message": "too much"}}, f)
    nf.execute_trigger_action({"id": "b", "action": {"type": "teleport"}}, f)
    results = [e["action_result"] for e in nf.triggered_events]
    assert results == ["alert_sent: too much", "unknown_action: teleport"]


def test_flowspec_action_posts_a_rate_limit_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    posted: list[tuple[str, dict[str, Any]]] = []

    class Response:
        status_code = 200
        text = "ok"

    def fake_post(url: str, json: dict[str, Any], timeout: int) -> Response:
        posted.append((url, json))
        return Response()

    monkeypatch.setattr(nf.requests, "post", fake_post)
    monkeypatch.setenv("BGP_API_URL", "http://bgp.test/flowspec")
    trigger = {"id": "fs", "action": {"type": "flowspec", "rate_limit_kbps": 500}}
    nf.execute_trigger_action(trigger, nf.enrich_flow(flow()))
    assert posted == [
        (
            "http://bgp.test/flowspec",
            {
                "family": "ipv4",
                "match": {
                    "destination": "10.0.0.2/32",
                    "source": "10.0.0.1/32",
                    "protocol": 6,
                    "destination_port": 443,
                },
                "actions": {"action": "rate-limit", "rate": 0.5},
            },
        )
    ]
    assert nf.triggered_events[0]["action_result"].startswith("flowspec_created:")


def test_check_triggers_for_flow_runs_matching_triggers_only() -> None:
    nf.triggers_storage.extend(
        [
            {"id": "match", "name": "m", "conditions": {"protocol": 6}, "action": {"type": "log"}},
            {"id": "other", "name": "o", "conditions": {"protocol": 17}, "action": {"type": "log"}},
        ]
    )
    nf.check_triggers_for_flow(nf.enrich_flow(flow()))
    assert [e["trigger_id"] for e in nf.triggered_events] == ["match"]


# --- collector ---------------------------------------------------------------------


def test_store_flow_updates_storage_and_stats() -> None:
    collector = nf.NetFlowCollector()
    collector.store_flow(flow())
    collector.store_flow(flow(src_addr="10.0.0.3", protocol=17, packets=5, bytes=100))
    assert len(nf.flows_storage) == 2
    assert nf.flow_stats["total_flows"] == 2
    assert nf.flow_stats["total_packets"] == 15
    assert nf.flow_stats["total_bytes"] == 15100
    assert nf.flow_stats["exporters"]["192.0.2.9"] == {"flows": 2, "packets": 15, "bytes": 15100}
    assert dict(nf.flow_stats["protocols"]) == {6: 1, 17: 1}
    assert nf.flow_stats["top_talkers"]["10.0.0.2"] == {"bytes": 15100, "packets": 15, "flows": 2}


def test_collector_stop() -> None:
    collector = nf.NetFlowCollector(port=0)
    collector.running = True
    collector.stop()
    assert collector.running is False


class RecordingCollector:
    def __init__(self) -> None:
        self.flows: list[dict[str, Any]] = []

    def store_flow(self, flow: dict[str, Any]) -> None:
        self.flows.append(flow)


def test_protocol_dispatches_v5_datagram() -> None:
    recorder = RecordingCollector()
    protocol = nf.NetFlowProtocol(recorder)
    protocol.datagram_received(v5_header(1) + v5_record(), ("192.0.2.9", 4000))
    assert [f["src_addr"] for f in recorder.flows] == ["10.0.0.1"]
    assert recorder.flows[0]["exporter"] == "192.0.2.9"


def test_protocol_ignores_v9_unknown_and_garbage(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="api-routing.netflow.netflow_collector")
    recorder = RecordingCollector()
    protocol = nf.NetFlowProtocol(recorder)
    protocol.datagram_received(v9_packet(), ("192.0.2.9", 4000))
    protocol.datagram_received(struct.pack("!H", 7) + b"\x00" * 30, ("192.0.2.9", 4000))
    protocol.datagram_received(b"\x01", ("192.0.2.9", 4000))
    assert recorder.flows == []
    assert "Unknown NetFlow version 7 from 192.0.2.9" in caplog.text


# --- HTTP API ------------------------------------------------------------------------


def test_api_root_and_empty_state(client: TestClient) -> None:
    assert client.get("/").status_code == 200
    assert client.get("/stats").json() == {
        "total_flows": 0,
        "total_packets": 0,
        "total_bytes": 0,
        "flows_in_memory": 0,
        "exporters": {},
        "protocols": {},
    }
    assert client.get("/flows").json() == {"count": 0, "flows": []}
    assert client.get("/top-talkers").json() == {"metric": "bytes", "talkers": []}
    assert client.get("/conversations").json() == {"conversations": []}
    assert client.get("/protocols").json() == {"protocols": []}
    assert client.get("/triggers").json() == {"count": 0, "triggers": []}
    assert client.get("/triggered-events").json() == {"count": 0, "events": []}
    assert client.get("/nope").status_code == 404


def test_api_with_flows(client: TestClient) -> None:
    collector = nf.NetFlowCollector()
    collector.store_flow(flow())
    collector.store_flow(flow(src_addr="10.0.0.3", dst_addr="10.0.0.4", protocol=17, bytes=500))
    assert client.get("/stats").json()["total_flows"] == 2
    flows = client.get("/flows", params={"src": "10.0.0.3"}).json()
    assert flows["count"] == 1
    assert flows["flows"][0]["kbps"] == 2.0
    newest = client.get("/flows", params={"limit": 1, "enrich": "false"}).json()["flows"]
    assert [f["dst_addr"] for f in newest] == ["10.0.0.4"]
    talkers = client.get("/top-talkers", params={"metric": "flows", "limit": 1}).json()["talkers"]
    assert len(talkers) == 1
    assert client.get("/top-talkers", params={"metric": "colour"}).status_code == 400
    conversations = client.get("/conversations").json()["conversations"]
    assert conversations[0] == {"pair": "10.0.0.1 -> 10.0.0.2", "bytes": 15000, "packets": 10, "flows": 1}
    assert client.get("/protocols").json()["protocols"] == [
        {"protocol": 6, "name": "TCP", "flows": 1},
        {"protocol": 17, "name": "UDP", "flows": 1},
    ]


def test_api_trigger_crud(client: TestClient) -> None:
    assert client.post("/triggers", json={"name": "no conditions"}).status_code == 400
    created = client.post("/triggers", json={"name": "t", "conditions": {"min_kbps": 1}}).json()["trigger"]
    assert created["enabled"] is True
    assert created["action"] == {"type": "log"}
    trigger_id = created["id"]
    patched = client.patch(f"/triggers/{trigger_id}", json={"enabled": False}).json()["trigger"]
    assert patched["enabled"] is False
    assert client.get("/triggers").json()["count"] == 1
    assert client.delete(f"/triggers/{trigger_id}").json()["message"] == "Trigger deleted successfully"
    assert client.delete(f"/triggers/{trigger_id}").status_code == 404
    assert client.patch("/triggers/missing", json={}).status_code == 404


def test_notifications_websocket(client: TestClient) -> None:
    with client.websocket_connect("/ws/notifications") as ws:
        welcome = ws.receive_json()
        assert welcome["type"] == "connected"
        ws.send_text("ping")
        assert ws.receive_json()["type"] == "pong"
        assert len(nf.active_websockets) == 1
    assert nf.active_websockets == []
