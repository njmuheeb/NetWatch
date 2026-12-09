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

_NUMBER = r"[0-9]+(?:\.[0-9]+)?"
_RE_ECHO_REPLY = re.compile(
    r"^(?:reply from .+:\s+(?:bytes=[0-9]+\b|time[=<])|"
    r"[0-9]+\s+bytes from .+:\s+(?:icmp_)?seq=[0-9]+\b)",
    re.IGNORECASE,
)
_RE_TIME = re.compile(rf"\btime[=<]({_NUMBER})\s*ms\b", re.IGNORECASE)
_RE_UNREACHABLE = re.compile(
    r"^(?:reply from|from) .+(?:destination (?:host|net|network|port|protocol) unreachable"
    r"|ttl expired in transit)\.?$",
    re.IGNORECASE,
)

# Linux:  "4 packets transmitted, 4 received, 0% packet loss"
_RE_LINUX_STATS = re.compile(
    r"([0-9]+)\s+packets? transmitted,\s*([0-9]+)\s+(?:packets?\s+)?received,"
    rf"(?:\s*\+[0-9]+\s+(?:errors?|duplicates?),)*\s*({_NUMBER})%\s+packet loss"
)
# Linux RTT summary: "rtt min/avg/max/mdev = 1.2/1.4/1.9/0.2 ms"
_RE_LINUX_RTT = re.compile(rf"rtt\s+min/avg/max/mdev\s*=\s*({_NUMBER})/({_NUMBER})/({_NUMBER})/({_NUMBER})")

# Windows: "Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),"
_RE_WIN_STATS = re.compile(
    rf"Sent\s*=\s*([0-9]+),\s*Received\s*=\s*([0-9]+),\s*Lost\s*=\s*([0-9]+)\s*\(({_NUMBER})%\s+loss\)"
)
# Windows RTT summary: "Minimum = 0ms, Maximum = 1ms, Average = 0ms"
_RE_WIN_RTT = re.compile(
    rf"Minimum\s*=\s*({_NUMBER})ms,\s*Maximum\s*=\s*({_NUMBER})ms,\s*Average\s*=\s*({_NUMBER})ms"
)

