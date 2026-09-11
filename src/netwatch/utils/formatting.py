"""Formatting helpers shared by the UI and the report generators."""

from __future__ import annotations

import datetime
import re
from typing import Optional

_FILENAME_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def iso_timestamp(now: Optional[datetime.datetime] = None) -> str:
    """Return an ISO-8601 timestamp string (second precision)."""
    moment = now or datetime.datetime.now()
    return moment.isoformat(timespec="seconds")


def safe_filename(text: str) -> str:
    """Sanitise a string so it is safe to use as a file name.

    Network data is used to build file names (e.g. report per host), so we
    strip anything outside ``[A-Za-z0-9._-]`` to prevent path traversal or
    OS-specific separator tricks.
    """
    cleaned = _FILENAME_UNSAFE.sub("_", text).strip("._")
    return cleaned[:80] or "netwatch"


def format_latency(ms: Optional[float]) -> str:
    """Pretty-print a latency value in milliseconds."""
    if ms is None:
        return "-"
    if ms < 1:
        return "<1 ms"
    return f"{ms:.1f} ms"


def format_duration(seconds: Optional[float]) -> str:
    """Format a number of seconds as ``Xd Yh Zm`` style duration."""
    if seconds is None:
        return "-"
    seconds = int(max(seconds, 0))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def format_bytes(value: Optional[int]) -> str:
    """Format a byte count in a human friendly unit."""
    if value is None:
        return "-"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"
