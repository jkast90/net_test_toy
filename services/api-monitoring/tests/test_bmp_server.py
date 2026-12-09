import json
import logging
import socket
import struct
import threading
from collections.abc import Iterator
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import bmp_server
import pytest
from bmp_builders import (
    bgp_update,
    bmp_message,
    path_attr,
    per_peer_header,
    prefix_nlri,
    route_monitoring,
)
from fastapi.testclient import TestClient

PEER_KEY = "192.0.2.1_65001"


@pytest.fixture(autouse=True)
def clean_state() -> Iterator[None]:
    for store in (
        bmp_server.bmp_peers,
        bmp_server.bmp_routes,
        bmp_server.bmp_stats,
        bmp_server.flowspec_timestamps,
        bmp_server.peer_sources,
        bmp_server.message_times,
    ):
        store.clear()
    bmp_server.last_message_at = None
    yield
    for store in (
        bmp_server.bmp_peers,
        bmp_server.bmp_routes,
        bmp_server.bmp_stats,
        bmp_server.flowspec_timestamps,
        bmp_server.peer_sources,
    ):
        store.clear()


def standard_attrs() -> bytes:
    as_path = struct.pack("!BB", 2, 2) + struct.pack("!II", 65001, 65002)
    return (
        path_attr(0x40, 1, b"\x00")  # ORIGIN IGP
        + path_attr(0x40, 2, as_path)
        + path_attr(0x40, 3, socket.inet_aton("192.0.2.254"))
        + path_attr(0x80, 4, struct.pack("!I", 50))  # MED
        + path_attr(0x40, 5, struct.pack("!I", 200))  # LOCAL_PREF
        + path_attr(0xC0, 8, struct.pack("!HH", 65001, 100) + struct.pack("!HH", 65001, 200))
    )


# --- common header -----------------------------------------------------------------


def test_parse_bmp_header() -> None:
    msg = bmp_message(bmp_server.BMP_MSG_TYPE_INITIATION, b"abc")
    header = bmp_server.parse_bmp_header(msg)
    assert header == {"version": 3, "length": 9, "type": 4, "payload": b"abc"}


def test_parse_bmp_header_too_short() -> None:
    assert bmp_server.parse_bmp_header(b"\x03\x00\x00") is None
    assert bmp_server.parse_bmp_header(b"") is None


def test_parse_bmp_header_truncated_payload_is_kept() -> None:
    msg = bmp_message(1, b"abcdef")[:-2]
    header = bmp_server.parse_bmp_header(msg)
    assert header is not None
    assert header["length"] == 12
    assert header["payload"] == b"abcd"


# --- per-peer header ---------------------------------------------------------------


def test_per_peer_header_ipv4() -> None:
    raw = per_peer_header(address="192.0.2.7", asn=64512, bgp_id="9.9.9.9", timestamp=1_700_000_000, post_policy=True)
    info, offset = bmp_server.parse_bmp_per_peer_header(raw + b"tail")
    assert offset == 42
    assert info == {
        "type": 0,
        "address": "192.0.2.7",
        "as": 64512,
        "bgp_id": "9.9.9.9",
        "timestamp": datetime.fromtimestamp(1_700_000_000).isoformat(),
        "is_post_policy": True,
    }


def test_per_peer_header_ipv6_and_adj_rib_in() -> None:
    addr = bytes(range(1, 17))
    raw = struct.pack("!BB", 0, 0x80) + b"\x00" * 8 + addr + struct.pack("!I", 1) + bytes(4) + struct.pack("!II", 0, 0)
    info, offset = bmp_server.parse_bmp_per_peer_header(raw)
    assert offset == 42
    assert info is not None
    assert info["address"] == ":".join(f"{b:02x}" for b in addr)
    assert info["is_post_policy"] is False


def test_per_peer_header_truncated() -> None:
    assert bmp_server.parse_bmp_per_peer_header(b"\x00" * 41) == (None, 0)


# --- BGP path attributes -----------------------------------------------------------


def test_path_attributes_all_fields() -> None:
    attrs = standard_attrs()
    parsed = bmp_server.parse_bgp_path_attributes(attrs, len(attrs))
    assert parsed["origin"] == "IGP"
    assert parsed["as_path"] == [65001, 65002]
    assert parsed["next_hop"] == "192.0.2.254"
    assert parsed["med"] == 50
    assert parsed["local_pref"] == 200
    assert parsed["communities"] == ["65001:100", "65001:200"]
    assert parsed["mp_reach_nlri"] is None


