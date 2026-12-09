"""Result data models shared across the networking / monitoring layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

# Device lifecycle states displayed by the UI / reports.
STATE_UNKNOWN = "unknown"
STATE_ONLINE = "online"
STATE_OFFLINE = "offline"
STATE_WARNING = "warning"
STATE_PROBE_ERROR = "probe_error"

# Connectivity statuses used for ping / port results.
RESULT_ONLINE = "ONLINE"
RESULT_OFFLINE = "OFFLINE"
RESULT_WARNING = "WARNING"
RESULT_ERROR = "ERROR"

# Port-check states.
PORT_OPEN = "open"
PORT_CLOSED = "closed"
PORT_TIMEOUT = "timeout"


@dataclass
class PingResult:
    """Outcome of one ICMP connectivity test against a target."""

    target: str
    sent: int = 0
    received: int = 0
    packet_loss_pct: Optional[float] = None
    min_ms: Optional[float] = None
    avg_ms: Optional[float] = None
    max_ms: Optional[float] = None
    latencies_ms: List[float] = field(default_factory=list)
    status: str = RESULT_OFFLINE
    error: str = ""

    @property
    def ok(self) -> bool:
        """True when at least one echo reply was received."""
        return self.received > 0

    @property
    def packet_loss_pct_display(self) -> str:
        if self.packet_loss_pct is None:
            return "N/A"
        return f"{self.packet_loss_pct:.1f}%"


@dataclass
class DnsResult:
    """Result of a DNS A/AAAA resolution (and optional reverse lookup)."""

    target: str
    resolved: bool = False
    addresses: List[str] = field(default_factory=list)
    reverse_name: Optional[str] = None
    error: str = ""


@dataclass
class PortResult:
    """Result of a single TCP port check on a host."""

    host: str
    port: int
    service: str = ""
    status: str = PORT_CLOSED  # open | closed | timeout
    banner: str = ""
    detail: str = ""
