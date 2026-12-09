"""Rule-based troubleshooting engine (pure logic, fully unit-testable).

The engine takes a :class:`DiagnosticContext` - the results of DNS, ping and
port checks for one target - and applies a set of explicit, deterministic
rules. Each rule explains *why* it fired and lists practical next steps for
an entry-level engineer.

Example rules implemented:

* DNS resolution failed for a hostname            -> DNS problem
* ICMP probe could not be run                      -> reachability not measured
* DNS OK but the host does not answer ICMP         -> offline / ICMP blocked / firewall
* Host answers ICMP but TCP/443 is closed          -> HTTPS service unavailable
* Latency consistently above thresholds            -> congestion / Wi-Fi / routing quality
* Packet loss detected                             -> unstable link / faulty cable / congestion
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from ..models.finding import SEVERITY_CRITICAL, SEVERITY_INFO, SEVERITY_WARNING, Finding
from ..models.results import (
    PORT_CLOSED,
    PORT_OPEN,
    PORT_TIMEOUT,
    RESULT_ERROR,
    RESULT_OFFLINE,
    PingResult,
    PortResult,
)

_SEVERITY_ORDER = {SEVERITY_CRITICAL: 0, SEVERITY_WARNING: 1, SEVERITY_INFO: 2}


@dataclass
class DiagnosticContext:
    """Everything the rule engine needs to know about one target."""

    target: str
    is_ip: bool = False
    dns_resolved: Optional[bool] = None  # None = DNS not applicable (IP literal)
    dns_error: str = ""
    resolved_addresses: List[str] = field(default_factory=list)
    reverse_name: Optional[str] = None
    ping: Optional[PingResult] = None
    port_results: List[PortResult] = field(default_factory=list)

    def port_status(self, port: int) -> Optional[str]:
        for result in self.port_results:
            if result.port == port:
                return result.status
        return None


def evaluate(context: DiagnosticContext, high_latency_ms: float = 150.0,
             critical_latency_ms: float = 400.0) -> List[Finding]:
    """Apply the troubleshooting rules to a context.

    Returns findings sorted from most to least severe. The function is pure,
    which makes the rules trivial to test.
    """
    findings: List[Finding] = []

    # Rule 1 - DNS resolution failure (hostnames only).
    if not context.is_ip and context.dns_resolved is False:
        findings.append(
            Finding(
                severity=SEVERITY_CRITICAL,
                title="DNS resolution failed",
                detail=(
                    f"The hostname {context.target!r} could not be resolved to an IP address"
                    + (f" ({context.dns_error})." if context.dns_error else ".")
                ),
                suggestions=[
                    "Check the DNS server configured on this machine (ipconfig /all or /etc/resolv.conf).",
                    "Try nslookup <hostname> / dig +short <hostname> to confirm the resolver answer.",
                    "Verify the hostname is spelled correctly and exists in DNS.",
                    "Check whether the DNS server itself is reachable (ping the DNS server IP).",
                    "If this is a local device, confirm the hostname matches the device or add it to the hosts file.",
                ],
            )
        )
        return findings

    ping = context.ping
    if ping is not None and ping.status == RESULT_ERROR:
        return [Finding(
            severity=SEVERITY_WARNING,
            title="ICMP probe could not be completed",
            detail=f"Reachability was not measured. {ping.error}".rstrip(),
            suggestions=[
                "Check that the local ping tool is available and permitted to send ICMP.",
                "Resolve the probe error and retry before assessing the target's reachability.",
            ],
        )]

    ping_ok = bool(ping and ping.ok)
    no_reply = ping is not None and ping.status == RESULT_OFFLINE and ping.sent > 0 and not ping_ok

    # Rule 2 - ICMP not answered although DNS is fine.
    if not context.is_ip and context.dns_resolved is True and no_reply:
        detail = (
            f"{context.target!r} resolves to {context.resolved_addresses}, "
            "but does not answer ICMP echo requests."
        )
        findings.append(
            Finding(
                severity=SEVERITY_WARNING,
                title="Host does not respond to ping (ICMP)",
                detail=detail,
                suggestions=[
                    "The device may be powered off, disconnected, or on a different subnet.",
                    "Many hosts and firewalls silently drop ICMP - this does NOT always mean the host is down.",
                    "Verify connectivity with a TCP test (e.g. check port 80/443) or from another device.",
                    "Check for ACLs/firewall rules blocking ICMP on the path.",
                    "Confirm the correct IP for the device (ARP table / DHCP leases).",
                ],
            )
        )
    elif context.is_ip and no_reply:
        findings.append(
            Finding(
                severity=SEVERITY_WARNING,
                title="IP does not answer ping (ICMP)",
                detail=f"{context.target} does not respond to ICMP echo requests.",
                suggestions=[
                    "Check power/connectivity of the device (cable, Wi-Fi association, VLAN membership).",
                    "ICMP may be blocked by a firewall/ACL - do not assume the host is down.",
                    "Confirm the IP is correct and currently leased (DHCP) / configured (static).",
                    "Check the ARP table for a matching MAC address.",
                ],
            )
        )

    # Rule 3 - Latency too high for a healthy connection.
    if ping and ping_ok and ping.avg_ms is not None:
        if ping.avg_ms >= critical_latency_ms:
            findings.append(
                Finding(
                    severity=SEVERITY_CRITICAL,
                    title="Critical latency detected",
                    detail=f"Average round-trip time is {ping.avg_ms:.0f} ms (critical threshold {critical_latency_ms:.0f} ms).",
                    suggestions=[
                        "Possible congestion, saturation of the uplink, or a failing network path.",
                        "Run a longer ping and a traceroute to locate the slow hop.",
                        "Check Wi-Fi signal strength and interference if the target is wireless.",
                        "Check interface errors/drops and link speed on switches along the path.",
                        "Consider Quality-of-Service (QoS) policies for latency-sensitive traffic.",
                    ],
                )
            )
        elif ping.avg_ms >= high_latency_ms:
            findings.append(
                Finding(
                    severity=SEVERITY_WARNING,
                    title="High latency detected",
                    detail=f"Average round-trip time is {ping.avg_ms:.0f} ms (threshold {high_latency_ms:.0f} ms).",
                    suggestions=[
                        "Latency above ~150 ms often indicates congestion, Wi-Fi issues, or long-distance routing.",
                        "Repeat the test several times to separate spikes from a consistent baseline.",
                        "Compare latency to the gateway and to an internet host to isolate the problem area.",
                        "On Wi-Fi, move closer / change channel; on wired links check for duplex mismatches.",
                    ],
                )
            )

    # Rule 4 - Packet loss detected.
    if ping and ping_ok and ping.packet_loss_pct is not None and ping.packet_loss_pct > 0:
        findings.append(
            Finding(
                severity=SEVERITY_WARNING,
                title="Packet loss detected",
                detail=f"{ping.packet_loss_pct:.1f}% of echo requests were lost ({ping.received}/{ping.sent} received).",
                suggestions=[
                    "Intermittent packet loss points to an unstable link, faulty cable, or Wi-Fi interference.",
                    "Check for CRC/error counters on switch ports and the device NIC.",
                    "Test while directly cabled to the switch to rule out Wi-Fi.",
                    "Watch for CPU saturation on routers/firewalls that buffer-drop packets.",
                    "If loss is on the WAN path, contact the ISP with traceroute evidence.",
                ],
            )
        )

    # Rule 5 - HTTPS web service checks when the host is reachable.
    if ping_ok:
        https_status = context.port_status(443)
        if https_status == PORT_CLOSED:
            findings.append(
                Finding(
                    severity=SEVERITY_WARNING,
                    title="HTTPS (port 443) service may be unavailable",
                    detail="The host answers ICMP but TCP port 443 is closed (connection refused).",
                    suggestions=[
                        "The web service may be stopped or crashed - check the application/service status.",
                        "Confirm the HTTPS server is bound to the correct interface/IP.",
                        "Check the host firewall: it may not allow inbound TCP/443.",
                        "Verify a reverse proxy / load balancer in front of the server is running.",
                    ],
                )
            )
        elif https_status == PORT_TIMEOUT:
            findings.append(
                Finding(
                    severity=SEVERITY_INFO,
                    title="HTTPS (port 443) did not respond in time",
                    detail="TCP 443 timed out - packets may be filtered by a firewall.",
                    suggestions=[
                        "A timeout usually means a firewall silently drops the traffic (closed hosts refuse).",
                        "Confirm from the server itself that the service listens on 443.",
                        "Review firewall rules between this machine and the server.",
                    ],
                )
            )

        http_status = context.port_status(80)
        if http_status == PORT_OPEN and https_status == PORT_CLOSED:
            findings.append(
                Finding(
                    severity=SEVERITY_WARNING,
                    title="HTTP is open but HTTPS is not",
                    detail="Port 80 answers while port 443 is refused - traffic may be unencrypted.",
                    suggestions=[
                        "The web server may be serving plain HTTP only.",
                        "Check the TLS certificate/configuration if HTTPS is expected.",
                        "Enable or fix HTTPS and consider redirecting HTTP to HTTPS.",
                    ],
                )
            )

        # Rule 6 - Host up but no common service answered (all filtered/closed).
        if context.port_results:
            opened = [r for r in context.port_results if r.status == PORT_OPEN]
            if not opened:
                findings.append(
                    Finding(
                        severity=SEVERITY_INFO,
                        title="Host is up but no common service is reachable",
                        detail=(
                            "The host answered ping, but none of the checked TCP ports are open "
                            "(all closed or timed out)."
                        ),
                        suggestions=[
                            "The host may be a network device or appliance without exposed services.",
                            "Firewall rules may restrict the checked ports - test a port the device should use.",
                            "If you expected services, check that they are running and bound correctly.",
                        ],
                    )
                )

    return sorted(findings, key=lambda finding: _SEVERITY_ORDER.get(finding.severity, 9))
