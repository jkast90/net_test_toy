from collections.abc import Callable
from typing import Any

import pytest
from netstream_common.interfaces import BGPManager
from netstream_common.models import PolicyDefinition


class _Full(BGPManager):
    def advertise_route(self, prefix: str, cidr: str, **kwargs: Any) -> dict[str, Any]:
        return {"success": True, "route": f"{prefix}/{cidr}", **kwargs}

    def withdraw_route(self, prefix: str, cidr: str) -> dict[str, Any]:
        return {"success": True}

    def configure_neighbor(self, ip: str, remote_asn: int, **kwargs: Any) -> dict[str, Any]:
        return {"success": True}

    def delete_neighbor(self, ip: str) -> dict[str, Any]:
        return {"success": True}

    def get_all_neighbors_full_state(self) -> list[dict[str, Any]]:
        return []

    def create_or_update_policy(self, name: str, policy: PolicyDefinition) -> dict[str, Any]:
        return {"success": True}

    def delete_policy(self, name: str) -> dict[str, Any]:
        return {"success": True}


class _Partial(BGPManager):
    def advertise_route(self, prefix: str, cidr: str, **kwargs: Any) -> dict[str, Any]:
        return {}


def _instantiate(cls: Callable[[int, str], BGPManager]) -> BGPManager:
    return cls(65000, "1.1.1.1")


def test_abstract_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError, match="abstract"):
        _instantiate(BGPManager)


def test_partial_implementation_rejected() -> None:
    with pytest.raises(TypeError, match="abstract"):
        _instantiate(_Partial)


def test_full_implementation_works() -> None:
    mgr = _Full(65000, "1.1.1.1")
    assert (mgr.asn, mgr.router_id) == (65000, "1.1.1.1")
    assert mgr.advertise_route("10.0.0.0", "24", next_hop="1.1.1.2") == {
        "success": True,
        "route": "10.0.0.0/24",
        "next_hop": "1.1.1.2",
    }


def test_optional_features_raise_not_implemented() -> None:
    mgr = _Full(65000, "1.1.1.1")
    with pytest.raises(NotImplementedError, match="_Full does not support FlowSpec"):
        mgr.add_flowspec_rule("ipv4", {}, {})
    with pytest.raises(NotImplementedError, match="_Full does not support BMP"):
        mgr.add_bmp_server("127.0.0.1")
