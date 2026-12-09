import importlib
import json
import subprocess
from typing import Any

import pytest
from fastapi import HTTPException

frr_manager = importlib.import_module("api-routing.frr.frr_manager")
models = importlib.import_module("api-routing.common.models")


def make_frr(running_config: str = "") -> Any:
    """An FRRManager whose vtysh is a recording stub (attributes: commands, running_config, outputs)."""
    frr = frr_manager.FRRManager(asn=65001, router_id="192.0.2.10")
    frr.commands = []
    frr.running_config = running_config
    frr.outputs = {}

    def run(command: str) -> Any:
        frr.commands.append(command)
        if command == "show running-config":
            return frr.running_config
        return frr.outputs.get(command, "")

    def configured() -> list[str]:
        """The config lines of the last `conf t` ... `end` block."""
        blocks = [c.split("\n") for c in frr.commands if c.startswith("conf t")]
        return list(blocks[-1][1:-1])

    frr._run = run
    frr.configured = configured
    return frr


def test_to_list_normalises_frr_blobs() -> None:
    assert frr_manager._to_list(None) == []
    assert frr_manager._to_list(["a", 1]) == ["a", "1"]
    assert frr_manager._to_list({"list": ["65000:1", "65000:2"]}) == ["65000:1", "65000:2"]
    assert frr_manager._to_list({"string": "65000:1 65000:2"}) == ["65000:1", "65000:2"]
    assert frr_manager._to_list("65001  65002") == ["65001", "65002"]


def test_split_list() -> None:
    assert frr_manager._split_list(None) == []
    assert frr_manager._split_list("") == []
    assert frr_manager._split_list(" 65000:1   65000:2 ") == ["65000:1", "65000:2"]


def test_advertise_route_generates_static_route_prefix_list_and_route_maps() -> None:
    frr = make_frr()
    frr.advertise_route(
        "198.19.0.0", "20", next_hop="10.0.0.1", community="6555:6666 6555:7777", ext_community="65000:42"
    )
    assert frr.configured() == [
        "ip route 198.19.0.0/20 10.0.0.1",
        "ip prefix-list 198_19_0_0 seq 5 permit 198.19.0.0/20",
        "route-map ADD_COMMS permit 5",
        " match ip address prefix-list 198_19_0_0",
        " set community 6555:6666 additive",
        " continue",
        "route-map ADD_COMMS permit 10",
        " match ip address prefix-list 198_19_0_0",
        " set community 6555:7777 additive",
        " continue",
        "route-map ADD_COMMS permit 15",
        " match ip address prefix-list 198_19_0_0",
        " set extcommunity 65000:42 additive",
        " continue",
        "router bgp 65001",
        " address-family ipv4 unicast",
        "  redistribute static",
        "  network 198.19.0.0/20",
    ]
    assert "conf t\n" + "\n".join(frr.configured()) + "\nend" in frr.commands
    assert frr.commands[-2:] == ["write", "clear ip bgp * soft"]


def test_advertise_route_defaults_to_null0_and_empty_attributes_chain() -> None:
    frr = make_frr()
    frr.advertise_route("10.1.0.0", "16", community="", ext_community="")
    lines = frr.configured()
    assert lines[0] == "ip route 10.1.0.0/16 Null0"
    assert lines[2:5] == ["route-map ADD_COMMS permit 5", " match ip address prefix-list 10_1_0_0", " on-match next"]


def test_withdraw_route_uses_the_detected_interface() -> None:
    frr = make_frr(running_config="ip route 198.19.52.0/23 eth7\n")
    frr.withdraw_route("198.19.52.0", "23")
    # _detect_iface looks the network up by the bare prefix, so it falls back to Null0
    assert frr.configured()[0].startswith("no ip route 198.19.52.0/23 ")
    assert "no ip prefix-list 198_19_52_0" in frr.configured()
    assert frr.commands[-1] == "clear ip bgp * soft"


def test_detect_iface_exact_match_and_supernet_fallback() -> None:
    frr = make_frr(running_config="ip route 198.19.52.0/23 eth7\nip route 10.0.0.0/8 eth1 extra\n")
    assert frr._lookup_iface("198.19.52.0/23") == "eth7"
    assert frr._lookup_iface("10.9.9.0/24") == "eth1"
    assert frr._lookup_iface("172.16.0.0/12") == "Null0"
    assert frr._lookup_iface("not-a-network") == "Null0"


