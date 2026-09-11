"""Report generation service.

Builds a complete, timestamped network-health report and exports it as
JSON, CSV, a self-contained HTML document and (when ``openpyxl`` is
installed) a native Excel workbook. Data collection runs live
checks only against devices present in the user's authorized device store.

The heavy lifting (checks, findings) is delegated to the troubleshooting
assistant; this module assembles and serialises. For tests, ``diag_fn``
can be injected to avoid any real network activity.
"""

from __future__ import annotations

import csv
import datetime
import json
import logging
import os
from typing import Any, Callable, Dict, List, Optional

from .. import __version__
from ..config.app_config import AppConfig
from ..core.activity import ActivityLog
from ..models.results import STATE_ONLINE, STATE_OFFLINE, STATE_UNKNOWN, STATE_WARNING
from ..monitoring.engine import apply_ping_result
from ..monitoring.store import DeviceStore
from ..network.info import NetInfo, collect_network_info
from .templates import render_html

logger = logging.getLogger("netwatch.reports.service")

# Column layout shared by the CSV and XLSX exports.
DEVICE_FIELDS = [
    "name", "ip", "device_type", "description", "enabled", "status",
    "uptime_pct", "last_latency_ms", "avg_latency_ms", "last_packet_loss_pct",
    "total_checks", "success_checks", "failed_checks", "consecutive_failures",
    "last_success", "last_failure", "last_check",
]
CONNECTIVITY_FIELDS = [
    "host", "target", "resolved_ip", "status", "sent", "received",
    "packet_loss_pct", "min_ms", "avg_ms", "max_ms", "error", "checked_at",
]
PORT_FIELDS = ["host", "target", "port", "service", "status", "banner", "detail"]
FINDING_FIELDS = ["target", "severity", "title", "detail", "suggestions"]


def _timestamp_stem(now: Optional[datetime.datetime] = None) -> str:
    moment = now or datetime.datetime.now()
    return "netwatch_report_" + moment.strftime("%Y%m%d_%H%M%S")


def _fmt(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 2)
    return value


def _device_row(device) -> Dict[str, Any]:
    return {
        "id": device.id,
        "name": device.name,
        "ip": device.ip,
        "description": device.description,
        "device_type": device.device_type,
        "enabled": device.enabled,
        "status": device.last_status,
        "uptime_pct": device.uptime_pct,
        "last_latency_ms": _fmt(device.last_latency_ms),
        "avg_latency_ms": _fmt(device.avg_latency_ms),
        "last_packet_loss_pct": _fmt(device.last_packet_loss_pct),
        "total_checks": device.total_checks,
        "success_checks": device.success_checks,
        "failed_checks": device.failed_checks,
        "consecutive_failures": device.consecutive_failures,
        "last_success": device.last_success,
        "last_failure": device.last_failure,
        "last_check": device.last_check,
    }


def build_report_data(
    config: AppConfig,
    store: DeviceStore,
    activity: Optional[ActivityLog] = None,
    run_live: bool = True,
    diag_fn: Optional[Callable] = None,
    net_info: Optional[NetInfo] = None,
) -> Dict[str, Any]:
    """Collect everything needed for a report into one JSON-safe dictionary."""
    now = datetime.datetime.now().isoformat(timespec="seconds")
    diag = diag_fn or _diag_target

    # Local system / network facts.
    try:
        info = net_info or collect_network_info()
        network_dict = info.to_dict()
        system_dict = {"hostname": info.hostname, "os": info.os}
    except Exception as exc:  # information gathering must never block a report
        logger.warning("Network information collection failed: %s", exc)
        network_dict = {}
        system_dict = {"hostname": "", "os": {}}

    devices: List[Dict[str, Any]] = []
    connectivity: List[Dict[str, Any]] = []
    ports: List[Dict[str, Any]] = []
    findings: List[Dict[str, Any]] = []

    enabled = [d for d in store.all() if d.enabled]
    for device in enabled:
        if run_live:
            outcome = diag(device, config, activity=activity)
        else:
            outcome = None

        if outcome is not None:
            context = outcome.get("context")
            ping_result = context.ping if context is not None else None
            latency_warn = float(config.get("monitoring", "latency_warn_ms", default=150.0))
            loss_warn = float(config.get("monitoring", "packet_loss_warn_pct", default=20.0))
            if ping_result is not None:
                apply_ping_result(device, ping_result, latency_warn, loss_warn)
            elif context is not None and context.dns_resolved is False:
                # Hostname that failed DNS -> treat as unreachable/offline.
                from ..models.results import PingResult

                failed = PingResult(
                    target=device.ip, sent=0, received=0, packet_loss_pct=100.0,
                    status="OFFLINE", error=context.dns_error,
                )
                apply_ping_result(device, failed, latency_warn, loss_warn)

            for entry in _connectivity_entries(outcome, device):
                connectivity.append(entry)
            for entry in _port_entries(outcome, device):
                ports.append(entry)
            for finding in outcome.get("findings", []):
                row = finding.to_dict()
                row["target"] = device.name
                findings.append(row)
        devices.append(_device_row(device))

    # Refresh summary AFTER live updates so numbers reflect the latest state.
    counts = _state_counts(devices)
    latency_values = [d["last_latency_ms"] for d in devices if d.get("last_latency_ms") is not None]
    avg_latency = round(sum(latency_values) / len(latency_values), 2) if latency_values else None

    return {
        "generator": {
            "name": "NetWatch",
            "version": __version__,
            "generated_at": now,
            "note": (
                "Generated locally. Checks were performed only against devices "
                "explicitly configured by the operator."
            ),
        },
        "system": system_dict,
        "network": network_dict,
        "summary": {
            "total_devices": len(devices),
            "online": counts[STATE_ONLINE],
            "offline": counts[STATE_OFFLINE],
            "warning": counts[STATE_WARNING],
            "unknown": counts[STATE_UNKNOWN],
            "avg_latency_ms": avg_latency,
        },
        "devices": devices,
        "connectivity": connectivity,
        "ports": ports,
        "findings": findings,
    }


