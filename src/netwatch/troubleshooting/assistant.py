"""High-level troubleshooting flow: run diagnostics and evaluate rules.

``run_troubleshooting`` performs, against ONE explicitly supplied target:
  1. DNS resolution (hostnames only),
  2. an ICMP ping test,
  3. TCP checks on the web ports (80/443) when the host answers ICMP,
and then feeds everything into the rule engine. This is what the UI and the
reports use. Tests mock the network functions directly.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from ..config.app_config import AppConfig
from ..core.activity import ActivityLog
from ..models.finding import SEVERITY_WARNING, Finding
from ..models.results import RESULT_ERROR
from ..network import dns_utils, ping as ping_module, ports as port_module
from ..network.validators import validate_ipv4, validate_target
from .engine import DiagnosticContext, evaluate

logger = logging.getLogger("netwatch.troubleshooting.assistant")


def run_troubleshooting(
    target: str,
    config: Optional[AppConfig] = None,
    activity: Optional[ActivityLog] = None,
    extra_ports: Optional[List[int]] = None,
) -> dict:
    """Validate ``target`` and run the troubleshooting flow.

    Returns ``{"target": ..., "context": DiagnosticContext, "findings": [...]}``.
    This function is deliberately safe to call with any user-entered target;
    DNS/ping/port helpers all validate and constrain their inputs internally.
    """
    valid, reason = validate_target(target)
    if not valid:
        return {
            "target": target,
            "context": DiagnosticContext(target=target),
            "findings": [Finding(title="Invalid target", detail=reason, severity=SEVERITY_WARNING)],
        }
    target = target.strip()
    is_ip = validate_ipv4(target)
    context = DiagnosticContext(target=target, is_ip=is_ip)
    probe_ip = target

    ping_count = 3
    ping_timeout_ms = 2000
    tcp_timeout = 3.0
    if config is not None:
        ping_count = int(config.get("monitoring", "ping_count", default=ping_count))
        ping_timeout_ms = int(config.get("network", "ping_timeout_ms", default=ping_timeout_ms))
        tcp_timeout = float(config.get("network", "tcp_timeout_sec", default=tcp_timeout))

    # 1) DNS stage.
    if is_ip:
        context.dns_resolved = True
        context.resolved_addresses = [target]
        context.reverse_name = dns_utils.reverse_lookup(target, timeout_sec=tcp_timeout)
    else:
        dns_result = dns_utils.resolve_hostname(target, timeout_sec=tcp_timeout)
        context.dns_resolved = dns_result.resolved
        context.dns_error = dns_result.error
        context.resolved_addresses = dns_result.addresses
        if dns_result.resolved:
            probe_ip = dns_result.addresses[0]
        if activity is not None:
            activity.record(
                target, "dns-resolve",
                "OK" if dns_result.resolved else "FAIL",
                dns_result.error,
            )

    # 2) ICMP stage.
    if context.dns_resolved:
        context.ping = ping_module.ping(
            probe_ip,
            count=ping_count,
            timeout_ms=ping_timeout_ms,
        )
        if activity is not None:
            status = "ONLINE" if context.ping.ok else "OFFLINE"
            if context.ping.status == RESULT_ERROR:
                status = "PROBE_ERROR"
            activity.record(
                target,
                "ping",
                status,
                context.ping.error,
            )

    # 3) TCP stage on the web ports when the host answers ICMP.
    if context.ping is not None and context.ping.status != RESULT_ERROR and context.ping.ok:
        port_list = [80, 443]
        if extra_ports:
            port_list = [p for p in port_list if p not in extra_ports] + extra_ports
        results = port_module.check_ports(probe_ip, port_list, timeout_sec=tcp_timeout)
        context.port_results = results
        for result in results:
            if activity is not None:
                activity.record(
                    target, f"port-{result.port}",
                    result.status.upper(), result.detail,
                )

    # 4) Rule evaluation.
    findings: List[Finding] = []
    if config is not None:
        findings = evaluate(
            context,
            high_latency_ms=float(config.get("troubleshooting", "high_latency_ms", default=150.0)),
            critical_latency_ms=float(config.get("troubleshooting", "critical_latency_ms", default=400.0)),
        )
    else:
        findings = evaluate(context)

    return {"target": target, "context": context, "findings": findings}
