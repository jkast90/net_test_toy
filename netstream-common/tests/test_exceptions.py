import pytest
from netstream_common.exceptions import (
    BGPError,
    ContainerError,
    NeighborError,
    NetworkError,
    PolicyError,
    RouteError,
    TunnelError,
)
from netstream_common.exceptions.bgp import FlowSpecError
from netstream_common.exceptions.container import TopologyError


@pytest.mark.parametrize("exc", [RouteError, NeighborError, PolicyError, FlowSpecError])
def test_bgp_errors_derive_from_bgp_error(exc: type[BGPError]) -> None:
    assert issubclass(exc, BGPError)
    with pytest.raises(BGPError, match="boom"):
        raise exc("boom")


@pytest.mark.parametrize("exc", [NetworkError, TunnelError, TopologyError])
def test_container_errors_derive_from_container_error(exc: type[ContainerError]) -> None:
    assert issubclass(exc, ContainerError)
    with pytest.raises(ContainerError, match="boom"):
        raise exc("boom")


def test_families_are_distinct() -> None:
    assert not issubclass(BGPError, ContainerError)
    assert not issubclass(ContainerError, BGPError)
