"""Unit tests for the rule-based troubleshooting engine."""

from unittest.mock import Mock

import pytest

from netwatch.models.finding import SEVERITY_CRITICAL, SEVERITY_INFO, SEVERITY_WARNING
from netwatch.models.results import (
    PORT_CLOSED,
    PORT_OPEN,
    PORT_TIMEOUT,
    RESULT_ERROR,
    RESULT_OFFLINE,
    PingResult,
    PortResult,
)
from netwatch.troubleshooting import assistant
from netwatch.troubleshooting.engine import DiagnosticContext, evaluate


def _ping(ok=True, avg=10.0, loss=0.0):
    if ok:
        return PingResult(target="t", sent=4, received=4, packet_loss_pct=loss,
                          min_ms=1.0, avg_ms=avg, max_ms=20.0, status="ONLINE")
    return PingResult(target="t", sent=4, received=0, packet_loss_pct=100.0,
                      status="OFFLINE")


def _port(port, status):
    return PortResult(host="t", port=port, service=str(port), status=status)


def _titles(findings):
    return [f.title for f in findings]


def _severities(findings):
    return [f.severity for f in findings]


class TestEvaluate:
    def test_dns_failure_is_critical(self):
        context = DiagnosticContext(
            target="no-such-host.invalid", is_ip=False,
            dns_resolved=False, dns_error="NXDOMAIN",
        )
        findings = evaluate(context)
        assert _titles(findings) == ["DNS resolution failed"]
        assert _severities(findings) == [SEVERITY_CRITICAL]

    def test_dns_ok_ping_fails(self):
        context = DiagnosticContext(
            target="server.local", is_ip=False, dns_resolved=True,
            resolved_addresses=["10.0.0.5"], ping=_ping(ok=False),
        )
        findings = evaluate(context)
        assert any("does not respond to ping" in f.title for f in findings)

    def test_ip_ping_fails(self):
        context = DiagnosticContext(
            target="10.0.0.9", is_ip=True, dns_resolved=True,
            resolved_addresses=["10.0.0.9"], ping=_ping(ok=False),
        )
        findings = evaluate(context)
        assert any("does not answer ping" in f.title for f in findings)

    @pytest.mark.parametrize("is_ip", [True, False])
    def test_local_ping_failure_is_not_a_nonreply(self, is_ip):
        target = "192.0.2.5" if is_ip else "server.test"
        context = DiagnosticContext(
            target=target, is_ip=is_ip, dns_resolved=True,
            resolved_addresses=["192.0.2.5"],
            ping=PingResult(target=target, status=RESULT_ERROR, error="ping tool not found"),
        )
        findings = evaluate(context)
        assert _titles(findings) == ["ICMP probe could not be completed"]
        assert _severities(findings) == [SEVERITY_WARNING]
        assert "Reachability was not measured" in findings[0].detail
        assert "ping tool not found" in findings[0].detail

    def test_no_icmp_observation_does_not_imply_nonreply(self):
        assert evaluate(DiagnosticContext(target="192.0.2.5", is_ip=True)) == []

    def test_high_latency_warning(self):
        context = DiagnosticContext(
            target="10.0.0.1", is_ip=True, ping=_ping(avg=200.0),
        )
        findings = evaluate(context)
        assert any("High latency" in f.title for f in findings)

    def test_critical_latency(self):
        context = DiagnosticContext(
            target="10.0.0.1", is_ip=True, ping=_ping(avg=500.0),
        )
        findings = evaluate(context)
        assert any("Critical latency" in f.title for f in findings)

    def test_packet_loss_warning(self):
        context = DiagnosticContext(
            target="10.0.0.1", is_ip=True, ping=_ping(avg=10.0, loss=30.0),
        )
        findings = evaluate(context)
        assert any("Packet loss" in f.title for f in findings)

    def test_https_closed_when_ping_ok(self):
        context = DiagnosticContext(
            target="web.local", is_ip=False, dns_resolved=True,
            resolved_addresses=["10.0.0.7"], ping=_ping(),
            port_results=[_port(80, PORT_CLOSED), _port(443, PORT_CLOSED)],
        )
        findings = evaluate(context)
        titles = _titles(findings)
        assert any("HTTPS" in t and "unavailable" in t for t in titles)
        assert any("no common service" in t for t in titles)  # rule 6

    def test_http_open_https_closed(self):
        context = DiagnosticContext(
            target="web.local", is_ip=False, dns_resolved=True,
            resolved_addresses=["10.0.0.7"], ping=_ping(),
            port_results=[_port(80, PORT_OPEN), _port(443, PORT_CLOSED)],
        )
        findings = evaluate(context)
        assert any("HTTP is open but HTTPS is not" in f.title for f in findings)

    def test_https_timeout_is_info(self):
        context = DiagnosticContext(
            target="web.local", is_ip=True, ping=_ping(),
            port_results=[_port(443, PORT_TIMEOUT)],
        )
        findings = evaluate(context)
        assert any("did not respond in time" in f.title for f in findings)

    def test_healthy_target_no_findings(self):
        context = DiagnosticContext(
            target="10.0.0.1", is_ip=True, ping=_ping(avg=5.0),
            port_results=[_port(443, PORT_OPEN)],
        )
        findings = evaluate(context)
        assert findings == []

    def test_sorting_severity_order(self):
        context = DiagnosticContext(
            target="10.0.0.1", is_ip=True, ping=_ping(avg=500.0),
            port_results=[_port(443, PORT_CLOSED)],
        )
        findings = evaluate(context)
        sev = _severities(findings)
        assert sev == sorted(sev, key=lambda s: (SEVERITY_CRITICAL, SEVERITY_WARNING,
                                                 SEVERITY_INFO).index(s) if s else 3)