def test_path_attributes_as_set_and_unknown_origin() -> None:
    as_path = struct.pack("!BB", 2, 1) + struct.pack("!I", 100) + struct.pack("!BB", 1, 2) + struct.pack("!II", 7, 8)
    attrs = path_attr(0x40, 1, b"\x05") + path_attr(0x40, 2, as_path)
    parsed = bmp_server.parse_bgp_path_attributes(attrs, len(attrs))
    assert parsed["origin"] == "Unknown(5)"
    assert parsed["as_path"] == [100, "{7,8}"]


def test_path_attributes_extended_length_and_mp_reach() -> None:
    blob = b"\x00\x01\x85" + b"\x00" * 300
    attrs = path_attr(0x90, 14, blob) + path_attr(0x90, 15, b"\x00\x01\x85")
    parsed = bmp_server.parse_bgp_path_attributes(attrs, len(attrs))
    assert parsed["mp_reach_nlri"] == blob
    assert parsed["mp_unreach_nlri"] == b"\x00\x01\x85"


def test_path_attributes_truncated() -> None:
    attrs = path_attr(0x40, 3, socket.inet_aton("1.2.3.4"))
    parsed = bmp_server.parse_bgp_path_attributes(attrs[:-2], len(attrs) - 2)
    assert parsed["next_hop"] is None
    assert bmp_server.parse_bgp_path_attributes(b"\x40", 1)["origin"] is None


# --- BGP UPDATE --------------------------------------------------------------------


def test_bgp_update_unicast_prefixes() -> None:
    update = bgp_update(standard_attrs(), prefix_nlri("10.1.0.0", 16) + prefix_nlri("203.0.113.0", 24))
    bmp_server.parse_bgp_update(update, PEER_KEY, is_post_policy=False)
    routes = bmp_server.bmp_routes[PEER_KEY]
    assert routes["advertised"] == []
    received = {r["prefix"]: r for r in routes["received"]}
    assert set(received) == {"10.1.0.0/16", "203.0.113.0/24"}
    route = received["203.0.113.0/24"]
    assert route["type"] == "unicast"
    assert route["next_hop"] == "192.0.2.254"
    assert route["as_path"] == [65001, 65002]
    assert route["communities"] == ["65001:100", "65001:200"]
    assert route["local_pref"] == 200
    assert route["med"] == 50
    assert route["origin"] == "IGP"


def test_bgp_update_post_policy_goes_to_advertised_and_dedupes() -> None:
    update = bgp_update(standard_attrs(), prefix_nlri("10.9.9.0", 24))
    bmp_server.parse_bgp_update(update, PEER_KEY, is_post_policy=True)
    bmp_server.parse_bgp_update(update, PEER_KEY, is_post_policy=True)
    advertised = bmp_server.bmp_routes[PEER_KEY]["advertised"]
    assert [r["prefix"] for r in advertised] == ["10.9.9.0/24"]


def test_bgp_update_skips_withdrawn_routes() -> None:
    update = bgp_update(standard_attrs(), prefix_nlri("10.2.0.0", 16), withdrawn=prefix_nlri("10.3.0.0", 16))
    bmp_server.parse_bgp_update(update, PEER_KEY)
    assert [r["prefix"] for r in bmp_server.bmp_routes[PEER_KEY]["advertised"]] == ["10.2.0.0/16"]


def test_bgp_update_ignores_non_update_and_short_messages() -> None:
    keepalive = b"\xff" * 16 + struct.pack("!HB", 19, 4) + b"\x00" * 4
    bmp_server.parse_bgp_update(keepalive, PEER_KEY)
    bmp_server.parse_bgp_update(b"\xff" * 10, PEER_KEY)
    assert PEER_KEY not in bmp_server.bmp_routes


def test_bgp_update_truncated_nlri_adds_nothing() -> None:
    update = bgp_update(standard_attrs(), bytes([24, 10]))  # prefix needs 3 bytes, only 1 present
    bmp_server.parse_bgp_update(update, PEER_KEY)
    assert bmp_server.bmp_routes[PEER_KEY]["advertised"] == []


def flowspec_mp_reach() -> bytes:
    components = b"\x01\x18\x0a\x00\x00" + b"\x03\x01\x06" + b"\x05\x01\x00\x50"
    return struct.pack("!HB", 1, 133) + b"\x00" + b"\x00" + struct.pack("!H", len(components)) + components


