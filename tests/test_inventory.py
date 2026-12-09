"""IPv4 inventory parsing handles mixed-address Windows gateway fields."""

import pytest

from netwatch.network.info import interfaces_from_windows, parse_windows_ipconfig


@pytest.mark.parametrize(
    ("continuation", "gateway"), [("192.0.2.1", "192.0.2.1"), ("0.0.0.0", None)]
)
def test_windows_default_gateway_prefers_valid_ipv4(continuation, gateway):
    text = (
        "Ethernet adapter Lab:\n"
        "   IPv4 Address. . . . . . . . . . . : 192.0.2.10(Preferred)\n"
        "   Subnet Mask . . . . . . . . . . . : 255.255.255.0\n"
        "   Default Gateway . . . . . . . . . : fe80::1%12\n"
        f"                                       {continuation}\n"
    )
    (adapter,) = interfaces_from_windows(parse_windows_ipconfig(text))
    assert adapter["gateway"] == gateway