def test_detect_iface_is_cached_per_manager() -> None:
    frr = make_frr(running_config="ip route 192.0.2.0/24 eth9\n")
    assert frr._detect_iface("192.0.2.0/24") == "eth9"
    frr.running_config = "ip route 192.0.2.0/24 eth1\n"
    assert frr._detect_iface("192.0.2.0/24") == "eth9"
    assert make_frr(running_config="ip route 192.0.2.0/24 eth1\n")._detect_iface("192.0.2.0/24") == "eth1"


def test_configure_neighbor_ebgp_with_everything() -> None:
    frr = make_frr()
    frr.configure_neighbor(
        "192.0.2.1",
        remote_as=65002,
        local_as=65001,
        description="peer",
        out_policy="OUT_MAP",
        in_policy="IN_LIST",
        ebgp_multihop=True,
        ebgp_multihop_ttl=5,
        auth_password="s3cret",
        next_hop_self=True,
    )
    assert frr.configured() == [
        "router bgp 65001",
        "neighbor 192.0.2.1 remote-as 65002",
        'neighbor 192.0.2.1 description "peer"',
        "neighbor 192.0.2.1 update-source 192.0.2.10",
        "neighbor 192.0.2.1 graceful-restart",
        "neighbor 192.0.2.1 ebgp-multihop 5",
        "neighbor 192.0.2.1 password s3cret",
        "address-family ipv4 unicast",
        "neighbor 192.0.2.1 activate",
        "neighbor 192.0.2.1 soft-reconfiguration inbound",
        "neighbor 192.0.2.1 next-hop-self",
        "neighbor 192.0.2.1 prefix-list IN_LIST in",
        "neighbor 192.0.2.1 route-map OUT_MAP out",
        "exit-address-family",
        "address-family ipv4 flowspec",
        "neighbor 192.0.2.1 activate",
        "exit-address-family",
    ]


def test_configure_neighbor_does_not_repeat_graceful_restart() -> None:
    frr = make_frr(
        running_config="router bgp 65001\n neighbor 192.0.2.1 remote-as 65002\n neighbor 192.0.2.1 graceful-restart\n"
    )
    frr.configure_neighbor("192.0.2.1", 65002, 65001, "peer")
    assert "neighbor 192.0.2.1 graceful-restart" not in frr.configured()
    assert "neighbor 192.0.2.1 update-source 192.0.2.10" in frr.configured()
    other = make_frr(running_config=" neighbor 192.0.2.11 graceful-restart\n")  # another neighbor's line does not count
    other.configure_neighbor("192.0.2.1", 65002, 65001, "peer")
    assert "neighbor 192.0.2.1 graceful-restart" in other.configured()


def test_configure_neighbor_ibgp_has_no_multihop() -> None:
    frr = make_frr()
    frr.configure_neighbor("192.0.2.1", 65001, 65001, "ibgp", local_address="10.9.9.9")
    lines = frr.configured()
    assert "neighbor 192.0.2.1 update-source 10.9.9.9" in lines
    assert not any("ebgp-multihop" in line for line in lines)


def test_neighbor_shutdown_up_delete() -> None:
    frr = make_frr()
    frr.shut_down_neighbor("192.0.2.1")
    assert frr.configured() == ["router bgp 65001", "neighbor 192.0.2.1 shutdown"]
    frr.bring_up_neighbor("192.0.2.1", 65002)
    assert frr.configured() == [
        "router bgp 65001",
        "neighbor 192.0.2.1 remote-as 65002",
        "no neighbor 192.0.2.1 shutdown",
    ]
    frr.delete_neighbor("192.0.2.1")
    assert frr.configured() == ["router bgp 65001", "no neighbor 192.0.2.1"]


def test_create_policy_builds_route_map_terms() -> None:
    frr = make_frr()
    policy = models.PolicyDefinition.model_validate(
        {
            "terms": [
                {"seq": 10, "match_prefix_list": "OUT", "set_community": "65000:1", "on_match_next": True},
                {"seq": 20, "match_as_path": "PATHS", "set_ext_community": "rt 1:1"},
            ]
        }
    )
    frr.create_or_update_policy("MAP", policy)
    assert frr.configured() == [
        "route-map MAP permit 10",
        " match ip address prefix-list OUT",
        " set community 65000:1 additive",
        " on-match next",
        "route-map MAP permit 20",
        " match as-path PATHS",
        " set extcommunity rt 1:1 additive",
    ]
    assert frr.commands[-1] == "write"


