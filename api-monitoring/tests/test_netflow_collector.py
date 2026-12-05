import logging
import socket
import struct
from collections import defaultdict
from collections.abc import Iterator
from typing import Any

import netflow_collector as nf
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def clean_state() -> Iterator[None]:
    def reset() -> None:
        nf.flows_storage.clear()
        nf.triggers_storage.clear()
        nf.triggered_events.clear()
        nf.recent_notifications.clear()
        nf.traffic_window["entries"].clear()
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
    caplog.set_level(logging.WARNING, logger="netflow_collector")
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
    caplog.set_level(logging.INFO, logger="netflow_collector")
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
    enriched = nf.enrich_flow(flow())  # 60 kbps, 5 pps
    assert nf.evaluate_trigger({"conditions": {}}, enriched)
    assert nf.evaluate_trigger({"conditions": {"src_addr": "10.0.0.1", "protocol": 6, "min_kbps": 50}}, enriched)
    assert not nf.evaluate_trigger({"conditions": {"src_addr": "10.9.9.9"}}, enriched)
    assert not nf.evaluate_trigger({"conditions": {"dst_addr": "10.9.9.9"}}, enriched)
    assert nf.evaluate_trigger({"conditions": {"src_or_dst_addr": "10.0.0.2"}}, enriched)
    assert not nf.evaluate_trigger({"conditions": {"src_or_dst_addr": "10.9.9.9"}}, enriched)
    assert not nf.evaluate_trigger({"conditions": {"protocol": 17}}, enriched)
    assert not nf.evaluate_trigger({"conditions": {"min_kbps": 61}}, enriched)
    assert not nf.evaluate_trigger({"conditions": {"min_mbps": 1}}, enriched)
    assert not nf.evaluate_trigger({"conditions": {"min_pps": 6}}, enriched)
    assert not nf.evaluate_trigger({"conditions": {"min_bytes": 15001}}, enriched)
    assert not nf.evaluate_trigger({"enabled": False, "conditions": {}}, enriched)


def test_execute_trigger_action_log_records_event_and_respects_cooldown() -> None:
    trigger = {"id": "t1", "name": "watch", "action": {"type": "log"}}
    enriched = nf.enrich_flow(flow())
    nf.execute_trigger_action(trigger, enriched)
    nf.execute_trigger_action(trigger, enriched)  # inside cooldown: ignored
    assert len(nf.triggered_events) == 1
    event = nf.triggered_events[0]
    assert event["trigger_id"] == "t1"
    assert event["trigger_name"] == "watch"
    assert event["action_type"] == "log"
    assert event["action_result"] == "logged"
    assert event["flow"]["dst_port"] == 443
    assert event["flow"]["kbps"] == 60.0


def test_execute_trigger_action_alert_and_unknown() -> None:
    nf.execute_trigger_action(
        {"id": "a", "name": "alert", "action": {"type": "alert", "message": "too much"}}, nf.enrich_flow(flow())
    )
    nf.execute_trigger_action({"id": "b", "name": "odd", "action": {"type": "dance"}}, nf.enrich_flow(flow()))
    assert [e["action_result"] for e in nf.triggered_events] == ["alert_sent: too much", "unknown_action: dance"]


def test_check_triggers_for_flow_runs_matching_triggers_only() -> None:
    nf.triggers_storage.extend(
        [
            {"id": "hit", "name": "hit", "conditions": {"protocol": 6}, "action": {"type": "log"}},
            {"id": "miss", "name": "miss", "conditions": {"protocol": 17}, "action": {"type": "log"}},
        ]
    )
    nf.check_triggers_for_flow(nf.enrich_flow(flow()))
    assert [e["trigger_id"] for e in nf.triggered_events] == ["hit"]


# --- traffic window ----------------------------------------------------------------


def test_traffic_window_aggregates_per_address() -> None:
    nf.add_to_traffic_window(flow(bytes=1000, packets=5))
    nf.add_to_traffic_window(flow(src_addr="10.0.0.3", bytes=500, packets=2))
    stats = nf.get_aggregated_traffic_stats()
    assert stats["10.0.0.2"]["bytes"] == 1500
    assert stats["10.0.0.2"]["packets"] == 7
    assert stats["10.0.0.2"]["flows"] == 2
    assert stats["10.0.0.1"]["bytes"] == 1000
    assert stats["10.0.0.3"]["flows"] == 1


def test_cleanup_traffic_window_drops_old_entries() -> None:
    nf.traffic_window["entries"].append((0.0, "10.0.0.1", "10.0.0.2", 1, 1))
    nf.add_to_traffic_window(flow())
    nf.cleanup_traffic_window()
    assert len(nf.traffic_window["entries"]) == 1


# --- collector ---------------------------------------------------------------------


def test_store_flow_updates_storage_and_stats() -> None:
    collector = nf.NetFlowCollector()
    collector.store_flow(flow())
    collector.store_flow(flow(src_addr="10.0.0.3", protocol=17, bytes=100, packets=1))
    assert len(nf.flows_storage) == 2
    assert nf.flows_storage[0]["kbps"] == 60.0
    assert nf.flow_stats["total_flows"] == 2
    assert nf.flow_stats["total_bytes"] == 15100
    assert nf.flow_stats["total_packets"] == 11
    assert nf.flow_stats["exporters"]["192.0.2.9"] == {"flows": 2, "packets": 11, "bytes": 15100}
    assert dict(nf.flow_stats["protocols"]) == {6: 1, 17: 1}
    assert nf.flow_stats["top_talkers"]["10.0.0.2"] == {"bytes": 15100, "packets": 11, "flows": 2}