def test_flowspec_components() -> None:
    rule = bmp_server.parse_flowspec_components(b"\x01\x18\x0a\x00\x00" + b"\x02\x20\xc0\x00\x02\x01" + b"\x03\x01\x11")
    assert rule == {"destination": "10.0.0.0/24", "source": "192.0.2.1/32", "protocol": 17}
    assert bmp_server.parse_flowspec_components(b"\x63") is None
    assert bmp_server.parse_flowspec_components(b"") is None


def test_flowspec_nlri_and_update() -> None:
    rules = bmp_server.parse_flowspec_nlri(flowspec_mp_reach())
    assert rules == [{"destination": "10.0.0.0/24", "protocol": 6, "dest_port": 80}]

    attrs = path_attr(0x40, 1, b"\x00") + path_attr(0x90, 14, flowspec_mp_reach())
    bmp_server.parse_bgp_update(bgp_update(attrs, b""), PEER_KEY)
    stored = bmp_server.bmp_routes[PEER_KEY]["advertised"]
    assert len(stored) == 1
    assert stored[0]["type"] == "flowspec"
    assert stored[0]["rule"]["destination"] == "10.0.0.0/24"
    assert stored[0]["origin"] == "IGP"


def test_flowspec_nlri_garbage() -> None:
    assert bmp_server.parse_flowspec_nlri(b"\x00\x01") == []
    assert bmp_server.parse_flowspec_nlri(b"\x00\x01\x85\x00\x00\x00\xff") == []


def vpn_mp_reach() -> bytes:
    label = bytes([0x00, 0x06, 0x41])  # label 100, bottom of stack
    rd = struct.pack("!HHI", 0, 65000, 100)
    prefix = socket.inet_aton("10.1.1.0")[:3]
    nlri = bytes([(3 + 8 + 3) * 8]) + label + rd + prefix
    next_hop = b"\x00" * 8 + socket.inet_aton("192.0.2.1")
    return struct.pack("!HB", 1, 128) + bytes([len(next_hop)]) + next_hop + b"\x00" + nlri


def test_vpn_nlri_and_update() -> None:
    assert bmp_server.parse_vpn_nlri(vpn_mp_reach()) == [
        {"prefix": "10.1.1.0/24", "rd": "65000:100", "labels": [100], "next_hop": "192.0.2.1"}
    ]
    attrs = path_attr(0x90, 14, vpn_mp_reach())
    bmp_server.parse_bgp_update(bgp_update(attrs, b""), PEER_KEY)
    stored = bmp_server.bmp_routes[PEER_KEY]["advertised"]
    assert [(r["type"], r["rd"], r["labels"]) for r in stored] == [("vpn", "65000:100", [100])]


def test_vpn_nlri_short() -> None:
    assert bmp_server.parse_vpn_nlri(b"\x00\x01") == []


# --- BMP message handling ----------------------------------------------------------


async def test_initiation_message_has_no_state_effect(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="bmp-server")
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_INITIATION, b"\x00\x02\x00\x04test"), "c1")
    assert "Initiation message from c1" in caplog.text
    assert bmp_server.bmp_peers == {}


async def test_peer_up_registers_peer() -> None:
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_PEER_UP, per_peer_header()), "c1")
    peer = bmp_server.bmp_peers[PEER_KEY]
    assert peer["address"] == "192.0.2.1"
    assert peer["as"] == 65001
    assert peer["bgp_id"] == "1.1.1.1"


async def test_peer_down_drops_the_peer_and_its_routes() -> None:
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_PEER_UP, per_peer_header()), "c1")
    await bmp_server.handle_bmp_message(
        route_monitoring(bgp_update(standard_attrs(), prefix_nlri("10.1.0.0", 24))), "c1"
    )
    down = bmp_message(bmp_server.BMP_MSG_TYPE_PEER_DOWN, per_peer_header() + b"\x01")
    await bmp_server.handle_bmp_message(down, "c1")
    assert PEER_KEY not in bmp_server.bmp_peers
    assert PEER_KEY not in bmp_server.bmp_routes