def _state_counts(device_rows: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {STATE_ONLINE: 0, STATE_OFFLINE: 0, STATE_WARNING: 0, STATE_UNKNOWN: 0}
    for row in device_rows:
        state = row.get("status")
        counts[state if state in counts else STATE_UNKNOWN] += 1
    return counts


def _connectivity_entries(outcome: Dict[str, Any], device) -> List[Dict[str, Any]]:
    context = outcome.get("context")
    if context is None or context.ping is None:
        return []
    ping = context.ping
    return [
        {
            "host": device.name,
            "target": device.ip,
            "resolved_ip": context.resolved_addresses[0] if context.resolved_addresses else None,
            "status": ping.status,
            "sent": ping.sent,
            "received": ping.received,
            "packet_loss_pct": round(ping.packet_loss_pct, 2),
            "min_ms": _fmt(ping.min_ms),
            "avg_ms": _fmt(ping.avg_ms),
            "max_ms": _fmt(ping.max_ms),
            "error": ping.error,
            "checked_at": _iso_now(),
        }
    ]


def _port_entries(outcome: Dict[str, Any], device) -> List[Dict[str, Any]]:
    context = outcome.get("context")
    if context is None:
        return []
    entries = []
    for result in context.port_results:
        entries.append(
            {
                "host": device.name,
                "target": device.ip,
                "port": result.port,
                "service": result.service,
                "status": result.status,
                "banner": result.banner,
                "detail": result.detail,
            }
        )
    return entries


# ---------------------------------------------------------------------------
# Serialisers
# ---------------------------------------------------------------------------
def write_json(data: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, default=str)


def write_csv(data: Dict[str, Any], directory: str, stem: str) -> List[str]:
    """Write CSV exports (devices / connectivity / ports / findings)."""
    written: List[str] = []

    def _dump(filename: str, fieldnames: List[str], rows: List[Dict[str, Any]]) -> None:
        path = os.path.join(directory, filename)
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow({key: "" if row.get(key) is None else row.get(key) for key in fieldnames})
        written.append(path)

    _dump(f"{stem}_devices.csv", DEVICE_FIELDS, data.get("devices", []))
    _dump(f"{stem}_connectivity.csv", CONNECTIVITY_FIELDS, data.get("connectivity", []))
    _dump(f"{stem}_ports.csv", PORT_FIELDS, data.get("ports", []))
    _dump(
        f"{stem}_findings.csv",
        FINDING_FIELDS,
        [
            {**row, "suggestions": " | ".join(row.get("suggestions", []))}
            for row in data.get("findings", [])
        ],
    )
    return written


def write_html(data: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(render_html(data))


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def generate_report(
    config: AppConfig,
    store: DeviceStore,
    activity: Optional[ActivityLog] = None,
    run_live: bool = True,
    out_dir: Optional[str] = None,
    stem: Optional[str] = None,
    diag_fn: Optional[Callable] = None,
    net_info: Optional[NetInfo] = None,
) -> Dict[str, str]:
    """Generate JSON + CSV + HTML (+ XLSX) reports. Returns ``{kind: path}``.

    ``diag_fn`` is an injectable diagnostic function used by tests; by
    default each device goes through :func:`_diag_target`. ``net_info``
    lets tests supply local network facts without invoking the OS.
    """
    out_dir = out_dir or config.report_dir
    stem = stem or _timestamp_stem()
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"report directory is not writable: {out_dir} ({exc})") from exc

    data = build_report_data(
        config, store, activity=activity, run_live=run_live,
        diag_fn=diag_fn, net_info=net_info,
    )

    paths: Dict[str, str] = {}
    json_path = os.path.join(out_dir, f"{stem}.json")
    html_path = os.path.join(out_dir, f"{stem}.html")
    xlsx_path = os.path.join(out_dir, f"{stem}.xlsx")
    write_json(data, json_path)
    write_html(data, html_path)
    paths["json"] = json_path
    paths["html"] = html_path
    try:
        from .xlsx import write_xlsx

        write_xlsx(data, xlsx_path)
        paths["xlsx"] = xlsx_path
    except ImportError:
        logger.warning(
            "openpyxl is not installed - skipping the Excel (.xlsx) report. "
            "Install it with: pip install openpyxl"
        )
    csv_paths = write_csv(data, out_dir, stem)
    paths["csv_dir"] = out_dir
    paths["csv"] = csv_paths
    logger.info("Report exported: %s", json_path)
    return paths


def _diag_target(device, config: AppConfig, activity: Optional[ActivityLog] = None) -> Dict[str, Any]:
    """Default diagnostic: full DNS + ping + web-port check for one device."""
    from ..troubleshooting.assistant import run_troubleshooting

    return run_troubleshooting(device.ip, config, activity=activity)


def _iso_now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")
