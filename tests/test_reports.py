"""Unit tests for report generation (JSON / CSV / HTML / XLSX)."""

import csv
import json
import zipfile
from pathlib import Path
from unittest.mock import Mock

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
from netwatch.reports import service
from netwatch.reports.service import (
    CONNECTIVITY_FIELDS,
    DEVICE_FIELDS,
    FINDING_FIELDS,
    PORT_FIELDS,
    build_report_data,
    generate_report,
    write_csv,
    write_json,
)
from netwatch.reports.templates import render_html
from netwatch.reports.xlsx import write_xlsx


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
    config = Mock(spec=AppConfig, report_dir=str(tmp_path / "reports"))
    config.get.side_effect = lambda *path, default=None: default
    return config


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
        assert data["devices"][0]["total_checks"] == 1
        assert store.all()[0].total_checks == 0
        assert not store.all()[0].history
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
        assert "without live device checks" in data["generator"]["note"]

    def test_generated_at_follows_live_evidence(self, tmp_path, monkeypatch):
        checked_at = "2026-01-01T00:00:02"
        generated_at = "2026-01-01T00:00:03"
        monkeypatch.setattr(service, "_iso_now", Mock(side_effect=[checked_at, generated_at]))
        store = _store(tmp_path, [Device(name="Web", ip="10.0.0.5")])

        data = build_report_data(
            _config(tmp_path), store,
            diag_fn=lambda d, c, activity=None: _online_outcome(d),
            net_info=_fake_net_info(),
        )

        assert data["connectivity"][0]["checked_at"] == checked_at
        assert data["generator"]["generated_at"] == generated_at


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
        assert html.count('<div class="table-scroll"><table>') == 4
        assert ".table-scroll{overflow-x:auto}" in html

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
        paths = generate_report(config, store, run_live=False, out_dir=str(out_dir),
                                stem="Lab report.v1", net_info=_fake_net_info())
        assert paths["json"].startswith(str(out_dir))
        assert Path(paths["json"]).name == "Lab report.v1.json"

    @pytest.mark.parametrize("stem", [
        "", ".", "..", "/review", "nested/review", r"nested\review", "C:review",
        "review:notes", 'review?"', "review\x00", "review\x1f", "review ", "review.",
        "cOn", "PRN.txt", "NUL .txt", "COM9", "LPT\u00b3.txt", "CONOUT$",
    ])
    def test_invalid_stem_is_rejected_before_report_work(self, tmp_path, monkeypatch, stem):
        out_dir = tmp_path / "missing"
        store = Mock(spec=DeviceStore)
        diag = Mock(side_effect=AssertionError("unexpected report diagnostic"))
        open_report = Mock(side_effect=AssertionError("unexpected report file access"))
        monkeypatch.setattr(service, "open", open_report, raising=False)

        with pytest.raises(ValueError, match="report filename stem"):
            generate_report(_config(tmp_path), store, out_dir=str(out_dir), stem=stem,
                            diag_fn=diag, net_info=_fake_net_info())
        assert not out_dir.exists()
        store.all.assert_not_called()
        diag.assert_not_called()

        with pytest.raises(ValueError, match="report filename stem"):
            write_csv({}, str(tmp_path), stem)
        open_report.assert_not_called()

    def test_same_timestamp_does_not_overwrite_any_report_artifacts(self, tmp_path, monkeypatch):
        stamp = "netwatch_report_20260101_000000"
        monkeypatch.setattr(service, "_timestamp_stem", lambda: stamp)
        config = _config(tmp_path)
        store = _store(tmp_path, [])
        info = _fake_net_info()
        first = generate_report(config, store, run_live=False, out_dir=str(tmp_path), net_info=info)
        partial = tmp_path / f"{stamp}_2_ports.csv"
        partial.write_text("synthetic prior export", encoding="utf-8")
        info.hostname = "second-test-host"
        second = generate_report(config, store, run_live=False, out_dir=str(tmp_path), net_info=info)

        assert Path(first["json"]).stem == stamp
        assert Path(second["json"]).stem == f"{stamp}_3"
        assert all(first[k] != second[k] for k in ("json", "html", "xlsx"))
        assert set(first["csv"]).isdisjoint(second["csv"])
        for paths, hostname in ((first, "test-host"), (second, "second-test-host")):
            report = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
            assert report["system"]["hostname"] == hostname
        assert partial.read_text(encoding="utf-8") == "synthetic prior export"


