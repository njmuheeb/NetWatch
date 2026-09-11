"""Dashboard rendering (overview of monitored devices and activity)."""

from __future__ import annotations

from typing import List

from ..core.activity import get_recent_events
from ..models.results import STATE_OFFLINE, STATE_ONLINE, STATE_UNKNOWN, STATE_WARNING
from ..monitoring.store import DeviceStore
from ..monitoring.summary import compute_summary
from .console import colored_status, hline, style
from .console import _CYAN, _GREEN, _RED, _YELLOW  # noqa: PLC2701 (shared ANSI palette)

_STATUS_LABEL = {
    STATE_ONLINE: "Online",
    STATE_OFFLINE: "Offline",
    STATE_WARNING: "Warning",
    STATE_UNKNOWN: "Unknown",
}


def _card(value, label, color=None):
    value_text = style(str(value), color=color, bold=True)
    return f"{value_text:>8}   {label}"


def print_dashboard(store: DeviceStore, activity_path: str = "") -> None:
    """Print the main dashboard to stdout."""
    summary = compute_summary(store)
    total = int(summary["total"])
    width = hline()
    print(style("  Network Dashboard", bold=True))
    print(width)
    print()
    print(
        _card(total, "Monitored devices", _CYAN),
        _card(summary["online"], "Online", _GREEN),
        _card(summary["offline"], "Offline", _RED),
    )
    print()
    print(
        _card(summary["warning"], "Warning", _YELLOW),
        _card(_avg_latency(summary["avg_latency_ms"]), "Average latency", _CYAN),
    )
    print()
    print(style("  Device state", bold=True))
    print(style("  " + hline("-", 40), dim=True))
    enabled = [d for d in store.all() if d.enabled]
    if not enabled:
        print(style("  No devices configured yet. Add devices to start monitoring.", _YELLOW))
    for device in enabled:
        icon = colored_status(str(device.last_status).upper())
        latency = f"{device.last_latency_ms:.1f} ms" if device.last_latency_ms is not None else "-"
        loss = f"{device.last_packet_loss_pct:.1f}%" if device.last_packet_loss_pct is not None else "-"
        name = style(device.name, bold=True)
        print(f"  {icon}  {name:<20} {device.ip:<16} {device.device_type:<12} {latency:>9}  loss {loss}")
    print()
    print(style("  Recent failures", bold=True))
    failures = summary["recent_failures"]
    if failures:
        for device in failures:
            print(
                f"  {colored_status('OFFLINE')}  {style(device.name, bold=True):<20} "
                f"last fail: {device.last_failure or '-'}  "
                f"(consecutive: {device.consecutive_failures})"
            )
    else:
        print(style("  None - all recently probed devices are healthy.", _GREEN))
    print()
    if activity_path:
        events = get_recent_events(activity_path, limit=6)
        if events:
            print(style("  Recent monitoring activity", bold=True))
            for event in events:
                ts = str(event.get("timestamp", ""))[11:19]
                print(
                    f"  {style(ts, dim=True)}  {event.get('device','')[:18]:<18} "
                    f"{event.get('operation',''):<12} {colored_status(str(event.get('result','')).upper())}"
                )
    print(width)


def _avg_latency(value) -> str:
    if value is None:
        return "-"
    return f"{value:.1f} ms"
