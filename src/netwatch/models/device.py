"""The Device model - an authorized host that NetWatch may monitor.

A Device is only created from input entered by the user. NetWatch never
discovers or probes arbitrary hosts on its own; every monitored target is
explicitly authorized here.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .results import STATE_OFFLINE, STATE_ONLINE, STATE_PROBE_ERROR, STATE_UNKNOWN, STATE_WARNING

DEVICE_TYPES = ["Router", "Switch", "Server", "PC", "Printer", "Access Point", "Firewall", "Other"]


@dataclass
class ProbeRecord:
    """One recorded probe in a device's history ring buffer."""

    timestamp: str
    latency_ms: Optional[float]
    ok: bool


@dataclass
class Device:
    """Monitored endpoint and the metrics collected about it."""

    name: str
    ip: str  # IPv4 address or hostname entered by the user
    description: str = ""
    device_type: str = "Other"
    enabled: bool = True
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    # Runtime metrics ---------------------------------------------------------
    total_checks: int = 0
    success_checks: int = 0
    failed_checks: int = 0
    consecutive_failures: int = 0
    last_latency_ms: Optional[float] = None
    avg_latency_ms: Optional[float] = None
    last_packet_loss_pct: Optional[float] = None
    uptime_pct: Optional[float] = None
    last_success: Optional[str] = None
    last_failure: Optional[str] = None
    last_check: Optional[str] = None
    last_status: str = STATE_UNKNOWN
    history: List[ProbeRecord] = field(default_factory=list)
    history_size: int = 60
    last_probe_error: Optional[str] = None
    last_probe_error_at: Optional[str] = None

    # -- serialisation --------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-friendly dictionary of this device."""
        return {
            "id": self.id,
            "name": self.name,
            "ip": self.ip,
            "description": self.description,
            "device_type": self.device_type,
            "enabled": self.enabled,
            "metrics": {
                "total_checks": self.total_checks,
                "success_checks": self.success_checks,
                "failed_checks": self.failed_checks,
                "consecutive_failures": self.consecutive_failures,
                "last_latency_ms": self.last_latency_ms,
                "avg_latency_ms": self.avg_latency_ms,
                "last_packet_loss_pct": self.last_packet_loss_pct,
                "uptime_pct": self.uptime_pct,
                "last_success": self.last_success,
                "last_failure": self.last_failure,
                "last_check": self.last_check,
                "last_status": self.last_status,
                "last_probe_error": self.last_probe_error,
                "last_probe_error_at": self.last_probe_error_at,
                "history_size": self.history_size,
                "history": [dict(record.__dict__) for record in self.history],
            },
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Device":
        """Build a Device from a previously exported dictionary."""
        metrics = data.get("metrics", {}) or {}
        total_checks = int(metrics.get("total_checks", 0))
        success_checks = int(metrics.get("success_checks", 0))
        uptime_pct = None
        if total_checks > 0:
            saved_uptime = metrics.get("uptime_pct")
            uptime_pct = (
                float(saved_uptime) if saved_uptime is not None
                else round(success_checks / total_checks * 100.0, 2)
            )
        history = [
            ProbeRecord(
                timestamp=str(item.get("timestamp", "")),
                latency_ms=item.get("latency_ms"),
                ok=bool(item.get("ok")),
            )
            for item in metrics.get("history", [])
        ]
        return cls(
            id=str(data.get("id", "") or uuid.uuid4().hex[:12]),
            name=str(data.get("name", "")),
            ip=str(data.get("ip", "")),
            description=str(data.get("description", "")),
            device_type=str(data.get("device_type", "Other")),
            enabled=bool(data.get("enabled", True)),
            total_checks=total_checks,
            success_checks=success_checks,
            failed_checks=int(metrics.get("failed_checks", 0)),
            consecutive_failures=int(metrics.get("consecutive_failures", 0)),
            last_latency_ms=metrics.get("last_latency_ms"),
            avg_latency_ms=metrics.get("avg_latency_ms"),
            last_packet_loss_pct=metrics.get("last_packet_loss_pct"),
            uptime_pct=uptime_pct,
            last_success=metrics.get("last_success"),
            last_failure=metrics.get("last_failure"),
            last_check=metrics.get("last_check"),
            last_status=str(metrics.get("last_status", STATE_UNKNOWN)),
            last_probe_error=metrics.get("last_probe_error"),
            last_probe_error_at=metrics.get("last_probe_error_at"),
            history=history,
            history_size=max(int(metrics.get("history_size", 60)), 5),
        )

    # -- metric recording -------------------------------------------------------
    @property
    def status_label(self) -> str:
        """Human-readable status for display purposes."""
        return self.last_status.upper()

    def record_probe(
        self,
        *,
        ok: bool,
        avg_latency_ms: Optional[float],
        packet_loss_pct: Optional[float],
        timestamp: str,
        history_size: Optional[int] = None,
    ) -> None:
        """Record a measured ICMP result, including a completed check with no replies."""
        self.total_checks += 1
        if ok:
            self.success_checks += 1
            self.consecutive_failures = 0
            self.last_success = timestamp
            self.last_latency_ms = avg_latency_ms
            self.last_packet_loss_pct = packet_loss_pct
        else:
            self.failed_checks += 1
            self.consecutive_failures += 1
            self.last_failure = timestamp
            self.last_latency_ms = None
            self.last_packet_loss_pct = packet_loss_pct if packet_loss_pct is not None else 100.0

        self.last_check = timestamp
        if self.total_checks > 0:
            self.uptime_pct = round(self.success_checks / self.total_checks * 100.0, 2)

        # Maintain a small latency history (average of successful checks only).
        size = history_size or self.history_size
        self.history.append(ProbeRecord(timestamp=timestamp, latency_ms=self.last_latency_ms, ok=ok))
        self.history = self.history[-size:]
        recent = [r.latency_ms for r in self.history if r.latency_ms is not None and r.ok]
        self.avg_latency_ms = round(sum(recent) / len(recent), 2) if recent else None

    def record_probe_error(self, *, detail: str, timestamp: str) -> None:
        """Save the latest execution error without adding a measured check."""
        self.last_status = STATE_PROBE_ERROR
        self.last_probe_error = detail
        self.last_probe_error_at = timestamp

    def apply_status(self, status: str) -> None:
        """Store the state derived from the last measured check."""
        self.last_status = status

    def derive_status(self, latency_warn_ms: float, loss_warn_pct: float) -> str:
        """Derive a display state from the most recent measured results."""
        if self.last_check is None and self.total_checks == 0:
            return STATE_UNKNOWN
        # If the most recent probe received no replies the device is offline.
        recent_history = self.history
        if recent_history and not recent_history[-1].ok:
            return STATE_OFFLINE
        loss = self.last_packet_loss_pct if self.last_packet_loss_pct is not None else 0.0
        latency = self.last_latency_ms if self.last_latency_ms is not None else 0.0
        if recent_history and recent_history[-1].ok and (loss >= loss_warn_pct or latency >= latency_warn_ms):
            return STATE_WARNING
        if self.success_checks == 0:
            return STATE_UNKNOWN
        return STATE_ONLINE
