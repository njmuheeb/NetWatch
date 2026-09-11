"""Persistent store for the list of authorized monitored devices.

Devices live in ``data/devices.json``. Writes are atomic (temp file +
rename) so a crash cannot corrupt the list. The store is validated on
every mutation:

* device names must be non-empty and unique,
* targets must be valid IPv4 addresses or hostnames,
* descriptions are length-limited,
* only known device types are allowed.

This file is considered *configuration of the monitoring application*, so
importing validation helpers here is intentional.
"""

from __future__ import annotations

import logging
import threading
from typing import List, Optional

from ..models.device import DEVICE_TYPES, Device
from ..network.validators import classify_target
from ..utils.json_io import atomic_write_json, read_json_optional

logger = logging.getLogger("netwatch.monitoring.store")

MAX_DESCRIPTION = 300


class DeviceStoreError(ValueError):
    """Raised when an invalid device is added or updated."""


class DeviceStore:
    """Thread-safe CRUD container backed by a JSON file."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._devices: List[Device] = []
        self._loaded = False

    # -- loading / persistence ------------------------------------------------
    @classmethod
    def load(cls, path: str) -> "DeviceStore":
        store = cls(path)
        store.reload()
        return store

    def reload(self) -> None:
        """(Re)load devices from disk. Missing/corrupt files yield an empty list."""
        with self._lock:
            raw = read_json_optional(self.path, default=None)
            devices: List[Device] = []
            if isinstance(raw, list):
                for item in raw:
                    if not isinstance(item, dict):
                        continue
                    try:
                        device = Device.from_dict(item)
                    except (TypeError, ValueError) as exc:
                        logger.warning("Skipping invalid device record: %s", exc)
                        continue
                    if device.ip:
                        devices.append(device)
            self._devices = devices
            self._loaded = True

    def save(self) -> bool:
        """Persist the current device list to disk (atomic)."""
        with self._lock:
            return atomic_write_json(self.path, [device.to_dict() for device in self._devices])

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
        name = device.name.strip()
        if not name:
            raise DeviceStoreError("device name cannot be empty")
        if len(name) > 64:
            raise DeviceStoreError("device name must be 64 characters or fewer")
        if classify_target(device.ip) == "invalid":
            raise DeviceStoreError(
                f"invalid target {device.ip!r}: must be a valid IPv4 address or hostname"
            )
        if device.device_type not in DEVICE_TYPES:
            raise DeviceStoreError(
                f"unknown device type {device.device_type!r} (choose from {', '.join(DEVICE_TYPES)})"
            )
        if len(device.description) > MAX_DESCRIPTION:
            raise DeviceStoreError(f"description must be {MAX_DESCRIPTION} characters or fewer")

        lower_name = name.lower()
        lower_ip = device.ip.strip().lower()
        for existing in self._devices:
            if exclude_id and existing.id == exclude_id:
                continue
            if existing.name.lower() == lower_name:
                raise DeviceStoreError(f"a device named {name!r} already exists")
            if existing.ip.strip().lower() == lower_ip:
                raise DeviceStoreError(f"a device with target {device.ip!r} already exists")

    def add(self, device: Device) -> Device:
        """Add a validated device and persist. Returns the stored device."""
        with self._lock:
            self._validate(device)
            self._devices.append(device)
            self.save()
            logger.info("Device added: %s (%s)", device.name, device.ip)
            return device

    def update(self, device_id: str, **changes) -> Optional[Device]:
        """Apply validated field changes to an existing device and persist."""
        with self._lock:
            device = self.get(device_id)
            if device is None:
                return None
            allowed = {"name", "ip", "description", "device_type", "enabled"}
            for key, value in changes.items():
                if key in allowed:
                    setattr(device, key, value)
            try:
                self._validate(device, exclude_id=device_id)
            except DeviceStoreError:
                # roll back the optimistic writes
                self.reload()
                raise
            device.name = device.name.strip()
            device.ip = device.ip.strip()
            self.save()
            logger.info("Device updated: %s (%s)", device.name, device.ip)
            return device

    def remove(self, device_id: str) -> bool:
        """Remove a device and persist. Returns True when removed."""
        with self._lock:
            before = len(self._devices)
            self._devices = [device for device in self._devices if device.id != device_id]
            if len(self._devices) == before:
                return False
            self.save()
            return True
