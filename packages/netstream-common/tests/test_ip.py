from netstream_common.utils.ip import allocate_next_ip, ip_in_network, is_valid_cidr, is_valid_ip


def test_is_valid_ip() -> None:
    assert is_valid_ip("10.0.0.1")
    assert is_valid_ip("2001:db8::1")
    assert not is_valid_ip("10.0.0.256")
    assert not is_valid_ip("not-an-ip")
    assert not is_valid_ip("")


def test_is_valid_cidr_bounds() -> None:
    assert is_valid_cidr(0)
    assert is_valid_cidr(24)
    assert is_valid_cidr(128)
    assert not is_valid_cidr(129)
    assert not is_valid_cidr(-1)


def test_ip_in_network() -> None:
    assert ip_in_network("10.0.0.5", "10.0.0.0/24")
    assert not ip_in_network("10.0.1.5", "10.0.0.0/24")
    assert ip_in_network("10.0.0.5", "10.0.0.7/24")  # non-strict network
    assert not ip_in_network("garbage", "10.0.0.0/24")
    assert not ip_in_network("10.0.0.5", "garbage")


def test_allocate_next_ip_skips_gateway() -> None:
    assert allocate_next_ip("10.0.0.0/24", []) == "10.0.0.2"
    assert allocate_next_ip("10.0.0.0/24", [], skip_first=0) == "10.0.0.1"


def test_allocate_next_ip_skips_used() -> None:
    assert allocate_next_ip("10.0.0.0/24", ["10.0.0.2", "10.0.0.3"]) == "10.0.0.4"


def test_allocate_next_ip_full_and_invalid() -> None:
    assert allocate_next_ip("10.0.0.0/30", ["10.0.0.2"]) is None
    assert allocate_next_ip("bogus", []) is None
