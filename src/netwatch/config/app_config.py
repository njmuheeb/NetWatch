"""Configuration handling for NetWatch.

Configuration is resolved in this order (later sources override earlier):

1. Built-in defaults (``netwatch/config/defaults.py``).
2. JSON from ``--config``, or ``netwatch.json`` in the project root then CWD.
3. The project root's optional ``.env`` (bare keys or ``NETWATCH_`` keys;
   the prefixed spelling takes precedence if both are set).
4. Process environment variables (``NETWATCH_`` keys only).

No secrets are stored by NetWatch; the ``.env``/``.env.example`` mechanism is
provided for users who want to change logging levels, paths or thresholds.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
from typing import Any, Dict, Optional

from ..config.defaults import DEFAULT_CONFIG

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_DEVICE_NAMES = re.compile(
    r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9\u00b9\u00b2\u00b3]"
)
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


def _read_json_config(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        try:
            loaded = json.load(handle)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"Invalid JSON in config file {path!r}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"Config file {path!r} must contain a JSON object")
    for section in DEFAULT_CONFIG:
        if section in loaded and not isinstance(loaded[section], dict):
            raise ValueError(f"Config section {section!r} in {path!r} must be a JSON object")
    return loaded


def _find_root_dir() -> str:
    """Use the source checkout's root; installed packages use the CWD."""
    source_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    project_root = os.path.dirname(source_dir)
    if os.path.normcase(os.path.basename(source_dir)) == "src" and os.path.isfile(
        os.path.join(project_root, "pyproject.toml")
    ):
        return project_root
    return os.getcwd()


def _coerce(value: str, current: Any) -> Any:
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
    """Application configuration with optional isolated inputs.

    An explicit root limits JSON discovery to that root. An injected ``env``
    replaces both dotenv and process inputs, using dotenv key rules; runtime
    paths are then literal (no ambient variable or home expansion).
    """

    def __init__(
        self,
        config_file: Optional[str] = None,
        root_dir: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
    ) -> None:
        self.root_dir = os.path.abspath(root_dir if root_dir is not None else _find_root_dir())
        self.config_file: Optional[str] = None
        self._expand_paths = env is None

        json_values = {}
        if config_file is not None:
            json_values = _read_json_config(config_file)
            self.config_file = os.path.abspath(config_file)
        else:
            candidates = [os.path.join(self.root_dir, "netwatch.json")]
            if root_dir is None and self.root_dir != os.getcwd():
                candidates.append(os.path.join(os.getcwd(), "netwatch.json"))
            for candidate in candidates:
                try:
                    json_values = _read_json_config(candidate)
                except FileNotFoundError:
                    continue
                except (OSError, ValueError) as exc:
                    logger.warning("Ignoring invalid config file %s: %s", candidate, exc)
                else:
                    self.config_file = candidate
                    break

        raw = deep_merge(DEFAULT_CONFIG, json_values)
        dotenv = parse_env_file(os.path.join(self.root_dir, ".env")) if env is None else env
        process_env = os.environ if env is None else {}
        for key, (section, field) in _SECTION_KEYS.items():
            prefixed = f"NETWATCH_{key}"
            for source, source_key in ((dotenv, key), (dotenv, prefixed), (process_env, prefixed)):
                value = source.get(source_key)
                if value is not None:
                    raw[section][field] = _coerce(value, raw[section][field])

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
        if self._expand_paths:
            value = os.path.expanduser(os.path.expandvars(value))
        return os.path.abspath(os.path.join(self.root_dir, value))

    def _devices_filename(self) -> str:
        name = self.get("paths", "devices_file")
        if (
            not isinstance(name, str)
            or not name
            or name.endswith((".", " "))
            or _INVALID_FILENAME_CHARS.search(name)
            or _WINDOWS_DEVICE_NAMES.fullmatch(name.split(".", 1)[0].rstrip(" ").upper())
        ):
            raise ValueError("paths.devices_file must be a safe filename within data_dir")
        return name

    def resolve_paths(self) -> None:
        """Make path configuration entries absolute and create the folders."""
        self._devices_filename()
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
        return os.path.join(self.data_dir, self._devices_filename())

    @property
    def log_file(self) -> str:
        return os.path.join(self.log_dir, "netwatch.log")

    @property
    def log_level(self) -> int:
        return getattr(logging, str(self.get("app", "log_level", default="INFO")).upper(), logging.INFO)


def load_config(config_file: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> AppConfig:
    """Load and return the application configuration (see module docstring)."""
    return AppConfig(config_file=config_file, env=env)
