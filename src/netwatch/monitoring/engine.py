"""The periodic monitoring engine.

Every cycle, each enabled device is pinged (with a small, configurable
number of echo requests) and its metrics are updated. Checks run in a
bounded thread pool so a slow device does not delay the others. Results are
persisted to disk periodically and recorded in the activity log.

The engine never discovers targets by itself: it only probes devices that
are present in the user-managed :class:`DeviceStore`.
"""

from __future__ import annotations

import datetime
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, List, Optional

from ..core.activity import ActivityLog
from ..models.device import Device
from ..models.results import RESULT_ERROR, PingResult
from ..network.ping import ping
from .store import DeviceStore

logger = logging.getLogger("netwatch.monitoring.engine")


def _iso_now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def apply_ping_result(
    device: Device,
    result: PingResult,
    latency_warn_ms: float = 150.0,
    loss_warn_pct: float = 20.0,
    activity: Optional[ActivityLog] = None,
) -> None:
    """Apply one measured result or record a probe error separately."""
    now = _iso_now()
    if result.status == RESULT_ERROR:
        detail = result.error or "Probe could not be completed"
        device.record_probe_error(detail=detail, timestamp=now)
    else:
        device.record_probe(
            ok=result.ok,
            avg_latency_ms=result.avg_ms,
            packet_loss_pct=result.packet_loss_pct if result.ok else 100.0,
            timestamp=now,
        )
        device.apply_status(device.derive_status(latency_warn_ms, loss_warn_pct))
        detail = "" if result.ok else result.error
    if activity is not None:
        try:
            activity.record(
                device=device.name,
                operation="ping",
                result=device.last_status.upper(),
                error=detail,
            )
        except Exception:  # Activity logging must not invalidate a completed result.
            logger.exception("Could not record ping activity for %s", device.name)


def probe_device(
    device: Device,
    ping_count: int,
    latency_warn_ms: float,
    loss_warn_pct: float,
    activity: Optional[ActivityLog] = None,
    executor=None,
) -> PingResult:
    """Run one probe of ``device`` and update its metrics/status.

    Returns the raw ping result. Execution errors reported by ping are
    recorded separately from measured results.
    """
    result = ping(device.ip, count=ping_count, executor=executor)
    apply_ping_result(device, result, latency_warn_ms, loss_warn_pct, activity=activity)
    return result


def diagnose_target(
    target: str,
    *,
    ping_count: int = 3,
    activity: Optional[ActivityLog] = None,
    label: str = "target",
    executor=None,
) -> PingResult:
    """One-shot probe of an arbitrary validated target (used by quick tests)."""
    device = Device(name=label, ip=target)
    return probe_device(device, ping_count, 1e9, 1e9, activity=activity, executor=executor)


class MonitorEngine:
    """Runs periodic monitoring cycles over the enabled devices."""

    def __init__(
        self,
        store: DeviceStore,
        *,
        interval_sec: int = 30,
        ping_count: int = 3,
        max_workers: int = 5,
        latency_warn_ms: float = 150,
        loss_warn_pct: float = 20.0,
        activity: Optional[ActivityLog] = None,
    ) -> None:
        self.store = store
        self.interval_sec = max(1, interval_sec)
        self.ping_count = max(1, min(ping_count, 10))
        self.max_workers = max(1, max_workers)
        self.latency_warn_ms = latency_warn_ms
        self.loss_warn_pct = loss_warn_pct
        self.activity = activity
        self._stop_event = threading.Event()
        self.cycles_completed = 0
        self.last_cycle_results: List[PingResult] = []

    def _probe(self, device: Device) -> PingResult:
        return ping(device.ip, count=self.ping_count)

    def run_one_cycle(self) -> List[PingResult]:
        """Probe every enabled device once and return the results."""
        self.cycles_completed += 1  # a cycle is a cycle, even with 0 devices
        devices = self.store.enabled()
        if not devices:
            self.last_cycle_results = []
            return []
        results: List[PingResult] = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {pool.submit(self._probe, device): device for device in devices}
            for future in futures:
                device = futures[future]
                try:
                    result = future.result()
                except Exception as exc:  # A worker failure is not a measured result.
                    logger.exception("Unexpected failure probing %s", device.ip)
                    result = PingResult(
                        target=device.ip,
                        status=RESULT_ERROR,
                        error=str(exc) or type(exc).__name__,
                    )
                apply_ping_result(
                    device, result, self.latency_warn_ms, self.loss_warn_pct, activity=self.activity
                )
                results.append(result)
        self.last_cycle_results = results
        return results

    def run(
        self,
        cycles: Optional[int] = None,
        on_cycle: Optional[Callable[[int, List[PingResult]], None]] = None,
    ) -> int:
        """Run monitoring until ``cycles`` complete or until stopped via
        ``stop()`` (e.g. from a Ctrl+C handler). Returns cycles completed.

        ``on_cycle`` is invoked after each cycle with the cycle number and
        the raw ping results so a UI can render live status.
        """
        self._stop_event.clear()
        self.cycles_completed = 0
        completed = 0
        while not self._stop_event.is_set():
            if cycles is not None and completed >= cycles:
                break
            results = self.run_one_cycle()
            completed = self.cycles_completed
            if on_cycle is not None:
                try:
                    on_cycle(completed, results)
                except Exception:  # UI callbacks must not kill the monitor
                    logger.exception("on_cycle callback failed")
            self.store.save()  # persist metrics after every cycle (atomic write)
            if cycles is not None and completed >= cycles:
                break
            if self._stop_event.wait(self.interval_sec):
                break
        return completed

    def stop(self) -> None:
        """Ask the engine to stop after the current probe cycle."""
        self._stop_event.set()
