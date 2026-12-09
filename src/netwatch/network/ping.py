"""Cross-platform ICMP ping implementation.

NetWatch uses the operating system's own ``ping`` tool (invoked with an
argument list, never a shell). This keeps the toolkit free of third-party
raw-socket dependencies and works without administrator privileges on both
Windows and Linux.

Parsing is separated into a pure function (:func:`parse_ping_output`) so the
unit tests can exercise it with realistic Windows and Linux output samples
without needing a real network.

Security notes
--------------
* The target is validated before launching ping (IPv4 or hostname only).
* ``subprocess.run`` is called with a list of arguments and ``shell=False``,
  so the target can never be interpreted as a command.
* Fixed command-line flags only - the user cannot inject ping options.
"""

from __future__ import annotations

import logging
import os
import re
import statistics
import subprocess
import sys
from dataclasses import dataclass
from typing import List, Optional

from ..models.results import RESULT_ERROR, RESULT_OFFLINE, RESULT_ONLINE, RESULT_WARNING, PingResult
from .validators import validate_target

logger = logging.getLogger("netwatch.network.ping")

_WINDOWS = sys.platform.startswith("win")

# Sample a reply line on either platform for latency extraction.
_RE_TIME = re.compile(r"time[=<]([\d.]+)\s*ms", re.IGNORECASE)

# Linux:  "4 packets transmitted, 4 received, 0% packet loss"
_RE_LINUX_STATS = re.compile(
    r"(\d+)\s+packets transmitted,\s*(\d+)\s+(?:packets\s+)?received,\s*([\d.]+)%\s+packet loss"
)
# Linux RTT summary: "rtt min/avg/max/mdev = 1.2/1.4/1.9/0.2 ms"
_RE_LINUX_RTT = re.compile(r"rtt\s+min/avg/max/mdev\s*=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)")

# Windows: "Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),"
_RE_WIN_STATS = re.compile(
    r"Sent\s*=\s*(\d+),\s*Received\s*=\s*(\d+),\s*Lost\s*=\s*(\d+)\s*\(([\d.]+)%\s+loss\)"
)
# Windows RTT summary: "Minimum = 0ms, Maximum = 1ms, Average = 0ms"
_RE_WIN_RTT = re.compile(r"Minimum\s*=\s*([\d.]+)ms,\s*Maximum\s*=\s*([\d.]+)ms,\s*Average\s*=\s*([\d.]+)ms")

# Hard failure markers: when present, the target did NOT answer, even if
# the ping tool's own summary shows replies (e.g. "Destination host
# unreachable" is counted as a received packet by some tools).
_HARD_FAILURES = (
    "destination host unreachable",
    "general failure",
    "transmit failed",
    "could not find host",
    "unknown host",
    "ping request could not find host",
    "no answer",
)


@dataclass
class ParsedPing:
    """Data extracted from raw ping tool output."""

    sent: int
    received: int
    loss_pct: float
    latencies_ms: List[float]
    min_ms: Optional[float]
    avg_ms: Optional[float]
    max_ms: Optional[float]


def parse_ping_output(output: str, platform_hint: Optional[str] = None) -> Optional[ParsedPing]:
    """Parse raw ``ping`` output into a :class:`ParsedPing`.

    Works for both English Windows and Linux ping output. Returns None when
    the output cannot be recognised (e.g. localized ping output).
    """
    if not output:
        return None
    lowered = output.lower()
    windows = platform_hint == "win" or (platform_hint is None and _WINDOWS)

    sent = received = 0
    loss_pct = 0.0
    latencies: List[float] = []
    min_ms = avg_ms = max_ms = None

    stats_match = _RE_WIN_STATS.search(output) if windows else _RE_LINUX_STATS.search(output)
    if stats_match:
        if windows:
            sent, received, _lost, loss_pct = (int(stats_match.group(1)), int(stats_match.group(2)),
                                               int(stats_match.group(3)), float(stats_match.group(4)))
        else:
            sent, received, loss_pct = (int(stats_match.group(1)), int(stats_match.group(2)),
                                        float(stats_match.group(3)))
    else:
        # Fall back to scanning individual reply lines.
        sent = len(re.findall(r"(?:reply from|bytes from|icmp_seq=)", lowered, re.IGNORECASE)) + len(
            re.findall(r"request timed out", lowered)
        )
        received = len(re.findall(r"(?:reply from .*time=)", lowered))

    # Collect per-reply latencies.
    for match in _RE_TIME.finditer(output):
        try:
            latencies.append(float(match.group(1)))
        except ValueError:
            continue
    latencies = [value for value in latencies if 0.0 <= value <= 60000.0]

    # RTT summary lines are more reliable than individual replies.
    rtt_match = _RE_WIN_RTT.search(output) if windows else _RE_LINUX_RTT.search(output)
    if rtt_match:
        # Windows summary order: Minimum, Maximum, Average.
        # Linux summary order: min, avg, max (mdev is ignored).
        if windows:
            min_ms = float(rtt_match.group(1))
            max_ms = float(rtt_match.group(2))
            avg_ms = float(rtt_match.group(3))
        else:
            min_ms = float(rtt_match.group(1))
            avg_ms = float(rtt_match.group(2))
            max_ms = float(rtt_match.group(3))

    if min_ms is None and latencies:
        min_ms = min(latencies)
        max_ms = max(latencies)

    if avg_ms is None and latencies:
        avg_ms = statistics.mean(latencies)

    if sent <= 0 and latencies:
        sent = received = len(latencies)

    # A target is only forced OFFLINE when the output proves it never
    # answered: a hard failure marker (e.g. destination host unreachable)
    # OR a 100% time-out with zero successful replies. Partial packet loss
    # must keep its real received count.
    hard_fail = any(marker in lowered for marker in _HARD_FAILURES)
    replies_with_time = len(re.findall(r"(?:reply from .*time=|bytes from .*time=)", lowered))
    if hard_fail or ("request timed out" in lowered and replies_with_time == 0):
        received = 0

    return ParsedPing(
        sent=sent,
        received=received,
        loss_pct=loss_pct,
        latencies_ms=latencies,
        min_ms=min_ms,
        avg_ms=avg_ms,
        max_ms=max_ms,
    )


