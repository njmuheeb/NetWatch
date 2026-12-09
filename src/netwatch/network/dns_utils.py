"""DNS helpers built on the ``socket`` standard-library module.

Resolution is deliberately blocking and OS-managed. Reverse lookups are
informational and skipped entirely for numeric loopback addresses.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import List, Optional

from ..models.results import DnsResult
from .validators import validate_ipv4


def resolve_hostname(host: str, timeout_sec: float = 3.0) -> DnsResult:
    """Resolve ``host`` (hostname) to its IPv4 addresses.

    Callers validate hostnames first. ``timeout_sec`` is retained for callers,
    but the system resolver controls its own timeout.
    """
    result = DnsResult(target=host)
    try:
        infos = socket.getaddrinfo(host.strip(), None, socket.AF_INET, socket.SOCK_STREAM)
        addresses: List[str] = []
        for info in infos:
            ip = info[4][0]
            if ip not in addresses:
                addresses.append(ip)
        result.addresses = addresses
        result.resolved = len(addresses) > 0
        if not result.resolved:
            result.error = "no A records returned"
    except socket.gaierror as exc:
        result.resolved = False
        result.error = _friendly_gaierror(exc)
    except (socket.timeout, OSError) as exc:
        result.resolved = False
        result.error = f"DNS lookup timed out or failed ({exc})"
    return result


def reverse_lookup(ip: str, timeout_sec: float = 3.0) -> Optional[str]:
    """Perform a reverse DNS (PTR) lookup for an IP literal.

    Return None for invalid input, lookup failure, or a loopback address.
    Loopback does not reach the OS resolver and does not produce a synthetic
    hostname. For other addresses the OS, not ``timeout_sec``, controls timing.
    """
    if not isinstance(ip, str):
        return None
    try:
        address = ipaddress.ip_address(ip.strip())
        mapped = address.ipv4_mapped if isinstance(address, ipaddress.IPv6Address) else None
        if address.is_loopback or (mapped is not None and mapped.is_loopback):
            return None
        hostname, _, _ = socket.gethostbyaddr(str(address))
        return hostname or None
    except (OSError, ValueError):
        return None


def resolve_to_ip(target: str, timeout_sec: float = 3.0) -> DnsResult:
    """Resolve an IP literal or hostname target to an IPv4 address list.

    Use this for targets (hostnames or IPs). For hostnames this performs a
    real lookup; IP literals are echoed back unchanged.
    """
    if not target:
        return DnsResult(target=target, resolved=False, error="empty target")
    cleaned = target.strip()
    if validate_ipv4(cleaned):
        return DnsResult(target=cleaned, resolved=True, addresses=[cleaned])
    return resolve_hostname(cleaned, timeout_sec=timeout_sec)


def _friendly_gaierror(exc: socket.gaierror) -> str:
    """Map common getaddrinfo errors to human readable messages."""
    code = getattr(exc, "errno", None)
    message = str(exc)
    if code == socket.EAI_NONAME or "Name or service not known" in message:
        return "hostname could not be resolved (NXDOMAIN / unknown host)"
    if code == socket.EAI_AGAIN:
        return "DNS server did not respond (temporary failure)"
    if "nodename nor servname" in message:
        return "hostname could not be resolved"
    return message or "DNS resolution failed"
