"""The Finding model produced by the troubleshooting engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

# Severity levels (highest first).
SEVERITY_CRITICAL = "CRITICAL"
SEVERITY_WARNING = "WARNING"
SEVERITY_INFO = "INFO"

_SEVERITY_ORDER = {SEVERITY_CRITICAL: 0, SEVERITY_WARNING: 1, SEVERITY_INFO: 2}


@dataclass
class Finding:
    """One rule-based troubleshooting observation with suggestions."""

    title: str
    detail: str = ""
    severity: str = SEVERITY_INFO
    suggestions: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
            "suggestions": list(self.suggestions),
        }
