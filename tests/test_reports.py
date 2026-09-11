"""Unit tests for report generation (JSON / CSV / HTML / XLSX)."""

import csv
import json
import zipfile

import pytest
from openpyxl import load_workbook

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
from netwatch.reports.service import (
    CONNECTIVITY_FIELDS,
    DEVICE_FIELDS,
    FINDING_FIELDS,
    PORT_FIELDS,
    build_report_data,
    generate_report,
)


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
        assert paths["xlsx"].endswith(".xlsx")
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


class TestXlsxReport:
    def _generate(self, tmp_path, devices=None):
        if devices is None:
            devices = [Device(name="Web", ip="10.0.0.5", device_type="Server")]
        config = _config(tmp_path)
        store = _store(tmp_path, devices)
        paths = generate_report(config, store, run_live=True,
                                diag_fn=lambda d, c, activity=None: _online_outcome(d),
                                net_info=_fake_net_info())
        return paths

    def test_workbook_is_valid_zip_with_all_sheets(self, tmp_path):
        paths = self._generate(tmp_path)
        assert zipfile.is_zipfile(paths["xlsx"])
        with zipfile.ZipFile(paths["xlsx"]) as archive:
            assert "xl/workbook.xml" in archive.namelist()
        workbook = load_workbook(paths["xlsx"])
        assert workbook.sheetnames == [
            "Summary", "Devices", "Connectivity", "Ports", "Findings"
        ]

    def test_headers_match_csv_layout(self, tmp_path):
        paths = self._generate(tmp_path)
        workbook = load_workbook(paths["xlsx"])
        assert [cell.value for cell in workbook["Devices"][1]] == DEVICE_FIELDS
        assert [cell.value for cell in workbook["Connectivity"][1]] == CONNECTIVITY_FIELDS
        assert [cell.value for cell in workbook["Ports"][1]] == PORT_FIELDS
        assert [cell.value for cell in workbook["Findings"][1]] == FINDING_FIELDS

    def test_device_data_matches_json_report(self, tmp_path):
        paths = self._generate(tmp_path)
        with open(paths["json"], encoding="utf-8") as handle:
            parsed = json.load(handle)
        workbook = load_workbook(paths["xlsx"])
        sheet = workbook["Devices"]
        row = [sheet.cell(row=2, column=i + 1).value for i in range(len(DEVICE_FIELDS))]
        for field, actual in zip(DEVICE_FIELDS, row):
            expected = parsed["devices"][0][field]
            # JSON null and empty string both surface as blank cells in XLSX.
            assert ("" if actual is None else actual) == ("" if expected is None else expected)

    def test_connectivity_and_ports_data_present(self, tmp_path):
        paths = self._generate(tmp_path)
        workbook = load_workbook(paths["xlsx"])

        conn = workbook["Connectivity"]
        values = {conn.cell(row=1, column=i + 1).value:
                  conn.cell(row=2, column=i + 1).value
                  for i in range(len(CONNECTIVITY_FIELDS))}
        assert values["host"] == "Web"
        assert values["status"] == "ONLINE"
        assert values["received"] == 3
        assert values["avg_ms"] == 2.5

        ports = workbook["Ports"]
        assert ports.max_row == 3  # header + two port rows
        port_numbers = [ports.cell(row=r, column=3).value for r in (2, 3)]
        assert port_numbers == [80, 443]

        findings = workbook["Findings"]
        assert findings.cell(row=2, column=1).value == "Web"
        assert findings.cell(row=2, column=2).value == "WARNING"
        assert " | " in findings.cell(row=2, column=5).value

    def test_formatting_applied(self, tmp_path):
        paths = self._generate(tmp_path)
        workbook = load_workbook(paths["xlsx"])
        sheet = workbook["Devices"]

        header = sheet.cell(row=1, column=1)
        assert header.font.bold is True
        assert header.fill.fill_type == "solid"
        assert header.fill.start_color.rgb == "001E293B"
        assert header.font.color.rgb == "00E2E8F0"

        status = sheet.cell(row=2, column=DEVICE_FIELDS.index("status") + 1)
        assert status.font.bold is True
        assert status.font.color.rgb == "0016A34A"

        assert sheet.freeze_panes == "A2"
        assert sheet.auto_filter.ref is not None
        assert sheet.column_dimensions["A"].width >= 8

    def test_summary_sheet_uses_real_data_and_na(self, tmp_path):
        config = _config(tmp_path)
        store = _store(tmp_path, [Device(name="Idle", ip="10.0.0.5", device_type="PC")])
        paths = generate_report(config, store, run_live=False,
                                net_info=_fake_net_info())
        workbook = load_workbook(paths["xlsx"])
        summary = workbook["Summary"]

        assert summary["A1"].value == "NetWatch - Network Health Report"
        values = {summary.cell(row=r, column=1).value: summary.cell(row=r, column=2).value
                  for r in range(1, summary.max_row + 1)}
        assert values["Total devices"] == 1
        assert values["Unknown"] == 1
        assert values["Average latency (ms)"] == "N/A"
        assert values["Hostname"] == "test-host"
        assert values["Default gateway"] == "192.168.1.1"

    def test_formula_like_values_stay_text(self, tmp_path):
        paths = self._generate(
            tmp_path,
            devices=[Device(name="=SUM(1+1)", ip="10.0.0.5", device_type="Server")],
        )
        workbook = load_workbook(paths["xlsx"])
        cell = workbook["Devices"]["A2"]
        assert cell.value == "=SUM(1+1)"
        assert cell.data_type == "s"