def test_csv_neutralizes_risky_text_without_changing_numeric_values_or_json(tmp_path):
    risky = [
        "=sample", "+sample", "-sample", "@sample", "-1.25", "  =sample",
        "\tsample", "\rsample", "\nsample", "\x01sample", " \tsample", "\uff1dsample",
    ]
    plain = ["sample", " sample", 'sample, "A"', "sample + notes"]
    data = {
        "devices": [{"name": text, "total_checks": 3, "last_latency_ms": -1.25} for text in risky + plain],
        "connectivity": [{"error": "@sample"}],
        "ports": [{"banner": "+sample"}],
        "findings": [{"suggestions": ["- follow up", "Record outcome"]}],
    }
    sections = []
    for path in write_csv(data, str(tmp_path), "Lab report.v1"):
        with open(path, newline="", encoding="utf-8") as handle:
            sections.append(list(csv.DictReader(handle)))
    devices, connectivity, ports, findings = sections

    assert [row["name"] for row in devices] == ["'" + text for text in risky] + plain
    assert all(row["total_checks"] == "3" and row["last_latency_ms"] == "-1.25" for row in devices)
    assert all(row["avg_latency_ms"] == "" for row in devices)
    assert connectivity[0]["error"] == "'@sample"
    assert ports[0]["banner"] == "'+sample"
    assert findings[0]["suggestions"] == "'- follow up | Record outcome"

    json_path = tmp_path / "synthetic.json"
    write_json(data, str(json_path))
    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert [row["name"] for row in parsed["devices"]] == risky + plain
    assert parsed["devices"][0]["last_latency_ms"] == -1.25
    assert parsed["connectivity"][0]["error"] == "@sample"
    assert parsed["ports"][0]["banner"] == "+sample"
    assert parsed["findings"][0]["suggestions"] == ["- follow up", "Record outcome"]


def test_html_escapes_latency_text_and_preserves_numeric_labels():
    latency = "readings <pending> & provisional"
    rendered = render_html({
        "summary": {"avg_latency_ms": latency},
        "devices": [{"last_latency_ms": latency, "avg_latency_ms": latency}],
        "connectivity": [
            {"min_ms": latency, "avg_ms": latency, "max_ms": latency},
            {"min_ms": 0.5, "avg_ms": "2.5", "max_ms": None},
        ],
    })

    assert latency not in rendered
    assert rendered.count("readings &lt;pending&gt; &amp; provisional") == 6
    assert "<td>&lt;1 ms</td><td>2.5 ms</td><td>-</td>" in rendered


def test_html_preserves_severity_text_with_safe_classes():
    severity = 'Review "pending" <local>'
    rendered = render_html({"findings": [{"severity": severity}, {"severity": "WARNING"}]})

    assert severity not in rendered
    assert (
        '<li class="finding info"><h4><span class="pill info">'
        'Review &quot;pending&quot; &lt;local&gt;</span>'
    ) in rendered
    assert '<li class="finding warning"><h4><span class="pill warn">WARNING</span>' in rendered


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

    def test_summary_formula_like_values_stay_text(self, tmp_path):
        path = tmp_path / "summary.xlsx"
        write_xlsx({
            "generator": {"version": "=sample-version"},
            "system": {"hostname": "=test-host"},
            "summary": {"total_devices": 2, "avg_latency_ms": "=pending"},
            "network": {"primary": {"interface": "=test-adapter"}},
        }, str(path))
        summary = load_workbook(path)["Summary"]
        cells = {label.value: value for label, value in summary.iter_rows(max_col=2)}

        for label, text in {
            "NetWatch version": "=sample-version",
            "Hostname": "=test-host",
            "Average latency (ms)": "=pending",
            "Interface": "=test-adapter",
        }.items():
            assert cells[label].value == text
            assert cells[label].data_type == "s"
        assert cells["Total devices"].value == 2
        assert cells["Total devices"].data_type == "n"
