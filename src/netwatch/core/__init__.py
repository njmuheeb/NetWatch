"""Core package: logging and activity-record plumbing."""

from .activity import ActivityLog, configure, get_recent_events, setup_logging

__all__ = ["ActivityLog", "setup_logging", "configure", "get_recent_events"]
