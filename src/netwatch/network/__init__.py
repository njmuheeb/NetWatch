"""Networking operations: information, validation, DNS, ping, ports.

All targets handled by this package must come from validated user input
(see :mod:`netwatch.network.validators`). No arbitrary scanning,
exploitation, evasion or security-control bypass behaviour exists here.

Note: the low-level ICMP function lives in the ``netwatch.network.ping``
sub-module (import it as ``from netwatch.network.ping import ping``).
"""

from . import dns_utils, info, ping, ports, validators
from .dns_utils import resolve_hostname, resolve_to_ip, reverse_lookup
from .info import NetInfo, collect_network_info
from .ports import check_port, check_ports, default_ports, service_name
from .validators import (
    classify_target,
    sanitize_target,
    validate_hostname,
    validate_ipv4,
    validate_port,
    validate_target,
)

__all__ = [
    "collect_network_info",
    "NetInfo",
    "dns_utils",
    "info",
    "ping",
    "ports",
    "validators",
    "resolve_hostname",
    "resolve_to_ip",
    "reverse_lookup",
    "check_port",
    "check_ports",
    "default_ports",
    "service_name",
    "validate_ipv4",
    "validate_hostname",
    "validate_port",
    "validate_target",
    "classify_target",
    "sanitize_target",
]
