"""Console helpers: colors, status rendering and safe input prompts.

ANSI colors are enabled on modern terminals (and activated on Windows via
``SetConsoleMode``). Input is read with plain ``input()`` and every
validator lives in the caller - so any value that must be safe for network
operations is validated against the shared :mod:`netwatch.network.validators`.
"""

from __future__ import annotations

import sys
from typing import Callable, Optional

if sys.platform.startswith("win"):
    import ctypes

    def _enable_windows_ansi() -> None:
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except (AttributeError, OSError):
            pass

else:

    def _enable_windows_ansi() -> None:
        pass


_enable_windows_ansi()

# Global colour toggle (set_colors(False) disables ANSI output).
_COLORS = True


# ANSI codes.
RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
_RED = "\x1b[31m"
_GREEN = "\x1b[32m"
_YELLOW = "\x1b[33m"
_BLUE = "\x1b[34m"
_MAGENTA = "\x1b[35m"
_CYAN = "\x1b[36m"
_WHITE = "\x1b[37m"

_STATUS_COLORS = {
    "ONLINE": _GREEN,
    "OPEN": _GREEN,
    "OFFLINE": _RED,
    "CLOSED": _RED,
    "ERROR": _RED,
    "PROBE_ERROR": _YELLOW,
    "FAIL": _RED,
    "WARNING": _YELLOW,
    "TIMEOUT": _YELLOW,
    "UNKNOWN": DIM,
    "CRITICAL": _RED,
    "INFO": _CYAN,
}

_STATUS_ICONS = {
    "ONLINE": "\u25cf",
    "OPEN": "\u25cf",
    "OFFLINE": "\u25cf",
    "CLOSED": "\u25cf",
    "ERROR": "\u26a0",
    "PROBE_ERROR": "\u26a0",
    "WARNING": "\u26a0",
    "TIMEOUT": "\u26a0",
    "UNKNOWN": "\u25cb",
    "CRITICAL": "\u26a0",
    "INFO": "\u2139",
}

_ASCII_ICONS = {
    "ONLINE": "OK",
    "OPEN": "OK",
    "OFFLINE": "XX",
    "CLOSED": "XX",
    "ERROR": "!!",
    "PROBE_ERROR": "!!",
    "WARNING": "!!",
    "TIMEOUT": "!!",
    "UNKNOWN": "??",
    "CRITICAL": "!!",
    "INFO": "..",
}


def _use_unicode() -> bool:
    """True when the active console encoding can display the glyphs we use.

    Windows consoles commonly use cp1252/cp437 which cannot encode the box
    drawing and status glyphs, so we fall back to ASCII there (and whenever
    colours/wide output are not supported).
    """
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        "\u25cf\u2014".encode(encoding)
        return True
    except (LookupError, UnicodeEncodeError):
        return False


_UNICODE_OK = _use_unicode()


def set_colors(enabled: bool) -> None:
    """Enable or disable ANSI colours for the current process."""
    global _COLORS
    _COLORS = enabled


def _icon_for(key: str) -> str:
    if _UNICODE_OK:
        return _STATUS_ICONS.get(key, "\u25cf")
    return _ASCII_ICONS.get(key, "??")


def box_char() -> str:
    """Horizontal line character appropriate for the console encoding."""
    return "\u2500" if _UNICODE_OK else "-"


def style(text, color: Optional[str] = None, bold: bool = False, dim: bool = False) -> str:
    """Wrap ``text`` in ANSI codes (safe to disable by setting colors off)."""
    if not _COLORS:
        return str(text)
    prefix = (RESET if color or bold or dim else "") + (color or "") + (BOLD if bold else "") + (DIM if dim else "")
    return f"{prefix}{text}{RESET if prefix else ''}"


def colored_status(status: str) -> str:
    """Render a status token (e.g. 'ONLINE') with its colour and icon."""
    key = str(status).upper()
    if not _COLORS:
        return key
    icon = _icon_for(key)
    color = _STATUS_COLORS.get(key, _WHITE)
    return style(f"{icon} {key}", color, bold=(key in ("ONLINE", "OFFLINE", "CRITICAL")))


def format_percent(value: Optional[float]) -> str:
    return "N/A" if value is None else f"{value:.1f}%"


def format_latency_ms(value: Optional[float]) -> str:
    return "N/A" if value is None else f"{value:.1f} ms"


def format_probe_error(message: Optional[str], timestamp: Optional[str] = None) -> str:
    detail = "".join(char if char.isprintable() else " " for char in (message or "")).strip()
    detail = detail or "No details available."
    when = "".join(char for char in (timestamp or "") if char.isprintable())
    return f"{when}: {detail}" if when else detail


def status_symbol(status: str) -> str:
    key = str(status).upper()
    if not _COLORS:
        return ""
    return style(_icon_for(key), _STATUS_COLORS.get(key, _WHITE))


def hline(char: Optional[str] = None, width: Optional[int] = None) -> str:
    if char is None:
        char = box_char()
    return char * (width or _terminal_width())


def _terminal_width() -> int:
    try:
        import shutil

        return max(40, min(120, shutil.get_terminal_size().columns))
    except Exception:
        return 80


def ask(
    prompt: str,
    default: Optional[str] = None,
    validator: Optional[Callable[[str], object]] = None,
    hint: str = "",
    required: bool = False,
) -> Optional[str]:
    """Ask the user for input with optional validation.

    * An empty answer returns ``default`` when provided, else None.
    * ``validator`` receives the trimmed string; returning a truthy value
      means valid (the return value is ignored).
    * A required answer without a default is re-prompted if blank.
    * EOF and Ctrl+C propagate to the menu, rather than accepting a default.
    """
    while True:
        suffix = f" [{default}]" if default else ""
        if hint:
            print(style(f"  {hint}", dim=True))
        raw = input(f"{prompt}{suffix}: ").strip()
        if not raw:
            if default is not None:
                return default
            if not required:
                return None
            continue
        if validator is not None:
            try:
                if not validator(raw):
                    print(style("  Invalid input. Please try again.", _YELLOW))
                    continue
            except ValueError as exc:
                print(style(f"  {exc}", _YELLOW))
                continue
        return raw


def ask_yes_no(prompt: str, default: bool = True) -> bool:
    """Ask a yes/no question."""
    text = ask(prompt, default="y" if default else "n")
    return str(text).strip().lower() in ("y", "yes")
