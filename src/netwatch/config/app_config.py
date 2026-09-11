"""Configuration handling for NetWatch.

Configuration is resolved in this order (later sources override earlier):

1. Built-in defaults (``netwatch/config/defaults.py``).
2. ``.env`` file (optional, KEY=VALUE pairs, no third-party library).
3. A JSON config file ``netwatch.json`` passed via ``--config`` or looked up
   in the project root / current directory.
4. Environment variables (NETWATCH_*).

No secrets are stored by NetWatch; the ``.env``/``.env.example`` mechanism is
provided for users who want to change logging levels, paths or thresholds.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import sys
from typing import Any, Dict, Optional

from ..config.defaults import DEFAULT_CONFIG

_ENV_KEY_RE = re.compile(r"^(?:NETWATCH_)?([A-Z_]+)=(.*)$")
_SECTION_KEYS = {
    "LOG_LEVEL": ("app", "log_level"),
    "DATA_DIR": ("paths", "data_dir"),
    "LOG_DIR": ("paths", "log_dir"),
    "REPORT_DIR": ("paths", "report_dir"),
    "PING_COUNT": ("network", "ping_count"),
    "TCP_TIMEOUT": ("network", "tcp_timeout_sec"),
    "MONITOR_INTERVAL": ("monitoring", "interval_sec"),
    "LATENCY_WARN_MS": ("monitoring", "latency_warn_ms"),
}

logger = logging.getLogger("netwatch.config")


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge ``override`` into a copy of ``base``."""
    merged = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def parse_env_file(path: str) -> Dict[str, str]:
    """Parse a minimal KEY=VALUE .env file (ignores comments and blanks)."""
    values: Dict[str, str] = {}
    if not path or not os.path.exists(path):
        return values
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip("\"'")
                if key:
                    values[key] = value
    except OSError:
        pass
    return values


def _find_root_dir() -> str:
    """Locate the project root (the directory that contains ``src/``).

    The project root is preferred over the current working directory so that
    data/log/report paths stay stable no matter where NetWatch is launched
    from. Falls back to the CWD when the layout is unknown.
    """
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    # here == <project>/src ; the project root is its parent.
    project_root = os.path.dirname(here)
    candidates = []
    if os.path.isdir(project_root):
        candidates.append(project_root)
    candidates.append(os.getcwd())
    for candidate in candidates:
        try:
            if os.path.isdir(candidate):
                return candidate
        except OSError:
            continue
    return os.getcwd()


def _coerce(key: str, value: Any, current: Any) -> Any:
    """Coerce a string from .env/ENV into the right primitive type."""
    if isinstance(current, bool):
        return str(value).strip().lower() in ("1", "true", "yes", "on")
    if isinstance(current, int):
        try:
            return int(str(value).strip())
        except ValueError:
            return current
    if isinstance(current, float):
        try:
            return float(str(value).strip())
        except ValueError:
            return current
    return value


class AppConfig:
    """Immutable-ish application configuration with safe attribute access."""

    def __init__(
        self,
        config_file: Optional[str] = None,
        root_dir: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
    ) -> None:
        self.root_dir: str = root_dir or _find_root_dir()
        self.config_file: Optional[str] = None
        raw: Dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)

        # 1) Optional .env in the project root.
        dotenv_path = os.path.join(self.root_dir, ".env")
        env_values = env if env is not None else parse_env_file(dotenv_path)

        # 2) Optional JSON config file.
        json_values: Dict[str, Any] = {}
        candidates = []
        if config_file:
            candidates.append(config_file)
        else:
            candidates.append(os.path.join(self.root_dir, "netwatch.json"))
            candidates.append(os.path.join(os.getcwd(), "netwatch.json"))
        for candidate in candidates:
            if os.path.isfile(candidate):
                try:
                    with open(candidate, "r", encoding="utf-8") as handle:
                        loaded = json.load(handle)
                    if isinstance(loaded, dict):
                        json_values = loaded
                        self.config_file = os.path.abspath(candidate)
                        break
                except (OSError, ValueError) as exc:
                    logger.warning("Ignoring invalid config file %s: %s", candidate, exc)

        # 3) Environment variables NETWATCH_* (highest precedence).
        os_env = {k: v for k, v in os.environ.items() if k.startswith("NETWATCH_")}
        for key, value in os_env.items():
            env_values.setdefault(key.replace("NETWATCH_", ""), value)

        # Apply JSON overrides.
        raw = deep_merge(raw, json_values)

        # Apply .env / environment overrides with type coercion.
        for key, (section, field) in _SECTION_KEYS.items():
            if key in env_values:
                raw[section][field] = _coerce(key, env_values[key], raw[section][field])

        self._data = raw
        self.resolve_paths()

    # -- convenience accessors -------------------------------------------------
    def section(self, name: str) -> Dict[str, Any]:
        """Return a deep copy of a top-level configuration section."""
        return copy.deepcopy(self._data.get(name, {}))

    def get(self, *path: str, default: Any = None) -> Any:
        """Nested lookup, e.g. ``config.get("network", "ping_count")``."""
        current: Any = self._data
        for part in path:
            if not isinstance(current, dict) or part not in current:
                return default
            current = current[part]
        return current

    # -- path helpers ----------------------------------------------------------
    def _resolve(self, value: str) -> str:
        """Resolve a possibly-relative runtime path against the root dir."""
        expanded = os.path.expanduser(os.path.expandvars(value))
        if os.path.isabs(expanded):
            return expanded
        return os.path.normpath(os.path.join(self.root_dir, expanded))

    def resolve_paths(self) -> None:
        """Make path configuration entries absolute and create the folders."""
        for key in ("data_dir", "log_dir", "report_dir"):
            value = str(self.get("paths", key, default=key))
            self._data["paths"][key] = self._resolve(value)
        for key in ("data_dir", "log_dir", "report_dir"):
            path = self._data["paths"][key]
            try:
                os.makedirs(path, exist_ok=True)
            except OSError as exc:
                logger.warning("Could not create directory %s: %s", path, exc)

    @property
    def data_dir(self) -> str:
        return str(self._data["paths"]["data_dir"])

    @property
    def log_dir(self) -> str:
        return str(self._data["paths"]["log_dir"])

    @property
    def report_dir(self) -> str:
        return str(self._data["paths"]["report_dir"])

    @property
    def devices_path(self) -> str:
        return os.path.join(self.data_dir, str(self.get("paths", "devices_file", default="devices.json")))

    @property
    def log_file(self) -> str:
        return os.path.join(self.log_dir, "netwatch.log")

    @property
    def log_level(self) -> int:
        return getattr(logging, str(self.get("app", "log_level", default="INFO")).upper(), logging.INFO)


def load_config(config_file: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> AppConfig:
    """Load and return the application configuration (see module docstring)."""
    return AppConfig(config_file=config_file, env=env)
