import pytest
from netknight.tool_runner import build_command


def test_ping_command() -> None:
    cmd = build_command("ping", {"host": "10.0.0.1", "count": 3, "interval": 0.2, "size": 64, "flood": True})
    assert cmd == ["ping", "-c", "3", "10.0.0.1", "-i", "0.2", "-s", "64", "-f"]


def test_ping_binds_source_ip() -> None:
    assert build_command("ping", {"host": "h", "source_ip": "1.2.3.4"}) == ["ping", "-I", "1.2.3.4", "-c", "5", "h"]


def test_traceroute_reads_max_hops() -> None:
    assert build_command("traceroute", {"host": "h", "maxHops": 8}) == ["traceroute", "-m", "8", "h"]
    assert build_command("traceroute", {"host": "h"}) == ["traceroute", "-m", "30", "h"]


def test_hping_flags() -> None:
    cmd = build_command("hping", {"host": "h", "protocol": "udp", "syn": True, "dest_port": 80, "count": 2})
    assert cmd == ["hping3", "--udp", "-S", "-p", "80", "-c", "2", "h"]


def test_iperf_client_and_server() -> None:
    client = build_command("iperf", {"server": "s", "port": 5000, "duration": 7, "protocol": "udp"})
    assert client == ["iperf3", "-c", "s", "-p", "5000", "-t", "7", "--udp"]
    server = build_command("iperf", {"server_mode": True})
    assert server == ["iperf3", "-s", "-p", "5201", "--one-off"]


def test_curl_is_a_bash_loop() -> None:
    cmd = build_command("curl", {"host": "http://h", "path": "/x", "count": 2, "sleep": 1, "method": "post"})
    assert cmd[:2] == ["bash", "-c"]
    assert cmd[2] == "for ((i=1;i<=2;i++)); do curl http://h/x -X POST; sleep 1; done"


def test_http_server_command() -> None:
    cmd = build_command("http_server", {"port": 9000, "bind": "0.0.0.0", "directory": "/srv"})
    assert cmd == ["python3", "-m", "http.server", "9000", "--bind", "0.0.0.0", "--directory", "/srv"]


def test_unknown_tool_raises() -> None:
    with pytest.raises(ValueError, match="Unsupported tool: nmap"):
        build_command("nmap", {})