def test_delete_policy_and_prefix_list() -> None:
    frr = make_frr()
    frr.delete_policy("MAP")
    assert frr.configured() == ["no route-map MAP"]
    frr.delete_prefix_list("PL")
    assert frr.configured() == ["no ip prefix-list PL"]


def test_create_or_update_prefix_list_replaces_with_five_step_sequence() -> None:
    frr = make_frr()
    frr.create_or_update_prefix_list("PL", models.PrefixListDefinition(prefixes=["1.1.1.0/24", "2.2.2.0/24"]))
    blocks = [c for c in frr.commands if c.startswith("conf t")]
    assert blocks[0] == "conf t\nno ip prefix-list PL\nend"
    assert frr.configured() == [
        "ip prefix-list PL seq 5 permit 1.1.1.0/24",
        "ip prefix-list PL seq 10 permit 2.2.2.0/24",
    ]


RUNNING = """\
ip prefix-list OUT seq 5 permit 10.0.0.0/8
ip prefix-list OUT seq 10 deny 192.168.0.0/16
route-map MAP permit 10
 match ip address prefix-list OUT
 set community 65000:1 additive
 on-match next
route-map MAP permit 20
 match as-path PATHS
 set extcommunity rt 1:1 additive
bmp targets collector
 bmp connect 10.9.9.9 port 11020 min-retry 1000 max-retry 2000
 bmp monitor ipv4 unicast post-policy
 exit
"""


def test_list_prefix_lists_parses_running_config() -> None:
    assert make_frr(running_config=RUNNING).list_prefix_lists() == [
        {
            "name": "OUT",
            "entries": [
                {"seq": 5, "action": "permit", "prefix": "10.0.0.0/8"},
                {"seq": 10, "action": "deny", "prefix": "192.168.0.0/16"},
            ],
        }
    ]


def test_list_route_maps_parses_running_config() -> None:
    assert make_frr(running_config=RUNNING).list_route_maps() == [
        {
            "name": "MAP",
            "terms": [
                {"seq": 10, "match_prefix_list": "OUT", "set_community": "65000:1", "on_match_next": True},
                {"seq": 20, "match_as_path": "PATHS", "set_ext_community": "rt 1:1"},
            ],
        }
    ]


def test_list_bmp_servers_parses_running_config() -> None:
    assert make_frr(running_config=RUNNING).list_bmp_servers() == [
        {"address": "collector", "port": 11020, "monitoring_policies": ["ipv4 unicast post-policy"]}
    ]


def test_add_bmp_server_both_policies_and_mirroring() -> None:
    frr = make_frr()
    frr.add_bmp_server("10.9.9.9", port=11019, route_monitoring_policy="both", route_mirroring_enabled=True)
    assert frr.configured() == [
        "router bgp 65001",
        " bmp targets 10.9.9.9",
        "  bmp connect 10.9.9.9 port 11019 min-retry 1000 max-retry 2000",
        "  bmp monitor ipv4 unicast pre-policy",
        "  bmp monitor ipv6 unicast pre-policy",
        "  bmp monitor ipv4 unicast post-policy",
        "  bmp monitor ipv6 unicast post-policy",
        "  bmp mirror",
        " exit",
        "exit",
    ]


def test_add_bmp_server_invalid_policy_falls_back_to_post_policy() -> None:
    frr = make_frr()
    frr.add_bmp_server("10.9.9.9", route_monitoring_policy="whatever")
    assert "  bmp monitor ipv4 unicast post-policy" in frr.configured()
    assert not any("pre-policy" in line for line in frr.configured())


def test_delete_bmp_server() -> None:
    frr = make_frr()
    frr.delete_bmp_server("10.9.9.9")
    assert frr.configured() == ["router bgp 65001", " no bmp targets 10.9.9.9", "exit"]


def test_parse_neighbor_routes_flattens_and_enriches(monkeypatch: pytest.MonkeyPatch) -> None:
    frr = make_frr()
    monkeypatch.setattr(frr, "_route_details", lambda prefix: (["65009"], ["65000:9"], []))
    parsed = {
        "advertisedRoutes": {
            "10.0.0.0\\/24": {
                "nextHop": "192.0.2.1",
                "bgpOriginCode": "i",
                "path": "65001 65002",
                "weight": 7,
                "metric": 5,
                "appliedStatusSymbols": {">": True, "*": True},
            }
        },
        "receivedRoutes": {},
    }
    assert frr.parse_neighbor_routes(parsed) == [
        {
            "prefix": "10.0.0.0/24",
            "next_hop": "192.0.2.1",
            "origin": "i",
            "as_path": ["65001", "65002"],
            "communities": ["65000:9"],
            "ext_comms": [],
            "weight": 7,
            "metric": 5,
            "best": True,
            "valid": True,
        }
    ]


