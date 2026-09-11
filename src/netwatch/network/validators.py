"""Input validation helpers.

Every value that reaches a network operation passes through these
validators first. This is a core security boundary: the networking code
below only ever receives an IP address, a hostname, or a port number
that has been explicitly typed by the user and validated here. Nothing is
ever passed to a shell - all subprocess calls use argument lists.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Optional, Tuple

_HOSTNAME_LABEL_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_TARGET_CLEAN = re.compile(r"[^A-Za-z0-9.:\-_]")


def validate_ipv4(text: str) -> bool:
    """Return True when ``text`` is a syntactically valid IPv4 address."""
    if not isinstance(text, str):
        return False
    try:
        ipaddress.IPv4Address(text.strip())
        return True
    except ValueError:
        return False


def validate_hostname(text: str) -> bool:
    """Return True when ``text`` is a valid hostname (RFC 1123 style).

    Accepts single labels too (e.g. ``router`` on a local network).
    """
    if not isinstance(text, str):
        return False
    host = text.strip().rstrip(".")
    if not host or len(host) > 253:
        return False
    labels = host.split(".")
    if len(labels) > 1 and any(not label for label in labels):
        return False
    return all(_HOSTNAME_LABEL_RE.match(label) for label in labels)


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
    """Classify user input as 'ipv4' or 'hostname'. Empty string -> 'invalid'."""
    cleaned = text.strip() if isinstance(text, str) else ""
    if not cleaned:
        return "invalid"
    if validate_ipv4(cleaned):
        return "ipv4"
    if validate_hostname(cleaned):
        return "hostname"
    return "invalid"


def sanitize_target(text: str) -> str:
    """Strip whitespace and obviously harmful characters from raw input."""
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
    kind = classify_target(text)
    if kind == "ipv4":
        return True, ""
    if kind == "hostname":
        return True, ""
    return False, "target must be a valid IPv4 address or hostname (no URLs, ranges or special characters)"
