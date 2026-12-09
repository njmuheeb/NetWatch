"""CLI and menu regressions with synthetic input and no network or user state."""

import builtins
import ipaddress
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from netwatch import main as cli
from netwatch.models.results import DnsResult, PortResult
from netwatch.ui import app as ui, console


@pytest.fixture
def cli_env(monkeypatch, tmp_path):
    settings = {}
    config = SimpleNamespace(
        log_dir=str(tmp_path),
        devices_path=str(tmp_path / "devices.json"),
        get=lambda *keys, default=None: settings.get(keys, default),
    )
    store = Mock()
    store.all.return_value = []
    store.count.return_value = 0
    env = SimpleNamespace(
        config=config, settings=settings, store=store,
        load=Mock(return_value=config), logging=Mock(),
        read=Mock(side_effect=AssertionError("unexpected interactive prompt")),
        resolve=Mock(side_effect=AssertionError("unexpected DNS query")),
        probe=Mock(side_effect=AssertionError("unexpected TCP probe")),
        monitor=Mock(side_effect=AssertionError("unexpected monitoring start")),
        report=Mock(side_effect=AssertionError("unexpected report generation")),
    )
    monkeypatch.setattr(cli, "load_config", env.load)
    monkeypatch.setattr(cli, "setup_logging", env.logging)
    monkeypatch.setattr(ui.DeviceStore, "load", Mock(return_value=store))
    monkeypatch.setattr(ui.ActivityLog, "record", Mock())
    monkeypatch.setattr(ui.dns_utils, "resolve_to_ip", env.resolve)
    monkeypatch.setattr(ui.ports, "check_ports", env.probe)
    monkeypatch.setattr(ui.info, "collect_network_info", Mock(return_value=ui.info.NetInfo()))
    monkeypatch.setattr(ui, "MonitorEngine", env.monitor)
    monkeypatch.setattr(ui.NetWatchApp, "_monitor_summary", Mock())
    monkeypatch.setattr(ui, "generate_report", env.report)
    monkeypatch.setattr(builtins, "input", env.read)
    monkeypatch.setattr(console, "_COLORS", False)
    return env


@pytest.mark.parametrize("port_args", [
    ["--port="], ["--port", " , "], ["--port", "443 invalid"],
    ["--port=65536"], ["--port=443", "--port="], ["--port=443,,80"],
])
def test_invalid_cli_ports_fail_before_startup(cli_env, capsys, port_args):
    assert cli.main(["--ports", "router.test", *port_args]) == 2
    assert "Invalid custom port list" in capsys.readouterr().err
    cli_env.load.assert_not_called()
    cli_env.resolve.assert_not_called()
    cli_env.probe.assert_not_called()


def test_custom_port_flag_requires_port_check(cli_env, capsys):
    assert cli.main(["--port=443"]) == 2
    assert "--port requires --ports" in capsys.readouterr().err
    cli_env.read.assert_not_called()


@pytest.mark.parametrize("selection, expected", [
    ([], [443]),
    (["--port=8080", "--port", "443, 8443"], [8080, 443, 8443]),
    (None, [443]),
])
def test_port_checks_preserve_intentional_port_selection(cli_env, selection, expected):
    cli_env.settings[("network", "default_ports")] = [443]
    cli_env.resolve.side_effect = None
    cli_env.resolve.return_value = DnsResult(target="router.test", resolved=True, addresses=["192.0.2.1"])
    cli_env.probe.side_effect = None
    cli_env.probe.return_value = [PortResult(host="192.0.2.1", port=p) for p in expected]
    if selection is None:
        # A real blank answer chooses defaults, but only after the interactive prompt.
        cli_env.read.side_effect = ["4", "router.test", "", "", "0"]
        assert cli.main([]) == 0
        assert "Use custom ports?" in cli_env.read.call_args_list[2][0][0]
    else:
        assert cli.main(["--ports", "router.test", *selection]) == 0
        cli_env.read.assert_not_called()
    cli_env.probe.assert_called_once_with("192.0.2.1", expected, timeout_sec=3.0)


