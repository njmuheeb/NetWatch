"""Self-contained HTML report template (no external assets).

The HTML report is built with pure string assembly. Every value inserted
from network data is HTML-escaped before it reaches the template, so a
device name or hostname can never inject markup or scripts into the file.
"""

from __future__ import annotations

import html
from typing import Any, Dict, List

from ..models.results import RESULT_ERROR, STATE_PROBE_ERROR

_CSS = """
:root {
  --bg:#0f172a; --panel:#1e293b; --border:#334155; --text:#e2e8f0;
  --muted:#94a3b8; --accent:#38bdf8;
  --ok:#22c55e; --warn:#f59e0b; --bad:#ef4444; --info:#a78bfa;
}
*{box-sizing:border-box}
body{margin:0;font-family:'Segoe UI',system-ui,-apple-system,Arial,sans-serif;
     background:var(--bg);color:var(--text);line-height:1.5}
.wrap{max-width:1080px;margin:0 auto;padding:24px}
header{border-bottom:1px solid var(--border);padding-bottom:16px;margin-bottom:20px}
h1{font-size:1.7rem;margin:0 0 4px}
h2{font-size:1.2rem;margin:28px 0 10px;color:var(--accent);
   border-left:4px solid var(--accent);padding-left:8px}
.sub{color:var(--muted);font-size:.9rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:16px 0}
.card{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:14px}
.card .n{font-size:1.8rem;font-weight:700}
.card .l{color:var(--muted);font-size:.78rem;text-transform:uppercase;letter-spacing:.04em}
.table-scroll{overflow-x:auto}
table{width:100%;border-collapse:collapse;background:var(--panel);
      border:1px solid var(--border);border-radius:10px;overflow:hidden;font-size:.9rem}
th,td{padding:9px 12px;text-align:left;border-bottom:1px solid var(--border)}
th{color:var(--muted);font-weight:600;font-size:.78rem;text-transform:uppercase;letter-spacing:.03em}
tr:last-child td{border-bottom:none}
.pill{display:inline-block;padding:2px 10px;border-radius:999px;font-size:.75rem;font-weight:600}
.ok{background:rgba(34,197,94,.18);color:var(--ok)}
.warn{background:rgba(245,158,11,.18);color:var(--warn)}
.bad{background:rgba(239,68,68,.18);color:var(--bad)}
.info{background:rgba(167,139,250,.18);color:var(--info)}
.mono{font-family:Consolas,Menlo,monospace;font-size:.85rem}
.muted{color:var(--muted)}
.findings{margin:0;padding:0;list-style:none}
.probe-errors{overflow-wrap:anywhere}
.finding{background:var(--panel);border:1px solid var(--border);border-left:4px solid var(--accent);
         border-radius:8px;padding:12px 14px;margin-bottom:10px}
.finding.critical{border-left-color:var(--bad)}
.finding.warning{border-left-color:var(--warn)}
.finding.info{border-left-color:var(--info)}
.finding h4{margin:0 0 4px;font-size:.95rem}
.finding p{margin:2px 0 8px;color:var(--muted);font-size:.85rem}
.finding ul{margin:0;padding-left:18px;font-size:.85rem}
.finding li{margin-bottom:3px}
footer{margin-top:32px;color:var(--muted);font-size:.8rem;border-top:1px solid var(--border);padding-top:12px}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-top:8px}
.kv div{background:var(--panel);border:1px solid var(--border);border-radius:8px;padding:8px 12px}
.kv .k{color:var(--muted);font-size:.72rem;text-transform:uppercase}
.kv .v{font-size:.9rem}
"""


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _pill(value: str) -> str:
    lower = str(value).lower()
    if lower == STATE_PROBE_ERROR:
        value = STATE_PROBE_ERROR.upper()
    if lower in ("online", "open", "ok"):
        css = "ok"
    elif lower in ("offline", "closed", "error", "fail"):
        css = "bad"
    elif lower in ("warning", "warn", "timeout", STATE_PROBE_ERROR):
        css = "warn"
    else:
        css = "info"
    return f'<span class="pill {css}">{_esc(value)}</span>'