def test_collector_stop() -> None:
    collector = nf.NetFlowCollector(host="127.0.0.1", port=0)
    collector.running = True
    collector.stop()
    assert collector.running is False


class _FakeCollector(nf.NetFlowCollector):
    def __init__(self) -> None:
        super().__init__()
        self.stored: list[dict[str, Any]] = []

    def store_flow(self, flow: dict[str, Any]) -> None:
        self.stored.append(flow)


def test_protocol_dispatches_v5_datagram() -> None:
    fake = _FakeCollector()
    protocol = nf.NetFlowProtocol(fake)
    protocol.datagram_received(v5_header(1) + v5_record(), ("192.0.2.9", 2055))
    assert [f["src_addr"] for f in fake.stored] == ["10.0.0.1"]
    assert fake.stored[0]["exporter"] == "192.0.2.9"


def test_protocol_ignores_v9_unknown_and_garbage(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="netflow_collector")
    fake = _FakeCollector()
    protocol = nf.NetFlowProtocol(fake)
    protocol.datagram_received(v9_packet(), ("192.0.2.9", 2055))
    protocol.datagram_received(struct.pack("!H", 8) + b"\x00" * 30, ("192.0.2.9", 2055))
    protocol.datagram_received(b"\x01", ("192.0.2.9", 2055))
    protocol.datagram_received(b"", ("192.0.2.9", 2055))
    assert fake.stored == []
    assert "Unknown NetFlow version 8 from 192.0.2.9" in caplog.text


# --- HTTP API ----------------------------------------------------------------------


def test_api_root_and_empty_state(client: TestClient) -> None:
    root = client.get("/").json()
    assert root["service"] == "NetFlow Collector"
    assert "/flows" in root["endpoints"]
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
    traffic = client.get("/traffic-window").json()
    assert traffic["talkers"] == []
    assert traffic["window_seconds"] == 60


def test_api_with_flows(client: TestClient) -> None:
    collector = nf.NetFlowCollector()
    collector.store_flow(flow())
    collector.store_flow(flow(src_addr="10.0.0.3", dst_addr="10.0.0.4", bytes=100, packets=1, protocol=17))

    stats = client.get("/stats").json()
    assert stats["total_flows"] == 2
    assert stats["protocols"] == {"6": 1, "17": 1}

    flows = client.get("/flows", params={"src": "10.0.0.3"}).json()
    assert flows["count"] == 1
    assert flows["flows"][0]["dst_addr"] == "10.0.0.4"
    assert client.get("/flows", params={"limit": 1}).json()["flows"][0]["src_addr"] == "10.0.0.3"
    assert client.get("/flows", params={"dst": "10.0.0.2"}).json()["count"] == 1

    talkers = client.get("/top-talkers", params={"limit": 1}).json()
    assert talkers["talkers"][0]["bytes"] == 15000
    assert client.get("/top-talkers", params={"metric": "bogus"}).status_code == 400

    conversations = client.get("/conversations").json()["conversations"]
    assert conversations[0] == {"pair": "10.0.0.1 -> 10.0.0.2", "bytes": 15000, "packets": 10, "flows": 1}

    protocols = client.get("/protocols").json()["protocols"]
    assert {p["name"] for p in protocols} == {"TCP", "UDP"}

    window = client.get("/traffic-window", params={"metric": "bytes"}).json()
    assert window["entries_in_window"] == 2
    assert window["talkers"][0]["bytes"] == 15000
    assert client.get("/traffic-window", params={"metric": "bogus"}).status_code == 400


def test_api_trigger_crud(client: TestClient) -> None:
    assert client.post("/triggers", json={"name": "no conditions"}).status_code == 400

    created = client.post("/triggers", json={"name": "t", "conditions": {"min_kbps": 10}}).json()["trigger"]
    assert created["enabled"] is True
    assert created["action"] == {"type": "log"}
    trigger_id = created["id"]
    assert client.get("/triggers").json()["count"] == 1

    patched = client.patch(f"/triggers/{trigger_id}", json={"enabled": False}).json()["trigger"]
    assert patched["enabled"] is False
    assert client.patch("/triggers/missing", json={}).status_code == 404

    assert client.delete(f"/triggers/{trigger_id}").json()["message"] == "Trigger deleted successfully"
    assert client.delete(f"/triggers/{trigger_id}").status_code == 404
    assert client.get("/triggers").json()["count"] == 0


def test_notifications_websocket(client: TestClient) -> None:
    with client.websocket_connect("/ws/notifications") as ws:
        assert ws.receive_json()["type"] == "connected"
        assert len(nf.active_websockets) == 1
        ws.send_text("ping")
        assert ws.receive_json()["type"] == "pong"
    assert nf.active_websockets == []


def test_flow_stream_websocket(client: TestClient) -> None:
    with client.websocket_connect("/ws/flows") as ws:
        assert ws.receive_json()["message"] == "Connected to NetFlow stream"
        assert len(nf.flow_stream_websockets) == 1
    assert nf.flow_stream_websockets == []
