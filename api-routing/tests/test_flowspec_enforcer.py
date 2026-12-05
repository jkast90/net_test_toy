import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ENFORCER_PATH = Path(__file__).resolve().parents[2] / "docker_base" / "frr-unified" / "flowspec_enforcer.py"


def load_enforcer() -> ModuleType:
    # The script lives in a directory with a hyphen and is not a package: load it by path.
    spec = importlib.util.spec_from_file_location("flowspec_enforcer", ENFORCER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["flowspec_enforcer"] = module
    spec.loader.exec_module(module)
    return module


fe = load_enforcer()


def rule(**kwargs: Any) -> Any:
    return fe.FlowSpecRule(**kwargs)


def completed(stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args="", returncode=returncode, stdout=stdout, stderr="")


def test_iptables_match_for_tcp_with_ports() -> None:
    r = rule(src_addr="198.51.100.0/24", dest_addr="203.0.113.9/32", protocol=6, dest_port=80, src_port=1024)
    assert r.to_iptables_match() == "-s 198.51.100.0/24 -d 203.0.113.9/32 -p tcp --dport 80 --sport 1024"


def test_iptables_match_ignores_ports_for_icmp_and_names_unknown_protocols() -> None:
    assert rule(protocol=1, dest_port=80).to_iptables_match() == "-p icmp"
    assert rule(protocol=47).to_iptables_match() == "-p 47"
    assert rule().to_iptables_match() == ""


def test_action_is_drop_for_zero_or_missing_rate_and_accept_for_policing() -> None:
    assert rule().to_iptables_action() == "-j DROP"
    assert rule(rate=0).to_iptables_action() == "-j DROP"
    assert rule(rate=2.5).to_iptables_action() == "-j ACCEPT"


def test_rate_conversion_to_kbit() -> None:
    assert rule().get_rate_kbit() == 0
    assert rule(rate=2.5).get_rate_kbit() == 2500


def test_tc_u32_match_covers_addresses_and_protocol_but_not_ports() -> None:
    r = rule(src_addr="1.1.1.0/24", dest_addr="2.2.2.2/32", protocol=17, dest_port=53)
    assert r.to_tc_u32_match() == "match ip src 1.1.1.0/24 match ip dst 2.2.2.2/32 match ip protocol 17 0xff"


def test_description() -> None:
    r = rule(src_addr="1.1.1.1/32", dest_addr="2.2.2.2/32", protocol=6, dest_port=80, src_port=1, rate=0.5)
    assert r.description() == "src=1.1.1.1/32 dst=2.2.2.2/32 proto=6 dport=80 sport=1 rate=0.5Mbps"
    assert rule().description() == ""


def test_equality_and_hash_ignore_the_rate() -> None:
    assert rule(dest_addr="1.1.1.1/32", rate=1) == rule(dest_addr="1.1.1.1/32", rate=9)
    assert hash(rule(dest_addr="1.1.1.1/32", rate=1)) == hash(rule(dest_addr="1.1.1.1/32", rate=9))
    assert rule(dest_addr="1.1.1.1/32") != rule(dest_addr="1.1.1.2/32")
    assert rule() != "not a rule"


def test_tc_filter_id_is_in_range() -> None:
    assert 1 <= rule(dest_addr="1.1.1.1/32").get_tc_filter_id() <= 65535


FLOWSPEC_OUTPUT = """\
BGP flowspec entry: (flags 0x418)
	Destination Address 203.0.113.9/32
	Source Address 198.51.100.0/24
	IP Protocol = 6
	Destination Port = 80
	FS:rate 1.5
BGP flowspec entry: (flags 0x418)
	Destination Address 192.0.2.0/24
	Source Port = 53
	FS:discard
"""


def test_get_flowspec_routes_parses_vtysh_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fe, "run_cmd", lambda cmd, check=True: completed(FLOWSPEC_OUTPUT))
    first, second = fe.get_flowspec_routes()
    assert first == rule(dest_addr="203.0.113.9/32", src_addr="198.51.100.0/24", protocol=6, dest_port=80)
    assert first.rate == 1.5
    assert second.dest_addr == "192.0.2.0/24"
    assert second.src_port == 53
    assert second.rate is None