def _build_command(target: str, count: int, timeout_ms: int) -> List[str]:
    """Build the ping command for the current platform (argument list only)."""
    if _WINDOWS:
        return ["ping", "-n", str(count), "-w", str(timeout_ms), target]
    timeout_sec = max(1, round(timeout_ms / 1000))
    return ["ping", "-n", "-c", str(count), "-W", str(timeout_sec), target]


def ping(
    target: str,
    count: Optional[int] = None,
    timeout_ms: Optional[int] = None,
    executor=None,
) -> PingResult:
    """Ping ``target`` and return a :class:`PingResult`.

    Invalid targets return an error without launching a process. ``executor``
    lets tests supply a fake runner instead of ``subprocess.run``.
    """
    valid, reason = validate_target(target)
    if not valid:
        return PingResult(target=target, status=RESULT_ERROR, error=reason)
    target = target.strip()
    count = count or 4
    count = max(1, min(count, 20))
    timeout_ms = timeout_ms or 2000

    runner = executor or _default_executor

    try:
        completed = runner(_build_command(target, count, timeout_ms))
    except FileNotFoundError:
        return _errored(target, count, "ping tool not found on this system")
    except PermissionError:
        return _errored(target, count, "permission denied running ping (needs OS access to ICMP)")
    except subprocess.TimeoutExpired:
        return PingResult(
            target=target, sent=count, received=0, packet_loss_pct=100.0,
            status=RESULT_OFFLINE, error="ping timed out before completion",
        )

    if completed is None or completed.returncode is None:
        return _errored(target, count, "ping produced no usable result")

    parsed = parse_ping_output(completed.stdout or "", platform_hint="win" if _WINDOWS else "posix")

    if parsed is None:
        # Could not parse output (e.g. localized OS). Fall back to exit code.
        status = RESULT_ONLINE if completed.returncode == 0 else RESULT_OFFLINE
        return PingResult(
            target=target, sent=count,
            received=count if completed.returncode == 0 else 0,
            packet_loss_pct=0.0 if completed.returncode == 0 else 100.0,
            status=status,
            error="" if completed.returncode == 0 else "no reply received (unparsed output)",
        )

    # Reduce the loss % when the tool's numbers disagree with reality.
    loss_pct = max(0.0, min(100.0, parsed.loss_pct))

    # 100% loss (or no replies at all) -> OFFLINE.
    if parsed.received <= 0:
        return PingResult(
            target=target, sent=parsed.sent or count, received=0, packet_loss_pct=100.0,
            status=RESULT_OFFLINE, error="no reply received (host down, ICMP blocked, or unreachable)",
        )

    # Partial loss -> WARNING.
    if parsed.received < (parsed.sent or count) or loss_pct > 0.0:
        loss_display = loss_pct if loss_pct > 0 else round((1 - parsed.received / (parsed.sent or count)) * 100, 1)
        return PingResult(
            target=target, sent=parsed.sent, received=parsed.received,
            packet_loss_pct=loss_display,
            min_ms=parsed.min_ms, avg_ms=parsed.avg_ms, max_ms=parsed.max_ms,
            latencies_ms=parsed.latencies_ms,
            status=RESULT_WARNING, error="",
        )

    # All replies received -> ONLINE.
    return PingResult(
        target=target, sent=parsed.sent, received=parsed.received,
        packet_loss_pct=loss_pct,
        min_ms=parsed.min_ms, avg_ms=parsed.avg_ms, max_ms=parsed.max_ms,
        latencies_ms=parsed.latencies_ms,
        status=RESULT_ONLINE, error="",
    )


def _errored(target: str, count: int, message: str) -> PingResult:
    return PingResult(
        target=target, sent=count, received=0, packet_loss_pct=100.0,
        status=RESULT_ERROR, error=message,
    )


def _default_executor(command: List[str]) -> "subprocess.CompletedProcess":
    """Default subprocess runner (argument list, shell disabled)."""
    env = dict(os.environ)
    if not _WINDOWS:
        # Force English output so the parser is deterministic on Linux.
        env["LC_ALL"] = "C"
        env["LANG"] = "C"
    creationflags = subprocess.CREATE_NO_WINDOW if _WINDOWS else 0
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=60,
        shell=False,
        env=env,
        creationflags=creationflags,
        check=False,
    )