async def test_a_closed_bmp_session_drops_the_peers_only_it_reported() -> None:
    up = bmp_message(bmp_server.BMP_MSG_TYPE_PEER_UP, per_peer_header())
    other = bmp_message(bmp_server.BMP_MSG_TYPE_PEER_UP, per_peer_header(address="192.0.2.2"))
    await bmp_server.handle_bmp_message(up, "c1")
    await bmp_server.handle_bmp_message(up, "c2")  # both daemons report this peer
    await bmp_server.handle_bmp_message(other, "c1")
    bmp_server.forget_connection("c1")
    assert set(bmp_server.bmp_peers) == {PEER_KEY}  # c2 still holds it
    bmp_server.forget_connection("c2")
    assert bmp_server.bmp_peers == {}


async def test_termination_drops_the_connections_peers() -> None:
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_PEER_UP, per_peer_header()), "c1")
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_TERMINATION, b""), "c1")
    assert bmp_server.bmp_peers == {}


async def test_peers_of_a_disconnected_client_are_not_listed() -> None:
    import asyncio

    server = await asyncio.start_server(bmp_server.handle_bmp_client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(bmp_message(bmp_server.BMP_MSG_TYPE_PEER_UP, per_peer_header()))
    await writer.drain()
    for _ in range(50):
        if bmp_server.bmp_peers:
            break
        await asyncio.sleep(0.02)
    assert PEER_KEY in bmp_server.bmp_peers
    writer.close()
    await writer.wait_closed()
    for _ in range(50):
        if not bmp_server.bmp_peers:
            break
        await asyncio.sleep(0.02)
    assert bmp_server.bmp_peers == {}
    server.close()
    await server.wait_closed()


async def test_peer_down_for_unknown_peer_is_ignored() -> None:
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_PEER_DOWN, per_peer_header()), "c1")
    assert bmp_server.bmp_peers == {}


async def test_route_monitoring_registers_peer_and_routes() -> None:
    update = bgp_update(standard_attrs(), prefix_nlri("198.51.100.0", 24))
    await bmp_server.handle_bmp_message(route_monitoring(update, post_policy=True), "c1")
    assert PEER_KEY in bmp_server.bmp_peers
    advertised = bmp_server.bmp_routes[PEER_KEY]["advertised"]
    assert [r["prefix"] for r in advertised] == ["198.51.100.0/24"]
    assert advertised[0]["as_path"] == [65001, 65002]
    assert bmp_server.bmp_routes[PEER_KEY]["received"] == []


async def test_route_monitoring_adj_rib_in_is_received() -> None:
    update = bgp_update(standard_attrs(), prefix_nlri("198.51.100.0", 24))
    await bmp_server.handle_bmp_message(route_monitoring(update, post_policy=False), "c1")
    assert [r["prefix"] for r in bmp_server.bmp_routes[PEER_KEY]["received"]] == ["198.51.100.0/24"]


async def test_statistics_report_is_accepted() -> None:
    stats_body = per_peer_header() + struct.pack("!I", 1) + struct.pack("!HHI", 7, 4, 12)
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_STATISTICS, stats_body), "c1")
    assert bmp_server.bmp_peers == {}
    assert dict(bmp_server.bmp_routes) == {}


async def test_termination_and_mirroring_messages(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="bmp-server")
    termination = bmp_message(bmp_server.BMP_MSG_TYPE_TERMINATION, b"\x00\x01\x00\x02\x00\x00")
    await bmp_server.handle_bmp_message(termination, "c9")
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_ROUTE_MIRRORING, b""), "c9")
    assert "Termination message from c9" in caplog.text
    assert "Route mirroring message from c9" in caplog.text


async def test_invalid_input_is_survived(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="bmp-server")
    await bmp_server.handle_bmp_message(b"\x03\x00", "c2")
    assert "Invalid BMP header from c2" in caplog.text
    await bmp_server.handle_bmp_message(bmp_message(99, b""), "c2")
    assert "Unknown message type 99 from c2" in caplog.text
    # truncated per-peer header and garbage BGP payload leave no state
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_PEER_UP, b"\x00" * 10), "c2")
    await bmp_server.handle_bmp_message(route_monitoring(b"\xde\xad\xbe\xef" * 10), "c2")
    assert bmp_server.bmp_peers == {PEER_KEY: bmp_server.bmp_peers[PEER_KEY]}
    assert bmp_server.bmp_routes[PEER_KEY]["advertised"] == []
    assert bmp_server.bmp_routes[PEER_KEY]["received"] == []


# --- /flowspec asks the GoBGP daemons, not one fixed node -----------------------------------------


