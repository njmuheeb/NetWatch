"""Console rendering for successfully measured and unmeasured probes."""

from unittest.mock import Mock

import pytest

from netwatch.config.app_config import AppConfig
from netwatch.models.device import Device
from netwatch.models.results import RESULT_ERROR, RESULT_OFFLINE, STATE_PROBE_ERROR, DnsResult, PingResult
from netwatch.monitoring import engine
from netwatch.network.info import NetInfo
from netwatch.troubleshooting import assistant
from netwatch.troubleshooting.engine import DiagnosticContext
from netwatch.ui import app as ui, console

MEASURED_AT = "2026-01-01T00:00:01"
ERROR_AT = "2026-01-01T00:00:03"
ERROR = "Local ping tool unavailable"


@pytest.fixture
def app(monkeypatch, tmp_path):
    config = Mock(spec=AppConfig, log_dir=str(tmp_path), devices_path=str(tmp_path / "devices.json"))
    config.get.side_effect = lambda *keys, default=None: default
    store = Mock(spec=ui.DeviceStore)
    store.all.return_value = []
    monkeypatch.setattr(ui.DeviceStore, "load", Mock(return_value=store))
    monkeypatch.setattr(ui.ActivityLog, "open", Mock(return_value=Mock(path="")))
    monkeypatch.setattr(ui.info, "collect_network_info", Mock(return_value=NetInfo()))
    monkeypatch.setattr(console, "_COLORS", False)
    return ui.NetWatchApp(config, cli_mode=True)


def _measured_device():
    device = Device(name="Mixed", ip="192.0.2.3")
    device.record_probe(ok=True, avg_latency_ms=3.0, packet_loss_pct=25.0, timestamp=MEASURED_AT)
    return device


@pytest.mark.parametrize("view", ["dashboard", "device_list", "monitor", "topology"])
def test_device_views_separate_probe_errors_from_last_measurements(app, capsys, view):
    fresh = Device(name="Fresh", ip="192.0.2.1")
    unmeasured = Device(name="Unmeasured", ip="192.0.2.2")
    mixed = _measured_device()
    for device in (unmeasured, mixed):
        device.record_probe_error(detail=ERROR, timestamp=ERROR_AT)
    app.store.all.return_value = [fresh, unmeasured, mixed]

    {
        "dashboard": app.menu_dashboard,
        "device_list": app._print_device_list,
        "monitor": lambda: app._monitor_callback(1, []),
        "topology": app.menu_topology,
    }[view]()

    output = capsys.readouterr().out
    fresh_row = next(row for row in output.splitlines() if fresh.name in row)
    unmeasured_row = next(row for row in output.splitlines() if unmeasured.name in row)
    mixed_row = next(row for row in output.splitlines() if mixed.name in row)
    assert "N/A" in fresh_row and "100.0%" not in fresh_row
    assert "PROBE_ERROR" in unmeasured_row and "N/A" in unmeasured_row
    assert "PROBE_ERROR" in mixed_row
    assert "last measured" in output.lower()
    if view in ("dashboard", "monitor"):
        assert "3.0 ms" in mixed_row and "25.0%" in mixed_row
    if view in ("device_list", "monitor"):
        assert "100.0%" in mixed_row
    if view == "dashboard":
        assert "2   Probe errors" in output
        assert "No measured non-replies recorded." in output
    if view == "topology":
        assert "3ms" in mixed_row
    else:
        assert ERROR in output and ERROR_AT in output


@pytest.mark.parametrize("status", [RESULT_ERROR, RESULT_OFFLINE])
def test_cli_ping_distinguishes_raw_error_from_measured_nonreply(app, monkeypatch, capsys, status):
    target = "192.0.2.5"
    error = status == RESULT_ERROR
    result = PingResult(
        target=target, status=status, sent=0 if error else 3,
        packet_loss_pct=None if error else 100.0, error=ERROR if error else "",
    )
    monkeypatch.setattr(ui.dns_utils, "resolve_to_ip", Mock(return_value=DnsResult(target, True, [target])))
    monkeypatch.setattr(ui.dns_utils, "reverse_lookup", Mock(return_value=None))
    monkeypatch.setattr(ui, "_safe_ping", Mock(return_value=result))

    app.menu_connectivity(target)

    output = capsys.readouterr().out
    assert f"Result : {status}" in output
    if error:
        assert "N/A (probe not measured)" in output
        assert "0/0 replies" not in output and "100.0%" not in output
        assert output.count(ERROR) == 1
        app.activity.record.assert_called_with(target, "ping", "PROBE_ERROR", ERROR)
    else:
        assert "0/3 replies" in output and "100.0%" in output
        assert "avg=N/A" in output
        assert "probe not measured" not in output


def test_troubleshooting_displays_raw_error_without_control_characters(app, monkeypatch, capsys):
    target = "192.0.2.5"
    ping = PingResult(target=target, status=RESULT_ERROR, packet_loss_pct=None, error=ERROR + "\x1b")
    context = DiagnosticContext(target=target, ping=ping)
    monkeypatch.setattr(assistant, "run_troubleshooting", Mock(return_value={"context": context, "findings": []}))

    app.menu_troubleshoot(target)

    output = capsys.readouterr().out
    assert "ICMP result : ERROR" in output
    assert "N/A (probe not measured)" in output and ERROR in output
    assert "No problems detected" not in output
    assert "\x1b" not in output


@pytest.mark.parametrize("has_measurement", [False, True])
def test_device_detail_displays_probe_error_without_replacing_metrics(app, monkeypatch, capsys, has_measurement):
    device = _measured_device() if has_measurement else Device(name="New", ip="192.0.2.5")
    result = PingResult(target=device.ip, status=RESULT_ERROR, packet_loss_pct=None, error=ERROR)
    monkeypatch.setattr(app, "_pick_device", Mock(return_value=device))
    monkeypatch.setattr(engine, "_iso_now", lambda: ERROR_AT)
    monkeypatch.setattr(engine, "ping", Mock(return_value=result))
    before = device.to_dict()["metrics"]

    app._test_device()

    output = capsys.readouterr().out
    assert "Status : PROBE_ERROR" in output
    assert "N/A (probe not measured)" in output
    assert ERROR_AT in output and ERROR in output
    if has_measurement:
        assert f"Last measured ({MEASURED_AT}): latency 3.0 ms, loss 25.0%, uptime 100.0%" in output
    else:
        assert "Last measured" not in output
    assert device.to_dict()["metrics"] == {
        **before, "last_status": STATE_PROBE_ERROR, "last_probe_error": ERROR, "last_probe_error_at": ERROR_AT,
    }
    app.store.save.assert_called_once_with()
