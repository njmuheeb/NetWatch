"""TCP port/service checking for explicitly authorised targets.

NetWatch opens TCP connections only to a host and port list the user
provided. It performs a simple connect + optional banner read. There is no
scanning logic, no concurrency across many hosts, no stealth behaviour and
no attempt to bypass security controls.

The check states are:
    * ``open``    - the TCP handshake succeeded (service is listening).
    * ``closed``  - the host refused the connection (nothing listening).
    * ``timeout`` - no response within the timeout (filtered/blocked or host down).
"""

from __future__ import annotations

import logging
import socket
from typing import List, Optional

from ..config.defaults import SERVICES
from ..models.results import PORT_CLOSED, PORT_OPEN, PORT_TIMEOUT, PortResult
from .validators import validate_port, validate_target

logger = logging.getLogger("netwatch.network.ports")

# Common TCP ports checked by default (SSH, Telnet, SMTP, DNS, HTTP,
# POP3, IMAP, HTTPS, SMB, RDP ...).
DEFAULT_PORT_LIST = [22, 23, 25, 53, 80, 110, 143, 443, 445, 3389]

_REFUSED_CODES = {socket.errno.ECONNREFUSED}
if hasattr(socket, "errno") and hasattr(socket.errno, "ECONNRESET"):
    _REFUSED_CODES.add(socket.errno.ECONNRESET)


def service_name(port: int) -> str:
    """Return the well-known service name for a port (or 'unknown')."""
    if port in SERVICES:
        return SERVICES[port]
    try:
        return socket.getservbyport(port)
    except (OSError, OverflowError):
        return "unknown"


def _connect(host: str, port: int, timeout_sec: float) -> PortResult:
    """Open a TCP connection to ``host:port`` and optionally grab a banner."""
    result = PortResult(host=host, port=port, service=service_name(port))
    sock: Optional[socket.socket] = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout_sec)
        try:
            sock.connect((host, port))
        except socket.timeout:
            result.status = PORT_TIMEOUT
            result.detail = "no response within timeout (filtered or blocked)"
            return result
        except OSError as exc:
            err = exc.errno if exc.errno is not None else exc
            if err in _REFUSED_CODES or "refused" in str(exc).lower():
                result.status = PORT_CLOSED
                result.detail = "connection refused (nothing listening)"
            else:
                result.status = PORT_TIMEOUT
                result.detail = "connect failed: %s" % (type(exc).__name__,)
            return result
        # Connected -> OPEN. Try to read a short banner for identification.
        result.status = PORT_OPEN
        try:
            sock.settimeout(1.5)
            banner = sock.recv(256)
            result.banner = banner.decode("utf-8", errors="replace").strip()[:120]
        except (socket.timeout, OSError):
            result.banner = ""
        return result
    except OSError as exc:
        result.status = PORT_TIMEOUT
        result.detail = "socket error: %s" % (type(exc).__name__,)
        return result
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def check_port(host: str, port: int, timeout_sec: Optional[float] = None) -> PortResult:
    """Check a single TCP port on ``host``."""
    timeout_sec = timeout_sec or 3.0
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        return PortResult(host=host, port=port, service="invalid", status=PORT_TIMEOUT,
                          detail="invalid port number")
    valid, reason = validate_target(host)
    if not valid:
        return PortResult(host=host, port=port, service="invalid", status=PORT_TIMEOUT,
                          detail=reason)
    return _connect(host.strip(), port, timeout_sec)


def is_valid_port_list(port_list: object) -> bool:
    """Check that every entry in a nonempty port list is a valid TCP port."""
    return (
        isinstance(port_list, (list, tuple))
        and bool(port_list)
        and all(isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= 65535 for p in port_list)
    )


def parse_port_list(text: str) -> List[int]:
    """Parse explicit port numbers, rejecting invalid tokens and empty groups."""
    parsed = []
    for group in text.split(","):
        for token in group.split() or ("",):
            port = validate_port(token) if token.isascii() and token.isdecimal() else None
            if port is None:
                raise ValueError("enter TCP port numbers from 1 to 65535.")
            parsed.append(port)
    return parsed


def check_ports(
    host: str,
    ports: Optional[List[int]] = None,
    timeout_sec: Optional[float] = None,
    port_names: Optional[dict] = None,
) -> List[PortResult]:
    """Check the given ports, using common ports only when ``ports`` is None.

    An invalid target, an empty list, or a list with any invalid entry returns
    no results and makes no connections.
    """
    if ports is None:
        ports = DEFAULT_PORT_LIST
    if not is_valid_port_list(ports):
        return []
    valid, reason = validate_target(host)
    if not valid:
        logger.warning("Cannot check TCP ports: %s", reason)
        return []
    host = host.strip()
    timeout_sec = timeout_sec or 3.0
    if port_names is None:
        port_names = SERVICES
    results: List[PortResult] = []
    for port in ports:
        result = _connect(host, port, timeout_sec)
        result.service = port_names.get(port, service_name(port))
        results.append(result)
    return results


def default_ports() -> List[int]:
    """Return the default common TCP port list (from configuration)."""
    return list(DEFAULT_PORT_LIST)