# Only match explicit tool failures, not ICMP errors reported by a router.
_RE_LOCAL_FAILURE = re.compile(
    r"^[ \t]*(?:(?:ping:[ \t]*)?(?:(?:local )?general failure\b|transmit failed\b|"
    r"(?:sendmsg|sendto|socket|connect|local error):)|"
    r"ping:[ \t]*.*(?:operation not permitted|permission denied|network is unreachable))",
    re.IGNORECASE | re.MULTILINE,
)
_RE_LOOKUP_FAILURE = re.compile(
    r"^[ \t]*(?:ping request could not find host\b|ping:[ \t]*(?:unknown host\b|bad address\b|"
    r"cannot resolve\b|.*(?:name or service not known|temporary failure in name resolution)))",
    re.IGNORECASE | re.MULTILINE,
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


def _ping_output_error(output: str) -> str:
    if _RE_LOCAL_FAILURE.search(output):
        return "ping tool reported a local transmit or setup failure"
    if _RE_LOOKUP_FAILURE.search(output):
        return "ping tool could not resolve the target hostname"
    return ""


def parse_ping_output(output: str, platform_hint: Optional[str] = None) -> Optional[ParsedPing]:
    """Parse raw ``ping`` output into a :class:`ParsedPing`.

    Works for English Windows and Linux ping output. Returns None if no
    trustworthy measurement can be extracted.
    """
    if not output or _ping_output_error(output):
        return None
    windows = platform_hint == "win" or (platform_hint is None and _WINDOWS)

    replies = unreachable = timeouts = 0
    latencies: List[float] = []
    for line in output.splitlines():
        line = line.strip()
        if _RE_ECHO_REPLY.match(line):
            replies += 1
            time_match = _RE_TIME.search(line)
            if time_match:
                elapsed = float(time_match.group(1))
                if 0.0 <= elapsed <= 60000.0:
                    latencies.append(elapsed)
        elif _RE_UNREACHABLE.match(line):
            unreachable += 1
        elif line.lower() in ("request timed out", "request timed out."):
            timeouts += 1

    stats_match = _RE_WIN_STATS.search(output) if windows else _RE_LINUX_STATS.search(output)
    if stats_match:
        try:
            sent, received = int(stats_match.group(1)), int(stats_match.group(2))
            if windows and int(stats_match.group(3)) != sent - received:
                return None
        except ValueError:
            return None
        loss_pct = float(stats_match.group(4 if windows else 3))
        if sent <= 0 or received > sent or not 0 <= loss_pct <= 100:
            return None
        # Windows can count an ICMP unreachable message as a reply. When it
        # does, use the echo replies actually shown instead of its total.
        if windows and unreachable and received > replies:
            received = replies
            loss_pct = round(100 * (sent - received) / sent, 1)
    else:
        sent, received = replies + unreachable + timeouts, replies
        if not sent:
            return None
        loss_pct = round(100 * (sent - received) / sent, 1)

    min_ms = avg_ms = max_ms = None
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
        return _errored(target, reason)
    target = target.strip()
    count = count or 4
    count = max(1, min(count, 20))
    timeout_ms = timeout_ms or 2000

    runner = executor or _default_executor

    try:
        completed = runner(_build_command(target, count, timeout_ms))
    except FileNotFoundError:
        return _errored(target, "ping tool not found on this system")
    except PermissionError:
        return _errored(target, "permission denied running ping (needs OS access to ICMP)")
    except subprocess.TimeoutExpired:
        return _errored(target, "ping process timed out before completion (no reliable result)")
    except Exception as exc:
        return _errored(target, f"could not run ping ({type(exc).__name__})")

    returncode = getattr(completed, "returncode", None)
    if not isinstance(returncode, int) or isinstance(returncode, bool):
        return _errored(target, "ping did not provide a process exit status")
    stdout = getattr(completed, "stdout", "") or ""
    stderr = getattr(completed, "stderr", "") or ""
    if not isinstance(stdout, str) or not isinstance(stderr, str):
        return _errored(target, "ping did not produce readable text output")
    output_error = _ping_output_error(f"{stdout}\n{stderr}")
    if output_error:
        return _errored(target, output_error)
    # iputils uses 1 for a nonreply and 2 for errors. Only standard exit codes
    # can carry measurements, and even then the output must validate them.
    if returncode not in (0, 1):
        return _errored(target, f"ping tool failed (exit code {returncode})")
    parsed = parse_ping_output(stdout, platform_hint="win" if _WINDOWS else "posix")
    if parsed is None:
        return _errored(target, "ping output did not contain a usable ICMP measurement")

    # 100% loss (or no replies at all) -> OFFLINE.
    if parsed.received <= 0:
        return PingResult(
            target=target, sent=parsed.sent, received=0, packet_loss_pct=100.0,
            status=RESULT_OFFLINE, error="no reply received (host down, ICMP blocked, or unreachable)",
        )

    loss_pct = parsed.loss_pct or round(100 * (parsed.sent - parsed.received) / parsed.sent, 1)
    return PingResult(
        target=target, sent=parsed.sent, received=parsed.received,
        packet_loss_pct=loss_pct,
        min_ms=parsed.min_ms, avg_ms=parsed.avg_ms, max_ms=parsed.max_ms,
        latencies_ms=parsed.latencies_ms,
        status=RESULT_WARNING if parsed.received < parsed.sent or loss_pct > 0.0 else RESULT_ONLINE,
    )


def _errored(target: str, message: str) -> PingResult:
    return PingResult(
        target=target, sent=0, received=0, packet_loss_pct=None,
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
