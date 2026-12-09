"""Input validation helpers.

Every value that reaches a network operation passes through these
validators first. This is a core security boundary: the networking code
below only ever receives an IP address, a hostname, or a port number
that has been explicitly typed by the user and validated here. Nothing is
ever passed to a shell - all subprocess calls use argument lists.
"""

from __future__ import annotations

import re
from typing import Optional, Tuple

_HOSTNAME_LABEL_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_IPV4_OCTET = r"(?:0|[1-9][0-9]{0,2})"
_IPV4_RE = re.compile(rf"{_IPV4_OCTET}(?:\.{_IPV4_OCTET}){{3}}")
_NUMERIC_LABEL_RE = re.compile(r"[0-9]+|0[xX][0-9A-Fa-f]+")
_IPV4_RANGE_RE = re.compile(r"(?:[0-9]+\.){3}[0-9]+-(?:(?:[0-9]+\.){3})?[0-9]+")
_TARGET_CLEAN = re.compile(r"[^A-Za-z0-9.:\-_]")


def validate_ipv4(text: str) -> bool:
    """Return True for a canonical dotted-decimal IPv4 address."""
    if not isinstance(text, str):
        return False
    address = text.strip()
    return _IPV4_RE.fullmatch(address) is not None and all(
        int(octet) <= 255 for octet in address.split(".")
    )


def validate_hostname(text: str) -> bool:
    """Return True when ``text`` is a valid hostname (RFC 1123 style).

    Accepts single DNS labels and at most one trailing FQDN dot.
    """
    if not isinstance(text, str):
        return False
    host = text.strip()
    if host.endswith("."):
        host = host[:-1]
    if not host or len(host) > 253 or _IPV4_RANGE_RE.fullmatch(host):
        return False
    labels = host.split(".")
    # An all-numeric name can be reinterpreted as a legacy IP by the OS.
    return all(_HOSTNAME_LABEL_RE.fullmatch(label) for label in labels) and not all(
        _NUMERIC_LABEL_RE.fullmatch(label) for label in labels
    )


def validate_port(text) -> Optional[int]:
    """Return the integer port when valid (1-65535), otherwise None."""
    try:
        port = int(str(text).strip())
    except (TypeError, ValueError):
        return None
    if 1 <= port <= 65535:
        return port
    return None


def classify_target(text: str) -> str:
    """Classify user input as 'ipv4', 'hostname', or 'invalid'."""
    if validate_ipv4(text):
        return "ipv4"
    if validate_hostname(text):
        return "hostname"
    return "invalid"


def sanitize_target(text: str) -> str:
    """Strip characters for display, not to turn invalid input into a target."""
    if not isinstance(text, str):
        return ""
    return _TARGET_CLEAN.sub("", text.strip())


def validate_target(text: str) -> Tuple[bool, str]:
    """Validate arbitrary user target input.

    Returns ``(is_valid, reason)``. Accepts IPv4 addresses and hostnames
    only - this intentionally rejects URLs, IP ranges, CIDR blocks, paths
    and shell metacharacters so the value is always safe to hand to the
    low-level network tools.
    """
    if classify_target(text) != "invalid":
        return True, ""
    return False, "target must be a valid IPv4 address or hostname (no IPv6, URLs, ranges, ports or special characters)"
