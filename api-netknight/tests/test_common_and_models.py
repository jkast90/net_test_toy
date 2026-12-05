from typing import Any

import pytest
from netknight.common import clean_params
from netknight.models import HttpServerArgs, IperfArgs, PingArgs, TracerouteArgs
from pydantic import ValidationError


def test_clean_params_drops_none_and_empty_strings() -> None:
    params: dict[str, Any] = {"host": "10.0.0.1", "count": 0, "path": "", "size": None, "flood": False}
    assert clean_params(params) == {"host": "10.0.0.1", "count": 0, "flood": False}


def test_ping_defaults() -> None:
    args = PingArgs(host="10.0.0.1")
    assert args.count == 5
    assert args.interval is None
    assert args.flood is False


def test_ping_blank_number_is_rejected() -> None:
    # Blank strings are stripped by clean_params before the models see them.
    with pytest.raises(ValidationError):
        PingArgs.model_validate({"host": "h", "interval": "  "})


@pytest.mark.parametrize("count", [0, 101])
def test_ping_count_out_of_range(count: int) -> None:
    with pytest.raises(ValidationError):
        PingArgs(host="h", count=count)


def test_traceroute_uses_wire_name_max_hops() -> None:
    assert TracerouteArgs(host="h").maxHops == 30
    assert TracerouteArgs.model_validate({"host": "h", "maxHops": 12}).maxHops == 12
    with pytest.raises(ValidationError):
        TracerouteArgs.model_validate({"host": "h", "maxHops": 256})


def test_iperf_protocol_is_tcp_or_udp() -> None:
    assert IperfArgs(server="s").protocol == "tcp"
    assert IperfArgs(server="s").port == 5201
    with pytest.raises(ValidationError):
        IperfArgs.model_validate({"server": "s", "protocol": "sctp"})


def test_http_server_defaults() -> None:
    args = HttpServerArgs()
    assert (args.port, args.bind, args.directory) == (8080, None, "/tmp")