def test_get_flowspec_routes_returns_nothing_when_vtysh_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fe, "run_cmd", lambda cmd, check=True: completed("", returncode=1))
    assert fe.get_flowspec_routes() == []


def test_get_existing_rules_skips_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    output = "Chain FLOWSPEC (1 references)\nnum  target  prot\n1    DROP    tcp  --  0.0.0.0/0\n2    ACCEPT  all\n"
    monkeypatch.setattr(fe, "run_cmd", lambda cmd, check=True: completed(output))
    assert fe.get_existing_rules() == {"DROP    tcp  --  0.0.0.0/0", "ACCEPT  all"}


def test_network_interfaces_strip_peer_suffix_and_default_to_eth0(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fe, "run_cmd", lambda cmd, check=True: completed("eth0@if5\neth1\n"))
    assert fe.get_network_interfaces() == ["eth0", "eth1"]
    monkeypatch.setattr(fe, "run_cmd", lambda cmd, check=True: completed(""))
    assert fe.get_network_interfaces() == ["eth0"]


def test_add_drop_rule_builds_the_iptables_command(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[str] = []

    def record(cmd: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        commands.append(cmd)
        return completed()

    monkeypatch.setattr(fe, "run_cmd", record)
    assert fe.add_iptables_rule(rule(dest_addr="203.0.113.9/32", protocol=6, dest_port=80))
    assert commands == ["iptables -A FLOWSPEC -d 203.0.113.9/32 -p tcp --dport 80 -j DROP"]


def test_add_rate_limited_rule_also_sets_up_tc(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[str] = []

    def record(cmd: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        commands.append(cmd)
        return completed("eth0\n")

    monkeypatch.setattr(fe, "run_cmd", record)
    r = rule(dest_addr="203.0.113.9/32", rate=2.0)
    assert fe.add_iptables_rule(r)
    assert commands[0] == "iptables -A FLOWSPEC -d 203.0.113.9/32 -j ACCEPT"
    prio = r.get_tc_filter_id() & 0xFF
    assert any(
        c == f"tc filter add dev eth0 parent ffff: protocol ip prio {prio} u32 match ip dst 203.0.113.9/32 "
        "police rate 2000kbit burst 250000 drop flowid :1"
        for c in commands
    )


def test_rule_without_a_match_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fe, "run_cmd", lambda cmd, check=True: pytest.fail("must not run"))
    assert fe.add_iptables_rule(rule()) is False
    assert fe.add_tc_filter(rule(rate=1.0)) is False
    assert fe.add_tc_filter(rule()) is True  # DROP rules need no tc


def test_failed_iptables_command_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(cmd: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, cmd, stderr="boom")

    monkeypatch.setattr(fe, "run_cmd", fail)
    assert fe.add_iptables_rule(rule(dest_addr="1.1.1.1/32")) is False


def test_sync_rules_adds_new_and_removes_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    added: list[Any] = []
    removed: list[Any] = []

    def add(r: Any) -> bool:
        added.append(r)
        return True

    def remove(r: Any) -> bool:
        removed.append(r)
        return True

    monkeypatch.setattr(fe, "add_iptables_rule", add)
    monkeypatch.setattr(fe, "remove_iptables_rule", remove)
    stale, keep, new = rule(dest_addr="1.1.1.1/32"), rule(dest_addr="2.2.2.2/32"), rule(dest_addr="3.3.3.3/32")
    current = {hash(stale): stale, hash(keep): keep}
    result = fe.sync_rules(current, [keep, new])
    assert added == [new]
    assert removed == [stale]
    assert set(result) == {hash(keep), hash(new)}


def test_cleanup_flushes_unhooks_deletes_the_chain_and_exits(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[str] = []

    def record(cmd: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        commands.append(cmd)
        return completed()

    monkeypatch.setattr(fe, "run_cmd", record)
    with pytest.raises(SystemExit) as exc:
        fe.cleanup()
    assert exc.value.code == 0
    assert commands == [
        "iptables -F FLOWSPEC",
        "iptables -D FORWARD -j FLOWSPEC",
        "iptables -D INPUT -j FLOWSPEC",
        "iptables -X FLOWSPEC",
    ]
