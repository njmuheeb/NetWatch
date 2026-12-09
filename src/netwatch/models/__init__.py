"""Data models shared across NetWatch."""

from .device import DEVICE_TYPES, Device, ProbeRecord
from .finding import SEVERITY_CRITICAL, SEVERITY_INFO, SEVERITY_WARNING, Finding
from .results import (
    PORT_CLOSED,
    PORT_OPEN,
    PORT_TIMEOUT,
    RESULT_ERROR,
    RESULT_OFFLINE,
    RESULT_ONLINE,
    RESULT_WARNING,
    STATE_OFFLINE,
    STATE_ONLINE,
    STATE_PROBE_ERROR,
    STATE_UNKNOWN,
    STATE_WARNING,
    DnsResult,
    PingResult,
    PortResult,
)

__all__ = [
    "DEVICE_TYPES",
    "Device",
    "ProbeRecord",
    "Finding",
    "SEVERITY_CRITICAL",
    "SEVERITY_WARNING",
    "SEVERITY_INFO",
    "PingResult",
    "PortResult",
    "DnsResult",
    "PORT_OPEN",
    "PORT_CLOSED",
    "PORT_TIMEOUT",
    "RESULT_ONLINE",
    "RESULT_OFFLINE",
    "RESULT_WARNING",
    "RESULT_ERROR",
    "STATE_ONLINE",
    "STATE_OFFLINE",
    "STATE_WARNING",
    "STATE_UNKNOWN",
    "STATE_PROBE_ERROR",
]
