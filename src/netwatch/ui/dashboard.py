"""Dashboard rendering (overview of monitored devices and activity)."""

from __future__ import annotations

from ..core.activity import get_recent_events
from ..models.results import STATE_PROBE_ERROR
from ..monitoring.store import DeviceStore
from ..monitoring.summary import compute_summary
from .console import colored_status, format_latency_ms, format_percent, format_probe_error, hline, style
from .console import _CYAN, _GREEN, _RED, _YELLOW  # noqa: PLC2701 (shared ANSI palette)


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
        _card(format_latency_ms(summary["avg_latency_ms"]), "Average latency", _CYAN),
    )
    if summary[STATE_PROBE_ERROR]:
        print(_card(summary[STATE_PROBE_ERROR], "Probe errors", _YELLOW))
    print()
    print(style("  Device state", bold=True))
    print(style("  " + hline("-", 40), dim=True))
    enabled = [d for d in store.all() if d.enabled]
    if not enabled:
        print(style("  No devices configured yet. Add devices to start monitoring.", _YELLOW))
    for device in enabled:
        probe_error = device.last_status == STATE_PROBE_ERROR
        icon = colored_status(device.last_status)
        latency = format_latency_ms(device.last_latency_ms)
        loss = format_percent(device.last_packet_loss_pct)
        name = style(device.name, bold=True)
        measured = "last measured latency: " if probe_error else ""
        print(f"  {icon}  {name:<20} {device.ip:<16} {device.device_type:<12} {measured}{latency:>9}  loss {loss}")
        if probe_error or device.last_probe_error or device.last_probe_error_at:
            detail = format_probe_error(device.last_probe_error, device.last_probe_error_at)
            print(style(f"      Last probe error: {detail}", _YELLOW))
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
        print(style("  No measured non-replies recorded.", dim=True))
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
