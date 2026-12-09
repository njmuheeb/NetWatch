"""Persistent store for the list of authorized monitored devices.

Devices live in ``data/devices.json``. Writes are atomic (temp file +
rename). Devices are validated on load and on edits:

* device names must be non-empty and unique,
* targets must be valid IPv4 addresses or hostnames,
* descriptions are length-limited,
* only known device types are allowed.

If any data could not be loaded, valid devices remain visible but saves
are refused until the file is repaired and reloaded.

This file is considered *configuration of the monitoring application*, so
importing validation helpers here is intentional.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from typing import Any, List, Optional

from ..models.device import DEVICE_TYPES, Device
from ..models.results import STATE_OFFLINE, STATE_ONLINE, STATE_PROBE_ERROR, STATE_UNKNOWN, STATE_WARNING
from ..network.validators import classify_target
from ..utils.json_io import atomic_write_json

logger = logging.getLogger("netwatch.monitoring.store")

MAX_DESCRIPTION = 300
_DEVICE_STATES = (STATE_UNKNOWN, STATE_ONLINE, STATE_OFFLINE, STATE_WARNING, STATE_PROBE_ERROR)


class DeviceStoreError(ValueError):
    """Raised when a device fails validation or the store cannot be saved."""


def _is_measurement(value: Any) -> bool:
    return type(value) in (int, float) and 0 <= value and math.isfinite(value)


def _device_from_record(record: Any) -> Device:
    """Check raw persisted values before Device.from_dict can coerce them."""
    if not isinstance(record, dict):
        raise DeviceStoreError("device record must be an object")
    for key in ("id", "name", "ip", "description", "device_type"):
        if key in record and not isinstance(record[key], str):
            raise DeviceStoreError(f"device {key} must be text")
    if "id" in record and not record["id"].strip():
        raise DeviceStoreError("device id cannot be empty")
    if not isinstance(record.get("enabled", True), bool):
        raise DeviceStoreError("device enabled flag must be a boolean")

    metrics = record.get("metrics", {})
    if not isinstance(metrics, dict):
        raise DeviceStoreError("device metrics must be an object")
    for key in ("total_checks", "success_checks", "failed_checks", "consecutive_failures", "history_size"):
        value = metrics.get(key, 0)
        if type(value) is not int or value < 0:
            raise DeviceStoreError(f"device metric {key} must be a nonnegative integer")
    for key in ("last_latency_ms", "avg_latency_ms", "last_packet_loss_pct", "uptime_pct"):
        value = metrics.get(key)
        if value is None:
            continue
        if not _is_measurement(value) or (key.endswith("_pct") and value > 100):
            raise DeviceStoreError(f"invalid device metric {key}")
    for key in ("last_success", "last_failure", "last_check", "last_probe_error", "last_probe_error_at"):
        value = metrics.get(key)
        if value is not None and not isinstance(value, str):
            raise DeviceStoreError(f"device metric {key} must be text or null")

    history = metrics.get("history", [])
    if not isinstance(history, list):
        raise DeviceStoreError("device history must be a list")
    for probe in history:
        if (
            not isinstance(probe, dict)
            or not isinstance(probe.get("timestamp"), str)
            or not isinstance(probe.get("ok"), bool)
            or (probe.get("latency_ms") is not None and not _is_measurement(probe["latency_ms"]))
        ):
            raise DeviceStoreError("invalid device history record")
    return Device.from_dict(record)


def _read_store(path: str) -> Optional[bytes]:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        if os.path.lexists(path):
            raise  # A dangling link is not a missing inventory.
        return None


def _revision(contents: Optional[bytes]) -> Optional[bytes]:
    return sha256(contents).digest() if contents is not None else None


@contextmanager
def _writer_lock(path: str):
    # Keep the sidecar in place so every process locks the same file. Closing
    # the handle releases the OS lock, including when a write raises.
    with open(path + ".lock", "a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class DeviceStore:
    """Thread-safe CRUD container backed by a JSON file."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._devices: List[Device] = []
        self.reload()

    # -- loading / persistence ------------------------------------------------
    @classmethod
    def load(cls, path: str) -> "DeviceStore":
        return cls(path)

    def reload(self) -> None:
        """Load valid devices; a missing file is writable, a damaged file is not."""
        with self._lock:
            self._devices = []
            self._write_blocked = True
            self._revision: Optional[bytes] = None
            try:
                contents = _read_store(self.path)
                if contents is None:
                    self._write_blocked = False
                    return
                self._revision = _revision(contents)
                raw = json.loads(contents.decode("utf-8"))
            except (OSError, ValueError, RecursionError):
                raw = None
            if not isinstance(raw, list):
                logger.warning("Device store is unreadable or invalid; leaving it unchanged")
                return

            for record in raw:
                try:
                    device = _device_from_record(record)
                    self._validate(device)
                except (TypeError, ValueError, OverflowError):
                    continue
                device.ip = device.ip.strip()
                self._devices.append(device)
            skipped = len(raw) - len(self._devices)
            if skipped:
                logger.warning("Skipped %d invalid device record(s); leaving the store unchanged", skipped)
            else:
                self._write_blocked = False

    def _persist(self, devices: List[Device]) -> None:
        if self._write_blocked:
            raise DeviceStoreError("Device store is read-only until repaired and reloaded")
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with _writer_lock(self.path):
                if _revision(_read_store(self.path)) != self._revision:
                    raise DeviceStoreError("Device store changed on disk; reload it before saving")
                if not atomic_write_json(self.path, [device.to_dict() for device in devices]):
                    raise DeviceStoreError("Could not write device store")
                self._revision = _revision(_read_store(self.path))
        except DeviceStoreError:
            raise
        except (OSError, TypeError, ValueError) as exc:
            raise DeviceStoreError("Could not write device store; check permissions or another writer") from exc

    def save(self) -> bool:
        """Persist atomically. Return True on success or raise DeviceStoreError."""
        with self._lock:
            self._persist(self._devices)
            return True

    # -- queries ----------------------------------------------------------------
    def all(self) -> List[Device]:
        with self._lock:
            return list(self._devices)

    def enabled(self) -> List[Device]:
        with self._lock:
            return [device for device in self._devices if device.enabled]

    def count(self) -> int:
        with self._lock:
            return len(self._devices)

    def get(self, device_id: str) -> Optional[Device]:
        with self._lock:
            for device in self._devices:
                if device.id == device_id:
                    return device
            return None

    # -- mutations ---------------------------------------------------------------
    def _validate(self, device: Device, exclude_id: Optional[str] = None) -> None:
        if not isinstance(device.id, str) or not device.id.strip():
            raise DeviceStoreError("device id cannot be empty")
        if not isinstance(device.name, str):
            raise DeviceStoreError("device name must be text")
        name = device.name.strip()
        if not name:
            raise DeviceStoreError("device name cannot be empty")
        if len(name) > 64:
            raise DeviceStoreError("device name must be 64 characters or fewer")
        target = device.ip.strip() if isinstance(device.ip, str) else ""
        if classify_target(target) == "invalid":
            raise DeviceStoreError(
                f"invalid target {device.ip!r}: must be a valid IPv4 address or hostname"
            )
        if device.device_type not in DEVICE_TYPES:
            raise DeviceStoreError(
                f"unknown device type {device.device_type!r} (choose from {', '.join(DEVICE_TYPES)})"
            )
        if not isinstance(device.enabled, bool):
            raise DeviceStoreError("device enabled flag must be a boolean")
        if device.last_status not in _DEVICE_STATES:
            raise DeviceStoreError("unknown device status")
        if not isinstance(device.description, str):
            raise DeviceStoreError("device description must be text")
        if len(device.description) > MAX_DESCRIPTION:
            raise DeviceStoreError(f"description must be {MAX_DESCRIPTION} characters or fewer")

        lower_name = name.lower()
        lower_ip = target.lower()
        for existing in self._devices:
            if existing.id == exclude_id:
                continue
            if existing.id == device.id:
                raise DeviceStoreError("a device with this id already exists")
            if existing.name.strip().lower() == lower_name:
                raise DeviceStoreError(f"a device named {name!r} already exists")
            if existing.ip.strip().lower() == lower_ip:
                raise DeviceStoreError(f"a device with target {device.ip!r} already exists")

    def add(self, device: Device) -> Device:
        """Add a validated device and persist. Returns the stored device."""
        with self._lock:
            self._validate(device)
            devices = self._devices + [device]
            self._persist(devices)
            self._devices = devices
            logger.info("Device added: %s (%s)", device.name, device.ip)
            return device

    def update(self, device_id: str, **changes) -> Optional[Device]:
        """Apply validated field changes to an existing device and persist."""
        with self._lock:
            device = self.get(device_id)
            if device is None:
                return None
            allowed = {"name", "ip", "description", "device_type", "enabled"}
            updated = replace(device, **{key: value for key, value in changes.items() if key in allowed})
            self._validate(updated, exclude_id=device_id)
            updated.name = updated.name.strip()
            updated.ip = updated.ip.strip()
            self._persist([updated if existing is device else existing for existing in self._devices])
            for key in allowed:
                setattr(device, key, getattr(updated, key))
            logger.info("Device updated: %s (%s)", device.name, device.ip)
            return device

    def remove(self, device_id: str) -> bool:
        """Remove a device and persist. Returns True when removed."""
        with self._lock:
            remaining = [device for device in self._devices if device.id != device_id]
            if len(remaining) == len(self._devices):
                return False
            self._persist(remaining)
            self._devices = remaining
            return True
