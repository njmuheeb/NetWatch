"""Unit tests for report generation (JSON / CSV / HTML)."""

import csv
import json

from netwatch.config.app_config import AppConfig
from netwatch.models.device import Device
from netwatch.models.finding import SEVERITY_WARNING, Finding
from netwatch.models.results import (
    PORT_CLOSED,
    PORT_OPEN,
    PingResult,
    PortResult,
)
from netwatch.monitoring.store import DeviceStore
from netwatch.network.info import NetInfo
from netwatch.reports.service import build_report_data, generate_report


def _fake_net_info() -> NetInfo:
    info = NetInfo()
    info.hostname = "test-host"
    info.os = {"system": "Linux", "release": "5.15", "machine": "x86_64",
               "python": "3.11"}
    info.local_ip = "192.168.1.10"
    info.netmask = "255.255.255.0"
    info.prefix = 24
    info.network_address = "192.168.1.0"
    info.gateway = "192.168.1.1"
    info.dns_servers = ["192.168.1.1"]
    info.interfaces = [
        {"name": "eth0", "mac": "00:11:22:33:44:55",
         "ipv4": [{"address": "192.168.1.10", "prefix": 24}],
         "ipv6": [], "gateway": "192.168.1.1", "dns": [], "description": ""}
    ]
    info.collected_at = "2026-01-01T00:00:00"
    return info


def _online_outcome(device):
    context = _context(device, ping=_online(), ports=[(80, PORT_OPEN), (443, PORT_CLOSED)])
    findings = [
        Finding(severity=SEVERITY_WARNING, title="HTTPS service may be unavailable",
                detail="port closed", suggestions=["Check service", "Check firewall"]),
    ]
    return {"context": context, "findings": findings}


def _offline_outcome(device):
    context = _context(device, ping=_offline(), ports=[])
    return {"context": context, "findings": []}


def _context(device, ping, ports):
    from netwatch.troubleshooting.engine import DiagnosticContext

    return DiagnosticContext(
        target=device.ip, is_ip=True, dns_resolved=True,
        resolved_addresses=[device.ip],
        ping=ping,
        port_results=[PortResult(host=device.ip, port=p, service=str(p), status=s)
                      for p, s in ports],
    )


def _online():
    return PingResult(target="t", sent=3, received=3, packet_loss_pct=0.0,
                      min_ms=1.0, avg_ms=2.5, max_ms=4.0, status="ONLINE")


def _offline():
    return PingResult(target="t", sent=3, received=0, packet_loss_pct=100.0,
                      status="OFFLINE")


def _config(tmp_path) -> AppConfig:
    root = tmp_path / "root"
    root.mkdir()
    return AppConfig(root_dir=str(root), env={})


def _store(tmp_path, devices):
    store = DeviceStore(str(tmp_path / "devices.json"))
    for device in devices:
        store.add(device)
    return store


class TestBuildReportData:
    def test_live_report_sections(self, tmp_path):
        config = _config(tmp_path)
        store = _store(tmp_path, [Device(name="Web", ip="10.0.0.5", device_type="Server")])
        data = build_report_data(config, store, run_live=True,
                                 diag_fn=lambda d, c, activity=None: _online_outcome(d),
                                 net_info=_fake_net_info())
        assert data["generator"]["name"] == "NetWatch"
        assert data["system"]["hostname"] == "test-host"
        assert data["summary"]["total_devices"] == 1
        assert data["summary"]["online"] == 1
        assert data["devices"][0]["name"] == "Web"
        assert data["devices"][0]["status"] == "online"
        assert data["connectivity"][0]["status"] == "ONLINE"
        assert len(data["ports"]) == 2
        assert len(data["findings"]) == 1
        assert data["findings"][0]["severity"] == "WARNING"

    def test_offline_device_reported(self, tmp_path):
        config = _config(tmp_path)
        store = _store(tmp_path, [Device(name="Down", ip="10.0.0.99", device_type="Server")])
        data = build_report_data(config, store, run_live=True,
                                 diag_fn=lambda d, c, activity=None: _offline_outcome(d),
                                 net_info=_fake_net_info())
        assert data["summary"]["offline"] == 1
        assert data["connectivity"][0]["status"] == "OFFLINE"
        assert data["connectivity"][0]["packet_loss_pct"] == 100.0

    def test_no_live_uses_stored_metrics(self, tmp_path):
        config = _config(tmp_path)
        store = _store(tmp_path, [Device(name="Idle", ip="10.0.0.5", device_type="PC")])
        data = build_report_data(config, store, run_live=False,
                                 diag_fn=lambda d, c, activity=None: (_ for _ in ()).throw(
                                     AssertionError("no diag expected in no-live mode")),
                                 net_info=_fake_net_info())
        assert data["summary"]["total_devices"] == 1
        assert data["connectivity"] == []
        assert data["ports"] == []


class TestGenerateReport:
    def test_writes_all_formats(self, tmp_path):
        config = _config(tmp_path)
        store = _store(tmp_path, [Device(name="Web", ip="10.0.0.5", device_type="Server")])
        paths = generate_report(config, store, run_live=True,
                                diag_fn=lambda d, c, activity=None: _online_outcome(d),
                                net_info=_fake_net_info())

        assert paths["json"].endswith(".json")
        assert paths["html"].endswith(".html")
        assert len(paths["csv"]) == 4

        with open(paths["json"], encoding="utf-8") as handle:
            parsed = json.load(handle)
        assert parsed["summary"]["online"] == 1

        html = open(paths["html"], encoding="utf-8").read()
        assert "<html" in html
        assert "Network Health Report" in html

        with open([p for p in paths["csv"] if p.endswith("_devices.csv")][0],
                  newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        assert rows and rows[0]["name"] == "Web"

    def test_html_escapes_device_names(self, tmp_path):
        config = _config(tmp_path)
        store = _store(tmp_path, [Device(name="<script>alert(1)</script>", ip="10.0.0.5")])
        paths = generate_report(config, store, run_live=True,
                                diag_fn=lambda d, c, activity=None: _online_outcome(d),
                                net_info=_fake_net_info())
        html = open(paths["html"], encoding="utf-8").read()
        assert "<script>alert(1)</script>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html

    def test_writable_dir_missing(self, tmp_path):
        config = _config(tmp_path)
        store = _store(tmp_path, [])
        out_dir = tmp_path / "nested" / "reports"
        paths = generate_report(config, store, run_live=False, out_dir=str(out_dir))
        assert paths["json"].startswith(str(out_dir))