@pytest.mark.parametrize("value", ["", "443 nope", [], [443, 0]])
def test_explicit_invalid_ui_ports_never_resolve(cli_env, capsys, value):
    app = ui.NetWatchApp(cli_env.config)
    assert app.menu_ports("router.test", custom_ports=value) is False
    assert "Invalid custom port list" in capsys.readouterr().out
    cli_env.read.assert_not_called()
    cli_env.resolve.assert_not_called()
    cli_env.probe.assert_not_called()


def test_empty_configured_ports_do_not_use_api_defaults(cli_env, capsys):
    cli_env.settings[("network", "default_ports")] = []
    assert cli.main(["--ports", "router.test"]) == 2
    assert "Configured default ports" in capsys.readouterr().out
    cli_env.resolve.assert_not_called()
    cli_env.probe.assert_not_called()


@pytest.mark.parametrize("option", ["--check", "--ports", "--troubleshoot"])
@pytest.mark.parametrize("target", ["", "192.0.2.01", "router.test..", "router.test|invalid"])
def test_invalid_cli_target_fails_before_startup(cli_env, capsys, option, target):
    assert cli.main([option, target]) == 2
    assert "Invalid target" in capsys.readouterr().err
    cli_env.load.assert_not_called()
    cli_env.read.assert_not_called()
    cli_env.resolve.assert_not_called()
    cli_env.probe.assert_not_called()


def test_invalid_cli_add_device_target_fails_before_startup(cli_env, capsys):
    assert cli.main(["--add-device", "Fixture", "192.0.2", "PC"]) == 2
    assert "Invalid target" in capsys.readouterr().err
    cli_env.load.assert_not_called()
    cli_env.store.add.assert_not_called()


@pytest.mark.parametrize("args", [
    ["--check", "router.test", "--ports", "router.test"],
    ["--info", "--monitor-cycles", "2"],
])
def test_top_level_cli_actions_are_mutually_exclusive(cli_env, args):
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 2
    cli_env.load.assert_not_called()


def test_no_live_without_report_fails_before_startup(cli_env, capsys):
    assert cli.main(["--no-live"]) == 2
    assert "--no-live requires --report" in capsys.readouterr().err
    cli_env.load.assert_not_called()
    cli_env.read.assert_not_called()


@pytest.mark.parametrize("count", ["0", "-2"])
def test_nonpositive_cli_monitor_cycles_fail_before_startup(cli_env, capsys, count):
    assert cli.main(["--monitor-cycles", count]) == 2
    assert "positive integer" in capsys.readouterr().err
    cli_env.load.assert_not_called()
    cli_env.read.assert_not_called()


def test_noninteger_cli_monitor_cycles_are_an_argument_error(cli_env):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--monitor-cycles", "invalid"])
    assert exc.value.code == 2
    cli_env.load.assert_not_called()


@pytest.mark.parametrize("count", ["invalid", "0", "-2"])
def test_invalid_interactive_cycles_do_not_start_monitoring(cli_env, capsys, count):
    cli_env.store.all.return_value = [SimpleNamespace(enabled=True)]
    cli_env.read.side_effect = [count]
    ui.NetWatchApp(cli_env.config).menu_monitor()
    assert "positive integer" in capsys.readouterr().out
    cli_env.monitor.assert_not_called()


@pytest.mark.parametrize("reply, cycles", [("", None), ("2", 2)])
def test_interactive_monitor_accepts_deliberate_blank_or_positive_count(cli_env, reply, cycles):
    cli_env.store.all.return_value = [SimpleNamespace(enabled=True)]
    cli_env.read.side_effect = [reply]
    cli_env.monitor.side_effect = None
    app = ui.NetWatchApp(cli_env.config)
    app.menu_monitor()
    cli_env.monitor.return_value.run.assert_called_once_with(cycles=cycles, on_cycle=app._monitor_callback)


