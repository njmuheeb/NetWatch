"""Unit tests for configuration loading (.env / JSON / env-var precedence)."""

import json
import os

from netwatch.config.app_config import AppConfig, deep_merge, parse_env_file


def _write(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return str(path)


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

    def test_invalid_json_ignored(self, tmp_path):
        cfg_path = _write(tmp_path, "bad.json", "{ not json")
        config = AppConfig(root_dir=str(tmp_path), config_file=cfg_path, env={})
        assert config.config_file is None
        assert config.get("network", "ping_count") == 4

    def test_env_overrides_json(self, tmp_path):
        cfg_path = _write(tmp_path, "netwatch.json",
                          json.dumps({"network": {"ping_count": 7}}))
        config = AppConfig(root_dir=str(tmp_path), config_file=cfg_path,
                           env={"PING_COUNT": "2"})
        assert config.get("network", "ping_count") == 2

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
        config = AppConfig(root_dir=str(tmp_path), env={})
        assert config.devices_path.startswith(config.data_dir)

    def test_invalid_log_level_falls_back_to_info(self, tmp_path):
        config = AppConfig(root_dir=str(tmp_path), env={"LOG_LEVEL": "BANANA"})
        import logging

        assert config.log_level == logging.INFO