def render_html(data: Dict[str, Any]) -> str:
    """Render the full report dictionary to a standalone HTML document."""
    summary = data.get("summary", {})
    generator = data.get("generator", {})

    def cards() -> str:
        items = [
            ("Total devices", summary.get("total_devices", 0), ""),
            ("Online", summary.get("online", 0), "ok"),
            ("Offline", summary.get("offline", 0), "bad"),
            ("Warning", summary.get("warning", 0), "warn"),
            ("Avg latency", _fmt_ms(summary.get("avg_latency_ms")), ""),
        ]
        if summary.get(STATE_PROBE_ERROR):
            items.insert(4, ("Probe errors", summary[STATE_PROBE_ERROR], "warn"))
        parts = []
        for label, value, css in items:
            color = {"ok": "var(--ok)", "bad": "var(--bad)", "warn": "var(--warn)"}.get(css, "var(--accent)")
            parts.append(
                f'<div class="card"><div class="n" style="color:{color}">{_esc(value)}</div>'
                f'<div class="l">{_esc(label)}</div></div>'
            )
        return f'<div class="cards">{"".join(parts)}</div>'

    def kv_block(rows: List[tuple]) -> str:
        return '<div class="kv">' + "".join(
            f'<div><div class="k">{_esc(k)}</div><div class="v">{_esc(v)}</div></div>'
            for k, v in rows
        ) + "</div>"

    def system_html() -> str:
        sysinfo = data.get("system", {})
        osinfo = sysinfo.get("os", {})
        network = data.get("network", {})
        primary = network.get("primary", {}) or {}
        rows = [
            ("Hostname", sysinfo.get("hostname")),
            ("Operating system", f'{osinfo.get("system")} {osinfo.get("release")}'),
            ("Kernel / version", osinfo.get("version")),
            ("Machine", osinfo.get("machine")),
            ("Python", osinfo.get("python")),
        ]
        net_rows = [
            ("Local IP", primary.get("ip")),
            ("Subnet / mask", _netmask_label(primary)),
            ("Network address", primary.get("network")),
            ("Broadcast", primary.get("broadcast")),
            ("Default gateway", primary.get("gateway")),
            ("MAC address", primary.get("mac")),
            ("Interface", primary.get("interface")),
            ("DNS servers", ", ".join(primary.get("dns_servers") or []) or "-"),
        ]
        interfaces = network.get("interfaces", [])
        iface_rows = []
        for iface in interfaces:
            ipv4 = ", ".join(f'{i.get("address")}/{i.get("prefix")}' for i in iface.get("ipv4", []))
            ipv6 = ", ".join(i.get("address") for i in iface.get("ipv6", []))
            iface_rows.append(
                f'<tr><td>{_esc(iface.get("name"))}</td><td class="mono">{_esc(iface.get("mac") or "-")}</td>'
                f'<td class="mono">{_esc(ipv4 or "-")}</td>'
                f'<td class="mono muted">{_esc(ipv6 or "-")}</td></tr>'
            )
        iface_table = ""
        if iface_rows:
            iface_table = (
                "<h2>Network interfaces</h2>"
                '<div class="table-scroll">'
                "<table><tr><th>Interface</th><th>MAC</th><th>IPv4 / prefix</th><th>IPv6</th></tr>"
                + "".join(iface_rows) + "</table></div>"
            )
        return (
            "<h2>System information</h2>"
            + kv_block(rows)
            + "<h2>Network information</h2>"
            + kv_block(net_rows)
            + iface_table
        )

    def devices_html() -> str:
        devices = data.get("devices", [])
        if not devices:
            return "<h2>Monitored devices</h2><p class='muted'>No devices are configured yet.</p>"
        rows = []
        for dev in devices:
            rows.append(
                "<tr>"
                f'<td>{_pill(dev.get("status"))}</td>'
                f'<td>{_esc(dev.get("name"))}</td>'
                f'<td class="mono">{_esc(dev.get("ip"))}</td>'
                f'<td>{_esc(dev.get("device_type"))}</td>'
                f'<td>{_esc(_fmt_pct(dev.get("uptime_pct")))}</td>'
                f'<td class="mono">{_esc(_fmt_ms(dev.get("last_latency_ms")))}</td>'
                f'<td class="mono">{_esc(_fmt_ms(dev.get("avg_latency_ms")))}</td>'
                f'<td class="mono">{_esc(_fmt_pct(dev.get("last_packet_loss_pct")))}</td>'
                f'<td>{_esc(dev.get("total_checks"))}</td>'
                f'<td class="mono muted">{_esc(dev.get("last_check") or "N/A")}</td>'
                "</tr>"
            )
        return (
            "<h2>Monitored devices</h2>"
            '<div class="table-scroll">'
            "<table><tr><th>Status</th><th>Name</th><th>Target (IP/host)</th><th>Type</th>"
            "<th>Uptime</th><th>Last latency</th><th>Avg latency</th><th>Last loss</th>"
            "<th>Checks</th><th>Last check</th></tr>"
            + "".join(rows)
            + "</table></div>"
        )

    def probe_errors_html() -> str:
        errors = []
        for dev in data.get("devices", []):
            current = dev.get("status") == STATE_PROBE_ERROR
            message = dev.get("last_probe_error")
            timestamp = dev.get("last_probe_error_at")
            if not (current or message or timestamp):
                continue
            label = "current" if current else "previous"
            errors.append(
                f'<li class="finding warning"><h4>{_pill(STATE_PROBE_ERROR)} &nbsp;{_esc(dev.get("name"))} '
                f'<span class="muted">({label})</span> <span class="mono muted">{_esc(timestamp)}</span></h4>'
                f'<p>{_esc(message or "No details available.")}</p></li>'
            )
        if not errors:
            return ""
        return (
            '<h2>Probe errors</h2><p class="muted">Uptime uses measured checks only. Last latency, loss '
            'and check time refer to the last measured probe, not the probe error.</p>'
            f'<ul class="findings probe-errors">{"".join(errors)}</ul>'
        )

    def connectivity_html() -> str:
        items = data.get("connectivity", [])
        if not items:
            return "<h2>Connectivity results</h2><p class='muted'>No live connectivity tests were run for this report.</p>"
        rows = []
        for item in items:
            probe_error = item.get("status") == RESULT_ERROR
            received, sent = item.get("received"), item.get("sent")
            replies = "N/A" if probe_error or received is None or not sent else f"{received}/{sent}"
            resolved = item.get("resolved_ip") or ("N/A" if probe_error else item.get("host"))
            detail = _esc(item.get("error") or "-")
            if probe_error and item.get("checked_at"):
                detail += f'<br><span class="mono">{_esc(item["checked_at"])}</span>'
            rows.append(
                "<tr>"
                f'<td>{_pill(item.get("status"))}</td>'
                f'<td>{_esc(item.get("host"))}</td>'
                f'<td class="mono">{_esc(resolved)}</td>'
                f'<td>{_esc(replies)}</td>'
                f'<td>{_esc(_fmt_ms(item.get("min_ms")))}</td>'
                f'<td>{_esc(_fmt_ms(item.get("avg_ms")))}</td>'
                f'<td>{_esc(_fmt_ms(item.get("max_ms")))}</td>'
                f'<td>{_esc(_fmt_pct(item.get("packet_loss_pct")))}</td>'
                f'<td class="muted">{detail}</td>'
                "</tr>"
            )
        return (
            "<h2>Connectivity results (live)</h2>"
            '<div class="table-scroll">'
            "<table><tr><th>Status</th><th>Device</th><th>Resolved</th><th>Replies</th>"
            "<th>Min</th><th>Avg</th><th>Max</th><th>Loss</th><th>Error</th></tr>"
            + "".join(rows) + "</table></div>"
        )

    def ports_html() -> str:
        items = data.get("ports", [])
        if not items:
            return "<h2>Port check results</h2><p class='muted'>No port checks were run for this report.</p>"
        rows = []
        for item in items:
            rows.append(
                "<tr>"
                f'<td>{_pill(item.get("status"))}</td>'
                f'<td>{_esc(item.get("host"))}</td>'
                f'<td class="mono">{_esc(item.get("port"))}</td>'
                f'<td>{_esc(item.get("service"))}</td>'
                f'<td class="mono muted">{_esc(item.get("banner") or "-")}</td>'
                "</tr>"
            )
        return (
            "<h2>Port check results</h2>"
            '<div class="table-scroll">'
            "<table><tr><th>State</th><th>Host</th><th>Port</th><th>Service</th><th>Banner</th></tr>"
            + "".join(rows) + "</table></div>"
        )

    def findings_html() -> str:
        items = data.get("findings", [])
        if not items:
            message = (
                "No troubleshooting findings were recorded."
                if summary.get(STATE_PROBE_ERROR) else "No issues were identified for the targets tested."
            )
            return f"<h2>Troubleshooting findings</h2><p class='muted'>{message}</p>"
        parts = []
        for item in items:
            severity = item.get("severity")
            severity_class = str(severity).lower()
            if severity_class not in ("critical", "warning", "info"):
                severity_class = "info"
            suggestions = "".join(f"<li>{_esc(s)}</li>" for s in item.get("suggestions", []))
            parts.append(
                f'<li class="finding {severity_class}">'
                f'<h4>{_pill(severity)} &nbsp;{_esc(item.get("title"))} '
                f'<span class="muted">- {_esc(item.get("target"))}</span></h4>'
                f'<p>{_esc(item.get("detail"))}</p>'
                f'<ul>{suggestions}</ul>'
                "</li>"
            )
        return (
            "<h2>Troubleshooting findings</h2>"
            f"<ul class='findings'>{''.join(parts)}</ul>"
        )

    generated = generator.get("generated_at", "")
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>NetWatch Report - {_esc(generated)}</title>"
        f"<style>{_CSS}</style></head><body><div class='wrap'>"
        "<header>"
        "<h1>NetWatch &mdash; Network Health Report</h1>"
        "<div class='sub'>Generated "
        f"{_esc(generated)} &middot; NetWatch v{_esc(generator.get('version'))} &middot; "
        f"host {_esc(data.get('system', {}).get('hostname'))}</div>"
        "</header>"
        + cards()
        + system_html()
        + devices_html()
        + probe_errors_html()
        + connectivity_html()
        + ports_html()
        + findings_html()
        + "<footer>"
        + _esc(
            "This report was produced by NetWatch from checks against explicitly "
            "authorized targets only. No scanning or exploitation features are included."
        )
        + "</footer></div></body></html>"
    )


def _netmask_label(primary: dict) -> str:
    mask = primary.get("netmask")
    prefix = primary.get("prefix")
    if not mask:
        return "-"
    if prefix:
        return f"{mask} (/{prefix})"
    return str(mask)


def _fmt_pct(value: Any) -> str:
    return "N/A" if value is None or value == "" else f"{value}%"


def _fmt_ms(value: Any) -> str:
    if value is None or value == "":
        return "N/A"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number < 1:
        return "<1 ms"
    return f"{number:.1f} ms"
