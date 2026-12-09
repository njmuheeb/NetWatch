"""Dashboard summary calculations over the device store."""

from __future__ import annotations

from typing import Dict, List

from ..models.device import Device
from ..models.results import STATE_OFFLINE, STATE_ONLINE, STATE_PROBE_ERROR, STATE_UNKNOWN, STATE_WARNING
from .store import DeviceStore


def compute_summary(store: DeviceStore) -> Dict[str, object]:
    """Aggregate dashboard statistics (see README dashboard section)."""
    devices = store.all()
    stats: Dict[str, object] = {
        "total": len(devices),
        "enabled": len([d for d in devices if d.enabled]),
        **_count_states(devices),
        "avg_latency_ms": None,
        "recent_failures": [],
        "recent_activity": [],
    }

    latencies: List[float] = []
    failures: List[Device] = []
    for device in devices:
        if device.last_latency_ms is not None:
            latencies.append(float(device.last_latency_ms))
        if device.last_status == STATE_OFFLINE or device.consecutive_failures > 0:
            failures.append(device)

    if latencies:
        stats["avg_latency_ms"] = round(sum(latencies) / len(latencies), 2)
    stats["recent_failures"] = sorted(
        failures, key=lambda d: d.last_failure or "", reverse=True
    )[:10]
    return stats


def counts_by_state(store: DeviceStore) -> Dict[str, int]:
    """Return {state: count} for all stored devices (dashboard friendly)."""
    return _count_states(store.all())


def _count_states(devices: List[Device]) -> Dict[str, int]:
    counts = dict.fromkeys((STATE_ONLINE, STATE_OFFLINE, STATE_WARNING, STATE_UNKNOWN, STATE_PROBE_ERROR), 0)
    for device in devices:
        state = device.last_status
        counts[state if state in counts else STATE_UNKNOWN] += 1
    return counts