class StubHandler(BaseHTTPRequestHandler):
    """A container manager (/daemons) and a unified daemon API (/flowspec) in one: every name resolves to loopback."""

    daemons: list[dict[str, str]] = []
    rules: list[dict[str, Any]] = []
    asked: list[str] = []

    def do_GET(self) -> None:
        if self.path == "/daemons":
            body = json.dumps(self.daemons)
        else:
            type(self).asked.append(self.headers["Host"].split(":")[0])
            body = json.dumps({"rules": self.rules})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[StubHandler]]:
    server = HTTPServer(("127.0.0.1", 0), StubHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = str(server.server_address[1])
    monkeypatch.setenv("CONTAINER_MANAGER_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("FLOWSPEC_API_PORT", port)
    monkeypatch.delenv("FLOWSPEC_API_HOST", raising=False)
    StubHandler.asked = []
    StubHandler.rules = [{"match": {"destination": "10.0.0.0/24", "protocol": 6}, "actions": {"action": "discard"}}]
    yield StubHandler
    server.shutdown()
    server.server_close()


def test_flowspec_asks_every_running_gobgp_daemon_and_lists_a_rule_once(stub: type[StubHandler]) -> None:
    stub.daemons = [
        {"name": "127.0.0.1", "daemon_type": "gobgp", "status": "running"},
        {"name": "localhost", "daemon_type": "gobgp", "status": "running"},
        {"name": "frr1", "daemon_type": "frr", "status": "running"},
        {"name": "gobgp9", "daemon_type": "gobgp", "status": "exited"},
    ]
    body = TestClient(bmp_server.app).get("/flowspec").json()
    assert sorted(stub.asked) == ["127.0.0.1", "localhost"]  # not frr1, not the stopped daemon, not a fixed 'gobgp1'
    assert body["count"] == 1 and body["rules"][0]["daemon"] == "127.0.0.1" and "error" not in body


def test_flowspec_takes_the_daemon_from_the_request(stub: type[StubHandler]) -> None:
    stub.daemons = []
    body = TestClient(bmp_server.app).get("/flowspec", params={"daemon": "localhost"}).json()
    assert stub.asked == ["localhost"] and body["daemons"] == ["localhost"] and body["count"] == 1


def test_flowspec_with_no_gobgp_daemon_is_empty_not_an_error(stub: type[StubHandler]) -> None:
    stub.daemons = [{"name": "frr1", "daemon_type": "frr", "status": "running"}]
    body = TestClient(bmp_server.app).get("/flowspec").json()
    assert body == {"source": "gobgp_api", "rules": [], "count": 0, "daemons": []}


async def test_stats_report_peers_routes_and_the_message_rate() -> None:
    """GET /bmp/stats: the BMP page called it and got a 404 (T-9), so it showed 0 peers while three were listed."""
    client = TestClient(bmp_server.app)
    empty = client.get("/stats").json()
    assert (empty["total_peers"], empty["active_peers"], empty["total_routes"], empty["total_prefixes"]) == (0, 0, 0, 0)
    assert empty["messages_per_second"] == 0

    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_PEER_UP, per_peer_header()), "c1")
    update = bgp_update(standard_attrs(), prefix_nlri("198.51.100.0", 24))
    await bmp_server.handle_bmp_message(route_monitoring(update, post_policy=True), "c1")
    await bmp_server.handle_bmp_message(route_monitoring(update, post_policy=False), "c1")

    stats = client.get("/stats").json()
    assert stats["total_peers"] == 1 and stats["active_peers"] == 1
    assert stats["total_routes"] == 2  # advertised and received
    assert stats["total_prefixes"] == 1  # the same prefix
    assert stats["messages_per_second"] == round(3 / bmp_server.RATE_WINDOW_SECONDS, 2)
    assert datetime.fromisoformat(stats["last_update"]) == bmp_server.last_message_at


async def test_stats_drop_a_peer_that_went_away_and_old_messages() -> None:
    client = TestClient(bmp_server.app)
    await bmp_server.handle_bmp_message(bmp_message(bmp_server.BMP_MSG_TYPE_PEER_UP, per_peer_header()), "c1")
    bmp_server.message_times[0] -= bmp_server.RATE_WINDOW_SECONDS + 1
    assert client.get("/stats").json()["messages_per_second"] == 0
    bmp_server.forget_connection("c1")
    assert client.get("/stats").json()["total_peers"] == 0