class TestAssistantWithMocks:
    def test_run_troubleshooting_hostname(self, monkeypatch):
        monkeypatch.setattr(assistant.dns_utils, "resolve_hostname",
                            lambda host, timeout_sec=3.0: type("D", (), {
                                "resolved": True, "error": "",
                                "addresses": ["10.0.0.5"],
                            })())
        monkeypatch.setattr(
            assistant.ping_module, "ping",
            lambda *a, **k: PingResult(target="10.0.0.5", sent=3, received=3,
                                       packet_loss_pct=0.0, avg_ms=5.0, status="ONLINE"),
        )
        monkeypatch.setattr(assistant.port_module, "check_ports",
                            lambda *a, **k: [_port(80, PORT_OPEN), _port(443, PORT_CLOSED)])

        outcome = assistant.run_troubleshooting("web.local")
        assert outcome["target"] == "web.local"
        assert outcome["context"].dns_resolved is True
        assert outcome["context"].ping.ok
        assert any(f.severity == SEVERITY_WARNING for f in outcome["findings"])

    def test_run_troubleshooting_dns_failure(self, monkeypatch):
        monkeypatch.setattr(assistant.dns_utils, "resolve_hostname",
                            lambda host, timeout_sec=3.0: type("D", (), {
                                "resolved": False, "error": "NXDOMAIN",
                                "addresses": [],
                            })())
        probe = Mock(side_effect=AssertionError("unexpected probe after DNS failure"))
        monkeypatch.setattr(assistant.ping_module, "ping", probe)
        monkeypatch.setattr(assistant.port_module, "check_ports", probe)
        outcome = assistant.run_troubleshooting("bad-host.invalid")
        assert outcome["findings"][0].severity == SEVERITY_CRITICAL
        assert outcome["context"].ping is None  # ping skipped after DNS failure
        probe.assert_not_called()

    @pytest.mark.parametrize("status, title, activity_label", [
        (RESULT_ERROR, "ICMP probe could not be completed", "PROBE_ERROR"),
        (RESULT_OFFLINE, "IP does not answer ping (ICMP)", "OFFLINE"),
    ])
    def test_no_echo_reply_skips_tcp_and_records_the_right_outcome(self, monkeypatch, status, title, activity_label):
        reverse = Mock(return_value=None)
        monkeypatch.setattr(assistant.dns_utils, "reverse_lookup", reverse)
        result = (
            PingResult(target="192.0.2.5", status=status, error="ping tool not found")
            if status == RESULT_ERROR else _ping(ok=False)
        )
        ping = Mock(return_value=result)
        monkeypatch.setattr(assistant.ping_module, "ping", ping)
        tcp = Mock(side_effect=AssertionError("unexpected TCP follow-up"))
        monkeypatch.setattr(assistant.port_module, "check_ports", tcp)
        activity = Mock()

        outcome = assistant.run_troubleshooting(" 192.0.2.5 \t", activity=activity, extra_ports=[8080])

        assert _titles(outcome["findings"]) == [title]
        assert outcome["context"].port_results == []
        reverse.assert_called_once_with("192.0.2.5", timeout_sec=3.0)
        ping.assert_called_once_with("192.0.2.5", count=3, timeout_ms=2000)
        activity.record.assert_called_once_with("192.0.2.5", "ping", activity_label, result.error)
        tcp.assert_not_called()

    @pytest.mark.parametrize("target", ["192.0.2.01", "router.test..", "router.\x00test"])
    def test_invalid_target_does_not_reach_dns_or_probes(self, monkeypatch, target):
        probe = Mock(side_effect=AssertionError("unexpected network call"))
        monkeypatch.setattr(assistant.dns_utils, "resolve_hostname", probe)
        monkeypatch.setattr(assistant.dns_utils, "reverse_lookup", probe)
        monkeypatch.setattr(assistant.ping_module, "ping", probe)
        monkeypatch.setattr(assistant.port_module, "check_ports", probe)

        outcome = assistant.run_troubleshooting(target)

        assert _titles(outcome["findings"]) == ["Invalid target"]
        assert outcome["context"].ping is None
        assert "valid IPv4 address or hostname" in outcome["findings"][0].detail
        probe.assert_not_called()
