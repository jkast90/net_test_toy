import importlib
from typing import Any

import pytest
from pydantic import ValidationError

models = importlib.import_module("api-routing.common.models")
utils = importlib.import_module("api-routing.common.utils")
common = importlib.import_module("api-routing.common")


def test_package_reexports_the_models() -> None:
    assert common.RouteAttributes is models.RouteAttributes
    assert set(common.__all__) == {
        "RouteAttributes",
        "NeighborAttributes",
        "PolicyDefinition",
        "PolicyTerm",
        "PrefixListDefinition",
        "FlowSpecRule",
        "FlowSpecMatch",
        "FlowSpecAction",
        "BmpServerConfig",
        "NetFlowConfig",
        "EventWebhook",
    }


def test_route_attributes_are_all_optional() -> None:
    attrs = models.RouteAttributes()
    assert attrs.model_dump(exclude_none=True) == {}
    assert models.RouteAttributes(med=10, next_hop="10.0.0.1").model_dump(exclude_none=True) == {
        "next_hop": "10.0.0.1",
        "med": 10,
    }


def test_route_attributes_reject_negative_med() -> None:
    with pytest.raises(ValidationError):
        models.RouteAttributes(med=-1)


def test_neighbor_defaults_and_asn_bounds() -> None:
    neighbor = models.NeighborAttributes(remote_asn=65001, local_asn=65000)
    assert neighbor.ebgp_multihop is True
    assert neighbor.ebgp_multihop_ttl == 255
    assert neighbor.next_hop_self is False
    assert neighbor.description == ""
    with pytest.raises(ValidationError):
        models.NeighborAttributes(remote_asn=0, local_asn=1)
    with pytest.raises(ValidationError):
        models.NeighborAttributes(remote_asn=1, local_asn=4294967296)
    with pytest.raises(ValidationError):
        models.NeighborAttributes.model_validate({"remote_asn": 1})


def test_policy_definition_nests_terms() -> None:
    policy = models.PolicyDefinition.model_validate({"terms": [{"seq": 10, "match_prefix_list": "OUT"}]})
    assert policy.terms[0].seq == 10
    assert policy.terms[0].on_match_next is False
    with pytest.raises(ValidationError):
        models.PolicyTerm(seq=0)


def test_prefix_list_requires_prefixes() -> None:
    assert models.PrefixListDefinition(prefixes=["1.1.1.0/24"]).prefixes == ["1.1.1.0/24"]
    with pytest.raises(ValidationError):
        models.PrefixListDefinition.model_validate({})


@pytest.mark.parametrize("action", ["accept", "discard", "rate-limit", "redirect"])
def test_flowspec_action_accepts_known_actions(action: str) -> None:
    assert models.FlowSpecAction(action=action).action == action


def test_flowspec_action_rejects_unknown_action() -> None:
    with pytest.raises(ValidationError):
        models.FlowSpecAction(action="drop")


def test_flowspec_rule_defaults_and_bounds() -> None:
    rule = models.FlowSpecRule.model_validate(
        {"match": {"destination": "203.0.113.99/32", "destination_port": 80}, "actions": {"action": "discard"}}
    )
    assert rule.family == "ipv4"
    assert rule.match.destination_port == 80
    with pytest.raises(ValidationError):
        models.FlowSpecMatch(dscp=64)
    with pytest.raises(ValidationError):
        models.FlowSpecMatch(port=70000)
    with pytest.raises(ValidationError):
        models.FlowSpecRule.model_validate({"family": "ipx", "match": {}, "actions": {"action": "accept"}})


def test_bmp_server_config_defaults() -> None:
    cfg = models.BmpServerConfig(address="10.0.0.9")
    assert (cfg.port, cfg.route_monitoring_policy, cfg.statistics_timeout) == (11019, "pre-policy", 0)
    assert cfg.route_mirroring_enabled is False
    with pytest.raises(ValidationError):
        models.BmpServerConfig(address="x", route_monitoring_policy="sometimes")


def test_netflow_config_bounds() -> None:
    cfg = models.NetFlowConfig(address="10.0.0.9")
    assert (cfg.port, cfg.version) == (2055, 10)
    with pytest.raises(ValidationError):
        models.NetFlowConfig(address="x", version=4)


def test_event_webhook_defaults() -> None:
    hook = models.EventWebhook(url="http://example.test/hook")
    assert hook.events == ["peer", "table"]
    assert hook.enabled is True


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, "00:00:00"), (59, "00:59"), (125, "02:05"), (3725, "01:02:05"), (90061, "1d 1h 1m")],
)
def test_format_uptime(seconds: int, expected: str) -> None:
    assert utils.format_uptime(seconds) == expected


def test_models_dump_round_trip() -> None:
    payload: dict[str, Any] = {"url": "http://h", "events": ["peer"], "peer_filter": "10.0.0.1", "enabled": False}
    assert models.EventWebhook.model_validate(payload).model_dump() == payload
