"""Dashboard summary calculations over the device store."""

from __future__ import annotations

from typing import Dict, List

from ..models.device import Device
from ..models.results import STATE_OFFLINE, STATE_ONLINE, STATE_UNKNOWN, STATE_WARNING
from .store import DeviceStore


def compute_summary(store: DeviceStore) -> Dict[str, object]:
    """Aggregate dashboard statistics (see README dashboard section)."""
    devices = store.all()
    stats: Dict[str, object] = {
        "total": len(devices),
        "enabled": len([d for d in devices if d.enabled]),
        "online": 0,
        "offline": 0,
        "warning": 0,
        "unknown": 0,
        "avg_latency_ms": None,
        "recent_failures": [],
        "recent_activity": [],
    }

    latencies: List[float] = []
    failures: List[Device] = []
    for device in devices:
        state = device.last_status or STATE_UNKNOWN
        stats[state if state in (STATE_ONLINE, STATE_OFFLINE, STATE_WARNING) else "unknown"] = (
            int(stats.get(state if state in (STATE_ONLINE, STATE_OFFLINE, STATE_WARNING) else "unknown", 0)) + 1
        )
        if device.last_latency_ms is not None:
            latencies.append(float(device.last_latency_ms))
        if device.last_status == STATE_OFFLINE or device.consecutive_failures > 0:
            failures.append(device)

    if latencies:
        stats["avg_latency_ms"] = round(sum(latencies) / len(latencies), 2)
    stats["recent_failures"] = sorted(
        failures, key=lambda d: d.last_failure or "", reverse=True
    )[:10]
    stats["recent_activity"] = []
    return stats


def counts_by_state(store: DeviceStore) -> Dict[str, int]:
    """Return {state: count} for the enabled devices (dashboard friendly)."""
    counts = {STATE_ONLINE: 0, STATE_OFFLINE: 0, STATE_WARNING: 0, STATE_UNKNOWN: 0}
    for device in store.all():
        state = device.last_status
        counts[state if state in counts else STATE_UNKNOWN] += 1
    return counts
