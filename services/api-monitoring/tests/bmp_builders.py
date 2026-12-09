"""Helpers that build real BMP (RFC 7854) and BGP (RFC 4271) messages with struct."""

import socket
import struct

BMP_VERSION = 3


def bmp_message(msg_type: int, body: bytes) -> bytes:
    """BMP common header (version, total length, type) followed by body."""
    return struct.pack("!BIB", BMP_VERSION, 6 + len(body), msg_type) + body


def per_peer_header(
    address: str = "192.0.2.1",
    asn: int = 65001,
    bgp_id: str = "1.1.1.1",
    timestamp: int = 1_700_000_000,
    post_policy: bool = False,
    peer_type: int = 0,
) -> bytes:
    flags = 0x01 if post_policy else 0x00
    return (
        struct.pack("!BB", peer_type, flags)
        + b"\x00" * 8
        + b"\x00" * 12
        + socket.inet_aton(address)
        + struct.pack("!I", asn)
        + socket.inet_aton(bgp_id)
        + struct.pack("!II", timestamp, 0)
    )


def path_attr(flags: int, type_code: int, value: bytes) -> bytes:
    if flags & 0x10:
        return struct.pack("!BBH", flags, type_code, len(value)) + value
    return struct.pack("!BBB", flags, type_code, len(value)) + value


def prefix_nlri(prefix: str, length: int) -> bytes:
    return bytes([length]) + socket.inet_aton(prefix)[: (length + 7) // 8]


def bgp_update(attrs: bytes, nlri: bytes, withdrawn: bytes = b"") -> bytes:
    body = struct.pack("!H", len(withdrawn)) + withdrawn + struct.pack("!H", len(attrs)) + attrs + nlri
    return b"\xff" * 16 + struct.pack("!HB", 19 + len(body), 2) + body


def route_monitoring(update: bytes, address: str = "192.0.2.1", asn: int = 65001, post_policy: bool = False) -> bytes:
    return bmp_message(0, per_peer_header(address=address, asn=asn, post_policy=post_policy) + update)
