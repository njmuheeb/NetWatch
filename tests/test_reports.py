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
    RESULT_ERROR,
    STATE_OFFLINE,
    STATE_ONLINE,
    STATE_PROBE_ERROR,
    PingResult,
    PortResult,
)
from netwatch.monitoring import engine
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
from netwatch.troubleshooting.engine import DiagnosticContext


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


def _error_outcome(device, error):
    ping = PingResult(target=device.ip, status=RESULT_ERROR, packet_loss_pct=None, error=error)
    return {"context": _context(device, ping=ping, ports=[]), "findings": []}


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
        assert data["summary"][STATE_PROBE_ERROR] == 0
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
        assert data["summary"][STATE_PROBE_ERROR] == 0
        assert data["connectivity"][0]["status"] == "OFFLINE"
        assert data["connectivity"][0]["packet_loss_pct"] == 100.0
        device = data["devices"][0]
        assert device["status"] == STATE_OFFLINE
        assert device["total_checks"] == device["failed_checks"] == 1
        assert device["uptime_pct"] == 0.0
        assert device["last_packet_loss_pct"] == 100.0
        assert device["last_latency_ms"] is None
        assert device["last_failure"] == device["last_check"]
        assert device["last_probe_error_at"] is None

    def test_no_live_uses_stored_metrics(self, tmp_path):
        config = _config(tmp_path)
        store = _store(tmp_path, [Device(name="Idle", ip="10.0.0.5", device_type="PC")])
        data = build_report_data(config, store, run_live=False,
                                 diag_fn=lambda d, c, activity=None: (_ for _ in ()).throw(
                                     AssertionError("no diag expected in no-live mode")),
                                 net_info=_fake_net_info())
        assert data["summary"]["total_devices"] == 1
        assert data["summary"]["avg_latency_ms"] is None
        assert data["summary"]["unknown"] == 1
        assert data["connectivity"] == []
        assert data["ports"] == []
        assert "without live device checks" in data["generator"]["note"]
        for field in ("uptime_pct", "last_latency_ms", "last_packet_loss_pct", "last_check"):
            assert data["devices"][0][field] is None
        html = render_html(data)
        assert "<td>N/A</td>" in html
        assert "N/A%" not in html and "<td>%</td>" not in html
        assert "<h2>Probe errors</h2>" not in html

    def test_live_probe_errors_do_not_skew_stored_measurements(self, tmp_path, monkeypatch):
        failed_at = "2026-01-01T00:00:01"
        measured_at = "2026-01-01T00:00:02"
        error_at = "2026-01-01T00:00:03"
        clock = Mock(side_effect=[failed_at, measured_at, error_at, error_at])
        monkeypatch.setattr(engine, "_iso_now", clock)
        device = Device(name="Web", ip="192.0.2.5")
        engine.apply_ping_result(device, _offline())
        engine.apply_ping_result(device, _online())
        store = _store(tmp_path, [device])
        save = Mock(side_effect=AssertionError("reports must not save device metrics"))
        monkeypatch.setattr(store, "save", save)
        config, net_info = _config(tmp_path), _fake_net_info()
        stored_before = store.all()[0].to_dict()
        measured = build_report_data(config, store, run_live=False, net_info=net_info)["devices"][0]
        error = "Local ping helper timed out"

        for _ in range(2):
            data = build_report_data(
                config, store, diag_fn=lambda d, c, activity=None: _error_outcome(d, error), net_info=net_info,
            )
            assert data["devices"][0] == {
                **measured, "status": STATE_PROBE_ERROR, "last_probe_error": error, "last_probe_error_at": error_at,
            }
            assert data["summary"]["avg_latency_ms"] == measured["last_latency_ms"] == 2.5
            assert data["summary"][STATE_PROBE_ERROR] == 1
            assert data["connectivity"][0]["checked_at"] == error_at
            assert data["connectivity"][0]["packet_loss_pct"] is None
        assert store.all()[0].to_dict() == stored_before
        save.assert_not_called()

    def test_dns_error_is_not_an_icmp_nonreply(self, tmp_path):
        store = _store(tmp_path, [Device(name="Router", ip="router.test")])
        context = DiagnosticContext(target="router.test", dns_resolved=False, dns_error="name not found")
        data = build_report_data(
            _config(tmp_path), store, diag_fn=Mock(return_value={"context": context}), net_info=_fake_net_info(),
        )

        row, = data["devices"]
        conn, = data["connectivity"]
        assert data["summary"]["offline"] == 0
        assert row["status"] == STATE_PROBE_ERROR
        assert row["last_probe_error"] == "DNS resolution failed: name not found"
        assert row["total_checks"] == row["failed_checks"] == 0
        assert row["last_packet_loss_pct"] is row["uptime_pct"] is row["last_failure"] is None
        assert conn["status"] == RESULT_ERROR
        assert conn["resolved_ip"] is conn["packet_loss_pct"] is None

    def test_no_live_report_shows_error_history_after_recovery(self, tmp_path, monkeypatch):
        error_at = "2026-01-01T00:00:01"
        checked_at = "2026-01-01T00:00:02"
        device = Device(name="Recovered", ip="192.0.2.5")
        device.record_probe_error(detail="Ping tool unavailable", timestamp=error_at)
        monkeypatch.setattr(engine, "_iso_now", lambda: checked_at)
        engine.apply_ping_result(device, _online())
        store = _store(tmp_path, [device])
        data = build_report_data(_config(tmp_path), store, run_live=False, net_info=_fake_net_info())

        row, = data["devices"]
        assert row["status"] == STATE_ONLINE
        assert row["last_probe_error"] == "Ping tool unavailable"
        assert row["last_probe_error_at"] == error_at
        assert row["last_check"] == checked_at
        assert data["summary"][STATE_PROBE_ERROR] == 0
        html = render_html(data)
        assert 'class="l">Probe errors</div>' not in html
        assert 'class="muted">(previous)</span>' in html
        assert error_at in html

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
        assert '<h2>Probe errors</h2>' not in html

        with open([p for p in paths["csv"] if p.endswith("_devices.csv")][0],
                  newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        assert rows and rows[0]["name"] == "Web"

    def test_probe_error_exports_keep_details_and_missing_metrics(self, tmp_path, monkeypatch):
        error = '=ping helper <missing> & "unavailable"'
        checked_at = "2026-01-01T00:00:05"
        monkeypatch.setattr(engine, "_iso_now", lambda: checked_at)
        store = _store(tmp_path, [Device(name="Unmeasured", ip="192.0.2.5")])
        paths = generate_report(
            _config(tmp_path), store, diag_fn=lambda d, c, activity=None: _error_outcome(d, error),
            net_info=_fake_net_info(),
        )

        data = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
        assert data["summary"][STATE_PROBE_ERROR] == 1
        device, = data["devices"]
        assert device["status"] == STATE_PROBE_ERROR
        assert device["last_probe_error"] == error
        assert device["last_probe_error_at"] == checked_at
        assert device["uptime_pct"] is device["last_packet_loss_pct"] is device["last_check"] is None
        assert device["total_checks"] == device["failed_checks"] == 0
        conn, = data["connectivity"]
        assert conn["status"] == RESULT_ERROR
        assert conn["packet_loss_pct"] is conn["avg_ms"] is None
        assert conn["checked_at"] == checked_at

        device_csv, conn_csv = paths["csv"][:2]
        with open(device_csv, newline="", encoding="utf-8") as handle:
            device_csv_row, = csv.DictReader(handle)
        with open(conn_csv, newline="", encoding="utf-8") as handle:
            conn_csv_row, = csv.DictReader(handle)
        assert device_csv_row["status"] == STATE_PROBE_ERROR
        assert device_csv_row["last_probe_error"] == "'" + error
        assert device_csv_row["last_probe_error_at"] == checked_at
        assert device_csv_row["uptime_pct"] == device_csv_row["last_packet_loss_pct"] == ""
        assert conn_csv_row["status"] == RESULT_ERROR
        assert conn_csv_row["error"] == "'" + error
        assert conn_csv_row["checked_at"] == checked_at
        assert conn_csv_row["packet_loss_pct"] == ""

        html = Path(paths["html"]).read_text(encoding="utf-8")
        assert '<div class="n" style="color:var(--warn)">1</div><div class="l">Probe errors</div>' in html
        assert '<span class="pill warn">PROBE_ERROR</span>' in html
        assert '<span class="pill bad">ERROR</span>' in html
        assert 'last measured probe' in html and checked_at in html
        assert error not in html
        assert '=ping helper &lt;missing&gt; &amp; &quot;unavailable&quot;' in html
        assert '<td>0/0</td>' not in html and 'N/A%' not in html
        assert 'No issues were identified' not in html

        workbook = load_workbook(paths["xlsx"])
        summary = {label.value: value for label, value in workbook["Summary"].iter_rows(max_col=2)}
        assert summary["Probe errors"].value == 1 and summary["Probe errors"].data_type == "n"
        assert summary["Average latency (ms)"].value == "N/A"
        cells = dict(zip(DEVICE_FIELDS, workbook["Devices"][2]))
        assert cells["status"].value == STATE_PROBE_ERROR
        assert cells["last_probe_error"].value == error and cells["last_probe_error"].data_type == "s"
        assert cells["last_probe_error_at"].value == checked_at
        assert cells["uptime_pct"].value is cells["last_packet_loss_pct"].value is None
        assert cells["total_checks"].value == 0 and cells["total_checks"].data_type == "n"
        assert cells["enabled"].data_type == "b"
        cells = dict(zip(CONNECTIVITY_FIELDS, workbook["Connectivity"][2]))
        assert cells["status"].value == RESULT_ERROR
        assert cells["error"].value == error and cells["error"].data_type == "s"
        assert cells["checked_at"].value == checked_at
        assert cells["avg_ms"].value is cells["packet_loss_pct"].value is None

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
    assert "<td>&lt;1 ms</td><td>2.5 ms</td><td>N/A</td>" in rendered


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
        assert sheet.cell(row=2, column=DEVICE_FIELDS.index("uptime_pct") + 1).data_type == "n"
        assert sheet.cell(row=2, column=DEVICE_FIELDS.index("last_packet_loss_pct") + 1).data_type == "n"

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
        assert values["Probe errors"] == 0
        assert values["Average latency (ms)"] == "N/A"
        assert values["Hostname"] == "test-host"
        assert values["Default gateway"] == "192.168.1.1"
        cells = dict(zip(DEVICE_FIELDS, workbook["Devices"][2]))
        assert cells["uptime_pct"].value is cells["last_packet_loss_pct"].value is None
        assert cells["last_probe_error"].value is cells["last_probe_error_at"].value is None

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