@pytest.mark.parametrize("answers", [(), ("3",), ("4", "router.test"), ("7",), ("A",), ("2",)])
@pytest.mark.parametrize("interrupt, status", [(EOFError, 0), (KeyboardInterrupt, 130)])
def test_interrupted_prompts_do_not_redraw_or_start_default_actions(cli_env, capsys, answers, interrupt, status):
    cli_env.store.all.return_value = [SimpleNamespace(enabled=True)]
    cli_env.read.side_effect = [*answers, interrupt]
    assert cli.main([]) == status
    assert cli_env.read.call_count == len(answers) + 1
    output = capsys.readouterr().out
    assert output.count("Main menu") == 1
    assert "Unexpected error" not in output
    cli_env.resolve.assert_not_called()
    cli_env.probe.assert_not_called()
    cli_env.monitor.assert_not_called()
    cli_env.report.assert_not_called()


def test_cli_monitor_cancels_a_running_session(cli_env, capsys):
    cli_env.store.all.return_value = [SimpleNamespace(enabled=True)]
    cli_env.monitor.side_effect = None
    engine = cli_env.monitor.return_value
    engine.run.side_effect = KeyboardInterrupt
    assert cli.main(["--monitor-cycles", "2"]) == 130
    assert engine.run.call_args.kwargs["cycles"] == 2
    engine.stop.assert_called_once_with()
    cli_env.read.assert_not_called()
    assert "Cancelled." in capsys.readouterr().err


@pytest.mark.parametrize("failure", [ValueError("malformed config"), FileNotFoundError("config missing")])
def test_explicit_config_errors_exit_cleanly(cli_env, capsys, failure):
    cli_env.load.side_effect = failure
    assert cli.main(["--config", "fixture.json", "--info"]) == 2
    cli_env.load.assert_called_once_with(config_file="fixture.json")
    cli_env.logging.assert_not_called()
    assert "Could not load configuration" in capsys.readouterr().err


@pytest.mark.parametrize("result, status", [
    (OSError("output directory unavailable"), 1), ({}, 1), ({"html": "fixture.html"}, 0),
])
def test_report_cli_returns_output_status(cli_env, capsys, result, status):
    cli_env.report.side_effect = result if isinstance(result, Exception) else None
    cli_env.report.return_value = result
    assert cli.main(["--report", "--no-live"]) == status
    assert cli_env.report.call_args.kwargs["run_live"] is False
    output = capsys.readouterr().out
    assert ("Report written to:" if status == 0 else "Report generation failed:") in output


@pytest.mark.parametrize("netmask, total, usable, host_range", [
    ("0.0.0.0", "4294967296", "4294967294", "0.0.0.1 - 255.255.255.254"),
    ("255.255.255.0", "256", "254", "192.0.2.1 - 192.0.2.254"),
    ("255.255.255.254", "2", "2", "192.0.2.4 - 192.0.2.5"),
    ("255.255.255.255", "1", "1", "192.0.2.5 - 192.0.2.5"),
])
def test_subnet_summary_does_not_enumerate_hosts(monkeypatch, netmask, total, usable, host_range):
    forbidden = Mock(side_effect=AssertionError("must not enumerate subnet hosts"))
    monkeypatch.setattr(ipaddress.IPv4Network, "hosts", forbidden)
    summary = dict(ui._summarize_subnet("192.0.2.5", netmask))
    assert summary["Total addresses"] == total
    assert summary["Usable host addresses"] == usable
    assert summary["Usable host range"] == host_range
    forbidden.assert_not_called()


def test_port_table_does_not_render_banner_controls(monkeypatch):
    monkeypatch.setattr(console, "_COLORS", False)
    result = PortResult(host="192.0.2.1", port=443, banner="\x07server\r\n\x1b\x85\u202e ready")
    rendered = ui._port_table([result])
    assert "server ready" in rendered
    assert len(rendered.splitlines()) == 4
    assert not any(char in rendered for char in "\x07\r\x1b\x85\u202e")