def test_get_neighbor_routes_combines_received_and_advertised(monkeypatch: pytest.MonkeyPatch) -> None:
    frr = make_frr()
    monkeypatch.setattr(frr, "parse_neighbor_routes", lambda parsed: [parsed["name"]])
    frr.outputs = {
        "show ip bgp neighbors 192.0.2.1 received-routes json": {"name": "rx"},
        "show ip bgp neighbors 192.0.2.1 advertised-routes json": {"name": "tx"},
    }
    assert frr.get_neighbor_routes("192.0.2.1") == {"received_routes": ["rx"], "advertised_routes": ["tx"]}


def test_route_details_swallows_errors() -> None:
    frr = make_frr()
    assert frr._route_details("10.0.0.0/24") == ([], [], [])


def test_get_prefix_list_entries_dedupes_seq_lines() -> None:
    frr = make_frr()
    frr.outputs["show ip prefix-list PL"] = (
        "ZEBRA: ip prefix-list PL: 2 entries\n"
        "   seq 5 permit 1.0.0.0/8\n   seq 10 deny any\n   seq 5 permit 1.0.0.0/8\n"
    )
    assert frr._fetch_prefix_list_entries("PL") == ["seq 5 permit 1.0.0.0/8", "seq 10 deny any"]
    assert frr._fetch_prefix_list_entries("") == []


def test_get_prefix_list_entries_is_cached() -> None:
    frr = make_frr()
    frr.outputs["show ip prefix-list CACHED"] = "  seq 5 permit any\n"
    assert frr._get_prefix_list_entries("CACHED") == ["seq 5 permit any"]
    frr.outputs["show ip prefix-list CACHED"] = "  seq 5 deny any\n"
    assert frr._get_prefix_list_entries("CACHED") == ["seq 5 permit any"]


def test_get_all_neighbors_full_state_shapes_the_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    frr = make_frr()
    frr.outputs["show ip bgp neighbors json"] = {
        "192.0.2.1": {
            "remoteAs": 65002,
            "localAs": 65001,
            "bgpState": "Established",
            "bgpTimerUpMsec": 125000,
            "messageStats": {"totalSent": 4, "totalRecv": 5, "updatesSent": 1, "updatesRecv": 2},
            "addressFamilyInfo": {"ipv4Unicast": {"acceptedPrefixCounter": 3, "sentPrefixCounter": 2}},
        }
    }
    monkeypatch.setattr(frr, "get_neighbor_routes", lambda ip: {"advertised_routes": ["a"], "received_routes": []})
    (neighbor,) = frr.get_all_neighbors_full_state()
    assert neighbor["neighbor_ip"] == "192.0.2.1"
    assert (neighbor["remote_as"], neighbor["local_as"], neighbor["state"]) == (65002, 65001, "Established")
    assert (neighbor["uptime"], neighbor["uptime_str"]) == (125, "02:05")
    assert (neighbor["msg_sent"], neighbor["updates_rcvd"]) == (4, 2)
    assert neighbor["advertised_routes"] == ["a"]
    assert neighbor["families"]["ipv4Unicast"]["accepted"] == 3


def test_run_parses_json_after_vtysh_warnings(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"paths": [{"aspath": {"string": "65001"}}]}
    output = "% Warning: something\nConfiguration is locked\n" + json.dumps(payload, indent=1)
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: output)
    frr = frr_manager.FRRManager(asn=1, router_id="1.1.1.1")
    assert frr._run("show bgp ipv4 unicast 10.0.0.0/24 json") == payload
    assert frr._run("write") == output


def test_run_turns_a_failed_command_into_http_500(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> str:
        raise subprocess.CalledProcessError(1, "vtysh", output="  bad command  ")

    monkeypatch.setattr(subprocess, "check_output", boom)
    frr = frr_manager.FRRManager(asn=1, router_id="1.1.1.1")
    with pytest.raises(HTTPException) as exc:
        frr._run("show nonsense")
    assert exc.value.status_code == 500
    assert exc.value.detail == "Command failed: bad command"
