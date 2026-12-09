"""Logging helpers: Python logging configuration and a structured activity log.

Two streams are produced:

* ``logs/netwatch.log``          - diagnostic log (Python ``logging``).
* ``logs/netwatch_activity.csv`` - structured activity log with columns
  ``timestamp,device,operation,result,error`` used by the in-app log viewer.
"""

from __future__ import annotations

import csv
import logging
import os
import threading
from collections import deque
from logging.handlers import RotatingFileHandler
from typing import List, Optional

from ..config.app_config import AppConfig

ACTIVITY_FILE = "netwatch_activity.csv"
_ACTIVITY_FIELDS = ["timestamp", "device", "operation", "result", "error"]
_MAX_ACTIVITY_BYTES = 2 * 1024 * 1024  # 2 MB before rotating to .1

logger = logging.getLogger("netwatch.core.logging")


def setup_logging(config: AppConfig) -> logging.Logger:
    """Configure root-ish netwatch logging (file + console). Call once at start."""
    root = logging.getLogger("netwatch")
    root.setLevel(config.log_level)
    if root.handlers:
        return root  # already configured (e.g. in tests)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    try:
        file_handler = RotatingFileHandler(
            config.log_file, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError as exc:
        # Logging must never crash the application - fall back to console only.
        print("[NetWatch] WARNING: cannot open log file: %s" % exc)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    # Keep the terminal clean: full INFO goes to the log file, the console
    # only surfaces warnings and errors.
    console.setLevel(max(config.log_level, logging.WARNING))
    root.addHandler(console)
    root.propagate = False
    return root


def _rotate_if_needed(path: str) -> None:
    try:
        if os.path.exists(path) and os.path.getsize(path) >= _MAX_ACTIVITY_BYTES:
            backup = path + ".1"
            if os.path.exists(backup):
                os.remove(backup)
            os.rename(path, backup)
    except OSError:
        pass


class ActivityLog:
    """Thread-safe CSV activity log (timestamp, device, operation, result, error)."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or ""
        self._lock = threading.Lock()

    def open(self, path: str) -> "ActivityLog":
        self.path = path
        return self

    def record(self, device: str, operation: str, result: str, error: str = "") -> None:
        """Append one activity row. Never raises - failures degrade silently."""
        if not self.path:
            return
        try:
            with self._lock:
                _rotate_if_needed(self.path)
                file_exists = os.path.isfile(self.path)
                with open(self.path, "a", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=_ACTIVITY_FIELDS)
                    if not file_exists:
                        writer.writeheader()
                    writer.writerow(
                        {
                            "timestamp": _now_iso(),
                            "device": str(device),
                            "operation": str(operation),
                            "result": str(result),
                            "error": str(error),
                        }
                    )
        except OSError as exc:
            logger.warning("Could not write activity log: %s", exc)

    def read(self, limit: int = 50) -> List[dict]:
        """Return the most recent ``limit`` activity rows (newest first)."""
        if limit <= 0 or not self.path or not os.path.isfile(self.path):
            return []
        try:
            with open(self.path, "r", newline="", encoding="utf-8", errors="replace") as handle:
                reader = csv.DictReader(handle)
                rows = deque((row for row in reader if any(row.get(k) for k in _ACTIVITY_FIELDS)), maxlen=limit)
        except (OSError, csv.Error):
            return []
        return list(reversed(rows))


def _now_iso() -> str:
    import datetime

    return datetime.datetime.now().isoformat(timespec="seconds")


def get_recent_events(path: str, limit: int = 20) -> List[dict]:
    """Convenience wrapper used by the dashboard for 'recent activity'."""
    return ActivityLog().open(path).read(limit=limit)


# Re-export for convenience.
def configure(config: AppConfig) -> logging.Logger:
    return setup_logging(config)
