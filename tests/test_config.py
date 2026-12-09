"""Unit tests for configuration loading (.env / JSON / env-var precedence)."""

import json
import logging
import os

import pytest

from netwatch.config import app_config
from netwatch.config.app_config import AppConfig, deep_merge, parse_env_file


def _write(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return str(path)


@pytest.fixture(autouse=True)
def _isolate_process_env(monkeypatch):
    for key in tuple(os.environ):
        if key.startswith("NETWATCH_"):
            monkeypatch.delenv(key)


class TestConfigMerging:
    def test_defaults_when_nothing_provided(self, tmp_path):
        config = AppConfig(root_dir=str(tmp_path), env={})
        assert config.get("network", "ping_count") == 4
        assert config.get("monitoring", "interval_sec") == 30
        assert config.get("app", "name") == "NetWatch"

    def test_deep_merge(self):
        base = {"a": {"b": 1, "c": 2}, "d": 3}
        merged = deep_merge(base, {"a": {"c": 9}, "d": 10})
        assert merged == {"a": {"b": 1, "c": 9}, "d": 10}
        # original dict is untouched
        assert base["a"]["c"] == 2

    def test_json_config_overrides(self, tmp_path):
        cfg_path = _write(tmp_path, "netwatch.json",
                          json.dumps({"network": {"ping_count": 7},
                                      "monitoring": {"latency_warn_ms": 250}}))
        config = AppConfig(root_dir=str(tmp_path), config_file=cfg_path, env={})
        assert config.get("network", "ping_count") == 7
        assert config.get("monitoring", "latency_warn_ms") == 250
        assert config.get("network", "tcp_timeout_sec") == 3  # untouched default

    @pytest.mark.parametrize("content, message", [
        ("{ not json", "Invalid JSON"),
        ("[]", "must contain a JSON object"),
        ("null", "must contain a JSON object"),
        ('{"paths": []}', "section 'paths'"),
    ])
    def test_invalid_explicit_json_raises(self, tmp_path, content, message):
        _write(tmp_path, "netwatch.json", '{}')
        cfg_path = _write(tmp_path, "bad.json", content)
        with pytest.raises(ValueError, match=message):
            AppConfig(root_dir=str(tmp_path), config_file=cfg_path, env={})
        assert not (tmp_path / "data").exists()

    def test_missing_explicit_json_raises(self, tmp_path):
        _write(tmp_path, "netwatch.json", '{}')
        with pytest.raises(FileNotFoundError):
            AppConfig(root_dir=str(tmp_path), config_file=str(tmp_path / "missing.json"), env={})
        assert not (tmp_path / "data").exists()

    @pytest.mark.parametrize("section, field, value", [
        ("network", "ping_count", None),
        ("network", "ping_timeout_ms", -2),
        ("network", "tcp_timeout_sec", 0),
        ("network", "tcp_timeout_sec", float("inf")),
        ("monitoring", "interval_sec", False),
        ("monitoring", "max_workers", 1.5),
        ("monitoring", "latency_warn_ms", float("nan")),
        ("monitoring", "packet_loss_warn_pct", 101),
        ("troubleshooting", "critical_latency_ms", "fast"),
        ("paths", "data_dir", None),
        ("paths", "report_dir", " "),
        ("paths", "log_dir", "a\x00b"),
    ])
    def test_invalid_settings_fail_before_creating_runtime_dirs(self, tmp_path, section, field, value):
        config_path = _write(tmp_path, "explicit.json", json.dumps({section: {field: value}}))
        with pytest.raises(ValueError, match=rf"{section}\.{field}"):
            AppConfig(root_dir=str(tmp_path), config_file=config_path, env={})
        assert {path.name for path in tmp_path.iterdir()} == {"explicit.json"}

    def test_numeric_environment_overrides_use_declared_setting_types(self, tmp_path):
        config_path = _write(tmp_path, "explicit.json", '{"network": {"ping_count": null}}')
        config = AppConfig(root_dir=str(tmp_path), config_file=config_path, env={
            "PING_COUNT": "2", "TCP_TIMEOUT": "0.25",
        })
        assert config.get("network", "ping_count") == 2
        assert config.get("network", "tcp_timeout_sec") == 0.25

    def test_invalid_discovered_json_ignored(self, tmp_path):
        _write(tmp_path, "netwatch.json", "{ not json")
        config = AppConfig(root_dir=str(tmp_path), env={})
        assert config.config_file is None
        assert config.get("network", "ping_count") == 4

    def test_env_overrides_json(self, tmp_path):
        cfg_path = _write(tmp_path, "netwatch.json",
                          json.dumps({"network": {"ping_count": 7}}))
        config = AppConfig(root_dir=str(tmp_path), config_file=cfg_path,
                           env={"PING_COUNT": "2"})
        assert config.get("network", "ping_count") == 2

    def test_json_dotenv_and_process_precedence(self, tmp_path, monkeypatch):
        cfg_path = _write(tmp_path, "netwatch.json", json.dumps({
            "network": {"ping_count": 7, "tcp_timeout_sec": 8},
            "monitoring": {"interval_sec": 50, "latency_warn_ms": 250},
        }))
        _write(tmp_path, ".env", (
            "NETWATCH_PING_COUNT=6\n"
            "TCP_TIMEOUT=4\n"
            "NETWATCH_MONITOR_INTERVAL=20\n"
            "MONITOR_INTERVAL=60\n"
            "NETWATCH_LATENCY_WARN_MS=180\n"
        ))
        monkeypatch.setenv("NETWATCH_PING_COUNT", "2")
        monkeypatch.setenv("NETWATCH_TCP_TIMEOUT", "not an integer")
        monkeypatch.setenv("TCP_TIMEOUT", "99")

        config = AppConfig(root_dir=str(tmp_path))

        assert config.config_file == cfg_path
        assert config.get("network", "ping_count") == 2
        assert config.get("network", "tcp_timeout_sec") == 4
        assert config.get("monitoring", "interval_sec") == 20
        assert config.get("monitoring", "latency_warn_ms") == 180

    def test_injected_env_replaces_file_and_process_env(self, tmp_path, monkeypatch):
        _write(tmp_path, ".env", "NETWATCH_LOG_LEVEL=DEBUG\nPING_COUNT=6\n")
        monkeypatch.setenv("NETWATCH_PING_COUNT", "9")
        monkeypatch.setenv("NETWATCH_LOG_LEVEL", "ERROR")
        monkeypatch.setenv("NETWATCH_DATA_DIR", str(tmp_path / "ambient"))
        env = {"LOG_LEVEL": "DEBUG", "NETWATCH_LOG_LEVEL": "WARNING"}

        config = AppConfig(root_dir=str(tmp_path), env=env)
        assert config.log_level == logging.WARNING
        assert config.get("network", "ping_count") == 4
        assert config.data_dir == str(tmp_path / "data")
        assert env == {"LOG_LEVEL": "DEBUG", "NETWATCH_LOG_LEVEL": "WARNING"}

        config = AppConfig(root_dir=str(tmp_path), env={})
        assert config.log_level == logging.INFO
        assert config.get("network", "ping_count") == 4
        assert not (tmp_path / "ambient").exists()

    def test_injected_env_does_not_expand_ambient_path_variables(self, tmp_path, monkeypatch):
        monkeypatch.setenv("NETWATCH_DATA_DIR", str(tmp_path / "ambient"))
        config = AppConfig(root_dir=str(tmp_path), env={"DATA_DIR": "$NETWATCH_DATA_DIR"})
        assert config.data_dir == str(tmp_path / "$NETWATCH_DATA_DIR")
        assert not (tmp_path / "ambient").exists()

    def test_explicit_root_does_not_discover_cwd_json(self, tmp_path, monkeypatch):
        cwd = tmp_path / "cwd"
        _write(cwd, "netwatch.json", '{"network": {"ping_count": 9}}')
        monkeypatch.chdir(cwd)

        config = AppConfig(root_dir=str(tmp_path / "root"), env={})

        assert config.config_file is None
        assert config.get("network", "ping_count") == 4

    @pytest.mark.parametrize("layout, marker, checkout", [
        ("src", True, True), ("src", False, False), ("site-packages", True, False),
    ])
    def test_default_root_requires_checkout(self, tmp_path, monkeypatch, layout, marker, checkout):
        project = tmp_path / "project"
        if marker:
            _write(project, "pyproject.toml", "")
        module = project / layout / "netwatch" / "config" / "app_config.py"
        monkeypatch.setattr(app_config, "__file__", str(module))
        cwd = tmp_path / "cwd"
        cfg_path = _write(cwd, "netwatch.json", '{"network": {"ping_count": 9}}')
        monkeypatch.chdir(cwd)

        config = AppConfig(env={})

        assert config.data_dir == str((project if checkout else cwd) / "data")
        assert config.config_file == cfg_path  # Optional CWD fallback still works.

    def test_env_file_parsing(self, tmp_path):
        env_path = _write(tmp_path, ".env", (
            "# comment\n"
            "NETWATCH_LOG_LEVEL=DEBUG\n"
            "NETWATCH_PING_COUNT=6\n"
            'NETWATCH_TCP_TIMEOUT="4"\n'
            "\n"
        ))
        values = parse_env_file(env_path)
        assert values["NETWATCH_LOG_LEVEL"] == "DEBUG"
        assert values["NETWATCH_PING_COUNT"] == "6"
        assert values["NETWATCH_TCP_TIMEOUT"] == "4"

    def test_paths_created(self, tmp_path):
        root = tmp_path / "approot"
        config = AppConfig(root_dir=str(root), env={})
        assert os.path.isdir(config.data_dir)
        assert os.path.isdir(config.log_dir)
        assert os.path.isdir(config.report_dir)
        assert config.data_dir.startswith(str(root))

    def test_devices_path_under_data_dir(self, tmp_path):
        root = tmp_path / "root"
        data_dir = tmp_path / "inventory"
        cfg_path = _write(root, "netwatch.json", json.dumps({
            "paths": {"devices_file": "branch devices.json", "data_dir": str(data_dir)},
        }))
        config = AppConfig(root_dir=str(root), config_file=cfg_path, env={})
        assert config.devices_path == str(data_dir / "branch devices.json")
        assert data_dir.is_dir()

    @pytest.mark.parametrize("name", [
        None, 123, "", ".", "..", "../devices.json", r"..\devices.json",
        "nested/devices.json", r"nested\devices.json", "/devices.json", r"\devices.json",
        r"C:\devices.json", "C:devices.json", r"\\server\share\devices.json",
        "devices.json:stream", "NUL.json", "devices.json. ", "a\x00b",
    ])
    def test_unsafe_devices_file_raises_before_creating_runtime_dirs(self, tmp_path, name):
        cfg_path = _write(tmp_path, "netwatch.json", json.dumps({"paths": {"devices_file": name}}))
        with pytest.raises(ValueError, match=r"paths\.devices_file"):
            AppConfig(root_dir=str(tmp_path), config_file=cfg_path, env={})
        assert {path.name for path in tmp_path.iterdir()} == {"netwatch.json"}

    def test_invalid_log_level_falls_back_to_info(self, tmp_path):
        config = AppConfig(root_dir=str(tmp_path), env={"LOG_LEVEL": "BANANA"})
        assert config.log_level == logging.INFO
