"""Unit tests for device persistence and the monitoring engine.

Network operations are mocked: ``netwatch.monitoring.engine.ping`` is
replaced with fast fakes so the tests never touch a real network.
"""

import json
from unittest.mock import Mock

import pytest

import netwatch.monitoring.engine as engine
from netwatch.core.activity import ActivityLog
from netwatch.models import (
    RESULT_ERROR,
    RESULT_OFFLINE,
    RESULT_ONLINE,
    STATE_OFFLINE,
    STATE_ONLINE,
    STATE_PROBE_ERROR,
    STATE_UNKNOWN,
    STATE_WARNING,
    Device,
    PingResult,
)
from netwatch.monitoring.engine import MonitorEngine, apply_ping_result, probe_device
from netwatch.monitoring.store import DeviceStore, DeviceStoreError
from netwatch.monitoring.summary import compute_summary, counts_by_state


def _make_device(name="Router1", ip="192.168.1.1", device_type="Router"):
    return Device(name=name, ip=ip, device_type=device_type)


def _online_ping(avg=10.0, loss=0.0):
    return PingResult(
        target="any", sent=3, received=3, packet_loss_pct=loss,
        min_ms=5.0, avg_ms=avg, max_ms=15.0, latencies_ms=[5.0, 10.0, 15.0],
        status=RESULT_ONLINE,
    )


class TestDeviceMetrics:
    def test_no_samples_have_no_uptime_or_loss(self):
        device = _make_device()
        raw_error = PingResult(target=device.ip, status=RESULT_ERROR)
        assert device.uptime_pct is None
        assert device.last_packet_loss_pct is None
        assert device.avg_latency_ms is None
        assert raw_error.packet_loss_pct is None
        assert raw_error.packet_loss_pct_display == "N/A"
        assert _online_ping().packet_loss_pct_display == "0.0%"

    def test_uptime_percentage(self):
        device = _make_device()
        device.record_probe(ok=True, avg_latency_ms=10.0, packet_loss_pct=0.0, timestamp="t1")
        device.record_probe(ok=True, avg_latency_ms=12.0, packet_loss_pct=0.0, timestamp="t2")
        device.record_probe(ok=False, avg_latency_ms=None, packet_loss_pct=100.0, timestamp="t3")
        assert device.uptime_pct == pytest.approx(66.67, abs=0.1)
        assert device.success_checks == 2
        assert device.failed_checks == 1
        assert device.consecutive_failures == 1
        assert device.last_failure == "t3"
        assert device.last_success == "t2"

    def test_derive_status_transitions(self):
        device = _make_device()
        device.record_probe(ok=True, avg_latency_ms=5.0, packet_loss_pct=0.0, timestamp="t1")
        assert device.derive_status(150, 20) == STATE_ONLINE

        device.record_probe(ok=True, avg_latency_ms=200.0, packet_loss_pct=0.0, timestamp="t2")
        assert device.derive_status(150, 20) == STATE_WARNING

        device.record_probe(ok=True, avg_latency_ms=3.0, packet_loss_pct=50.0, timestamp="t3")
        assert device.derive_status(150, 20) == STATE_WARNING

        device.record_probe(ok=False, avg_latency_ms=None, packet_loss_pct=100.0, timestamp="t4")
        assert device.derive_status(150, 20) == STATE_OFFLINE

    def test_history_ring_buffer_capped(self):
        device = Device(name="d", ip="10.0.0.1", history_size=5)
        for i in range(10):
            device.record_probe(ok=True, avg_latency_ms=float(i), packet_loss_pct=0.0,
                                timestamp=f"t{i}")
        assert len(device.history) == 5
        assert device.history[-1].timestamp == "t9"
        assert device.avg_latency_ms == 7.0
        for i in range(5):
            device.record_probe(ok=False, avg_latency_ms=None, packet_loss_pct=100.0,
                                timestamp=f"failed{i}")
        assert device.avg_latency_ms is None

    def test_serialization_roundtrip(self):
        device = _make_device()
        device.history_size = 7
        device.record_probe(ok=True, avg_latency_ms=9.5, packet_loss_pct=0.0, timestamp="t1")
        restored = Device.from_dict(device.to_dict())
        assert restored.name == device.name
        assert restored.ip == device.ip
        assert restored.uptime_pct == device.uptime_pct
        assert restored.avg_latency_ms == device.avg_latency_ms
        assert restored.history_size == 7


class TestDeviceStore:
    def test_add_and_persist(self, tmp_path):
        path = tmp_path / "devices.json"
        store = DeviceStore(str(path))
        store.add(_make_device())
        switch = store.add(Device(name="Switch1", ip="Switch.42.example.", device_type="Switch"))

        reloaded = DeviceStore.load(str(path))
        assert reloaded.count() == 2
        assert {d.name for d in reloaded.all()} == {"Router1", "Switch1"}
        assert reloaded.get(switch.id).ip == "Switch.42.example."

    @pytest.mark.parametrize("saved_uptime", [83.333333, None], ids=["numeric-uptime", "missing-uptime"])
    def test_legacy_records_preserve_measured_history(self, tmp_path, saved_uptime):
        path = tmp_path / "d.json"
        metrics = {
            "total_checks": 6,
            "success_checks": 5,
            "failed_checks": 1,
            "consecutive_failures": 1,
            "last_latency_ms": None,
            "avg_latency_ms": 2.0,
            "last_packet_loss_pct": 100.0,
            "last_success": "t4",
            "last_failure": "t5",
            "last_check": "t5",
            "last_status": STATE_OFFLINE,
            "history_size": 5,
            "history": [
                *[{"timestamp": f"t{i}", "latency_ms": float(i), "ok": True} for i in range(5)],
                {"timestamp": "t5", "latency_ms": None, "ok": False},
            ],
        }
        if saved_uptime is not None:
            metrics["uptime_pct"] = saved_uptime
        path.write_text(json.dumps([
            {"id": "legacy", "name": "Measured", "ip": "192.0.2.1", "metrics": metrics},
            {"id": "fresh", "name": "Unmeasured", "ip": "192.0.2.2", "metrics": {"uptime_pct": 100.0}},
        ]), encoding="utf-8")

        store = DeviceStore.load(str(path))
        assert store.get("fresh").uptime_pct is None
        assert store.save() is True
        reloaded = DeviceStore.load(str(path))
        assert reloaded.get("fresh").uptime_pct is None
        assert reloaded.get("legacy").to_dict()["metrics"] == {
            **metrics,
            "uptime_pct": 83.33 if saved_uptime is None else saved_uptime,
            "last_probe_error": None,
            "last_probe_error_at": None,
        }

    @pytest.mark.parametrize("field, value", [
        ("last_probe_error", "synthetic probe failure"),
        ("last_probe_error_at", "2026-12-09T12:00:00"),
    ])
    def test_probe_error_fields_are_independently_optional(self, tmp_path, field, value):
        path = tmp_path / "d.json"
        metrics = {"last_status": STATE_PROBE_ERROR, "uptime_pct": None, field: value}
        path.write_text(json.dumps([
            {"name": "Router1", "ip": "192.0.2.1", "metrics": metrics},
        ]), encoding="utf-8")

        store = DeviceStore.load(str(path))
        assert store.save() is True
        device, = DeviceStore.load(str(path)).all()
        assert device.last_status == STATE_PROBE_ERROR
        assert device.last_probe_error == metrics.get("last_probe_error")
        assert device.last_probe_error_at == metrics.get("last_probe_error_at")
        assert device.uptime_pct is None

    def test_duplicate_name_rejected(self, tmp_path):
        store = DeviceStore(str(tmp_path / "d.json"))
        store.add(_make_device())
        with pytest.raises(DeviceStoreError):
            store.add(_make_device(name="Router1", ip="192.168.1.99"))

    def test_duplicate_ip_rejected(self, tmp_path):
        store = DeviceStore(str(tmp_path / "d.json"))
        store.add(_make_device())
        with pytest.raises(DeviceStoreError):
            store.add(_make_device(name="Other", ip="192.168.1.1"))

    def test_invalid_target_rejected(self, tmp_path):
        store = DeviceStore(str(tmp_path / "d.json"))
        with pytest.raises(DeviceStoreError):
            store.add(_make_device(ip="http://evil.com/scan"))
        with pytest.raises(DeviceStoreError):
            store.add(_make_device(ip="10.0.0.0/24"))

    def test_empty_name_rejected(self, tmp_path):
        store = DeviceStore(str(tmp_path / "d.json"))
        with pytest.raises(DeviceStoreError):
            store.add(Device(name="", ip="10.0.0.1"))

    def test_update_and_remove(self, tmp_path):
        path = tmp_path / "d.json"
        store = DeviceStore(str(path))
        device = store.add(_make_device())
        assert store.update(device.id, ip="192.168.1.10", description="core") is device
        assert store.get(device.id).ip == "192.168.1.10"

        assert store.remove(device.id) is True
        assert store.remove(device.id) is False
        assert store.count() == 0

    def test_update_conflict_rolls_back(self, tmp_path):
        store = DeviceStore(str(tmp_path / "d.json"))
        store.add(_make_device())
        other = store.add(_make_device(name="Switch1", ip="192.168.1.2"))
        other.record_probe(ok=True, avg_latency_ms=10.0, packet_loss_pct=0.0, timestamp="t1")
        with pytest.raises(DeviceStoreError):
            store.update(other.id, name="Router1")
        assert store.get(other.id) is other
        assert other.name == "Switch1"
        assert other.total_checks == 1  # No reload that discards unsaved metrics.

    @pytest.mark.parametrize("content", [b"{ not valid json", b"{}", b"null", b"\xff"])
    def test_corrupt_file_loads_empty_without_overwriting(self, tmp_path, content, caplog):
        path = tmp_path / "d.json"
        path.write_bytes(content)
        store = DeviceStore.load(str(path))
        assert store.count() == 0
        assert "leaving it unchanged" in caplog.text
        with pytest.raises(DeviceStoreError, match="read-only"):
            store.save()
        with pytest.raises(DeviceStoreError, match="read-only"):
            DeviceStore(str(path)).add(_make_device())
        assert path.read_bytes() == content

    def test_stale_writer_does_not_replace_new_inventory(self, tmp_path):
        path = str(tmp_path / "d.json")
        current = DeviceStore(path)
        first = current.add(_make_device())
        monitor = DeviceStore(path)
        new_device = current.add(_make_device(name="Second", ip="192.0.2.42"))

        with pytest.raises(DeviceStoreError, match="changed on disk"):
            monitor.save()
        assert {device.id for device in DeviceStore(path).all()} == {first.id, new_device.id}

        monitor.reload()
        assert monitor.save() is True
        assert monitor.count() == 2

    def test_write_fails_cleanly_if_another_writer_holds_lock(self, tmp_path):
        from netwatch.monitoring.store import _writer_lock

        path = str(tmp_path / "d.json")
        store = DeviceStore(path)
        device = _make_device()
        with _writer_lock(path):
            with pytest.raises(DeviceStoreError, match="another writer"):
                store.add(device)
        assert store.count() == 0
        assert store.add(device) is device

    def test_unreadable_store_is_not_treated_as_missing(self, tmp_path):
        path = tmp_path / "d.json"
        path.mkdir()
        store = DeviceStore.load(str(path))
        assert store.count() == 0
        with pytest.raises(DeviceStoreError, match="read-only"):
            store.save()

    def test_repair_and_reload_allows_writes(self, tmp_path):
        path = tmp_path / "d.json"
        path.write_text("{ not valid json", encoding="utf-8")
        store = DeviceStore.load(str(path))
        with pytest.raises(DeviceStoreError, match="read-only"):
            store.save()

        path.write_text("[]", encoding="utf-8")
        store.reload()
        device = store.add(_make_device())
        assert store.save() is True
        assert DeviceStore.load(str(path)).get(device.id).to_dict() == device.to_dict()

    @pytest.mark.parametrize("bad_fields", [
        None,
        {"ip": "192.0.2.0/24"},
        {"ip": "192.0.2.999"},
        {"ip": "router\n.example"},
        {"ip": "router.example.."},
        {"ip": 12345},
        {"name": False},
        {"device_type": "invalid type"},
        {"enabled": "false"},
        {"metrics": []},
        {"metrics": {"last_status": "invalid state"}},
        {"metrics": {"avg_latency_ms": "fast"}},
        {"metrics": {"last_latency_ms": float("inf")}},
        {"metrics": {"uptime_pct": True}},
        {"metrics": {"uptime_pct": 101}},
        {"metrics": {"last_probe_error": 123}},
        {"metrics": {"last_probe_error_at": ["t1"]}},
        {"metrics": {"total_checks": True}},
        {"metrics": {"history": [1]}},
        {"metrics": {"history": [{"timestamp": "t1", "ok": "false"}]}},
    ])
    def test_invalid_records_do_not_hide_valid_devices(self, tmp_path, bad_fields):
        path = tmp_path / "devices.json"
        valid = _make_device(name="Trusted", ip="192.0.2.1")
        valid.record_probe(ok=True, avg_latency_ms=10.0, packet_loss_pct=0.0, timestamp="t1")
        valid.apply_status(STATE_ONLINE)
        disabled = {"name": "Disabled", "ip": "router.example", "enabled": False}
        bad_record = None if bad_fields is None else {"name": "Invalid", "ip": "192.0.2.2", **bad_fields}
        path.write_text(json.dumps([bad_record, valid.to_dict(), disabled]), encoding="utf-8")

        store = DeviceStore.load(str(path))

        assert [device.name for device in store.all()] == ["Trusted", "Disabled"]
        assert [device.to_dict() for device in store.enabled()] == [valid.to_dict()]
        with pytest.raises(DeviceStoreError, match="read-only"):
            store.save()

    def test_duplicate_persisted_ids_are_rejected(self, tmp_path):
        path = tmp_path / "devices.json"
        first = _make_device().to_dict()
        duplicate = {**first, "name": "Another", "ip": "192.0.2.2"}
        path.write_text(json.dumps([first, duplicate]), encoding="utf-8")

        store = DeviceStore.load(str(path))

        assert [device.to_dict() for device in store.all()] == [first]
        with pytest.raises(DeviceStoreError, match="read-only"):
            store.save()

    @pytest.mark.parametrize("operation", ["save", "add", "update", "remove"])
    @pytest.mark.parametrize("damaged", [False, True], ids=["write-failure", "damaged-file"])
    def test_failed_write_preserves_disk_and_memory(self, tmp_path, monkeypatch, operation, damaged):
        path = tmp_path / "devices.json"
        before = _make_device().to_dict()
        records = [before, "bad record"] if damaged else [before]
        content = json.dumps(records).encode("utf-8")
        path.write_bytes(content)
        store = DeviceStore.load(str(path))
        device = store.get(before["id"])

        def write_failure(*_):
            assert not damaged, "A damaged original must not be passed to the writer"
            return False

        monkeypatch.setattr("netwatch.monitoring.store.atomic_write_json", write_failure)
        operations = {
            "save": store.save,
            "add": lambda: store.add(_make_device(name="Switch1", ip="192.0.2.2")),
            "update": lambda: store.update(device.id, name="Renamed", enabled=False),
            "remove": lambda: store.remove(device.id),
        }

        with pytest.raises(DeviceStoreError, match="read-only" if damaged else "Could not write"):
            operations[operation]()

        assert store.count() == 1
        assert store.get(device.id) is device
        assert device.to_dict() == before
        assert path.read_bytes() == content


class TestProbeLogic:
    def test_apply_ping_result_online(self):
        device = _make_device()
        apply_ping_result(device, _online_ping(), 150, 20)
        assert device.last_status == STATE_ONLINE
        assert device.total_checks == 1
        assert device.uptime_pct == 100.0

    def test_probe_device_updates_and_logs(self, tmp_path, monkeypatch):
        activity = ActivityLog().open(str(tmp_path / "activity.csv"))
        monkeypatch.setattr(engine, "ping", lambda *a, **k: _online_ping())
        device = _make_device()
        result = probe_device(device, ping_count=3, latency_warn_ms=150,
                              loss_warn_pct=20, activity=activity)
        assert result.ok
        assert device.last_status == STATE_ONLINE
        rows = activity.read(limit=5)
        assert rows and rows[0]["operation"] == "ping"
        assert rows[0]["result"] == "ONLINE"

    def test_probe_errors_preserve_measured_metrics_and_latest_error(self, tmp_path, monkeypatch):
        path = tmp_path / "d.json"
        store = DeviceStore.load(str(path))
        device = store.add(_make_device())
        activity = ActivityLog().open(str(tmp_path / "activity.csv"))
        times = iter([f"2026-12-09T12:00:0{i}" for i in range(1, 6)])
        monkeypatch.setattr(engine, "_iso_now", lambda: next(times))

        apply_ping_result(device, _online_ping(), activity=activity)
        no_reply = PingResult(target=device.ip, sent=3, packet_loss_pct=100.0,
                              status=RESULT_OFFLINE, error="no ICMP reply")
        apply_ping_result(device, no_reply, activity=activity)
        assert device.last_status == STATE_OFFLINE
        assert device.uptime_pct == 50.0
        assert device.failed_checks == device.consecutive_failures == 1
        assert device.last_packet_loss_pct == 100.0
        measured = device.to_dict()["metrics"]

        for detail in ("ping unavailable", "ping safety timeout"):
            error = PingResult(target=device.ip, status=RESULT_ERROR, error=detail)
            apply_ping_result(device, error, activity=activity)
        assert device.to_dict()["metrics"] == {
            **measured,
            "last_status": STATE_PROBE_ERROR,
            "last_probe_error": "ping safety timeout",
            "last_probe_error_at": "2026-12-09T12:00:04",
        }
        assert store.save() is True
        device, = DeviceStore.load(str(path)).all()
        assert device.last_check == measured["last_check"]
        assert device.last_packet_loss_pct == 100.0
        assert device.last_status == STATE_PROBE_ERROR

        apply_ping_result(device, _online_ping(avg=0.0), activity=activity)
        assert device.last_status == STATE_ONLINE
        assert (device.total_checks, device.success_checks, device.failed_checks) == (3, 2, 1)
        assert len(device.history) == 3
        assert device.uptime_pct == 66.67
        assert device.consecutive_failures == 0
        assert device.last_latency_ms == device.last_packet_loss_pct == 0.0
        assert device.last_probe_error == "ping safety timeout"
        assert device.last_probe_error_at == "2026-12-09T12:00:04"
        assert [(row["result"], row["error"]) for row in reversed(activity.read())] == [
            ("ONLINE", ""),
            ("OFFLINE", "no ICMP reply"),
            ("PROBE_ERROR", "ping unavailable"),
            ("PROBE_ERROR", "ping safety timeout"),
            ("ONLINE", ""),
        ]

    def test_engine_runs_cycles_with_mocked_ping(self, tmp_path, monkeypatch):
        def fake_ping(target, count=None, timeout_ms=None, executor=None):
            if target == "192.168.1.2":
                return PingResult(target=target, sent=3, received=0,
                                  packet_loss_pct=100.0, status=RESULT_OFFLINE)
            return _online_ping()

        store = DeviceStore(str(tmp_path / "d.json"))
        store.add(_make_device())
        store.add(_make_device(name="Switch1", ip="192.168.1.2", device_type="Switch"))
        monkeypatch.setattr(engine, "ping", fake_ping)

        monitor = MonitorEngine(store, interval_sec=1, ping_count=3, max_workers=2)
        completed = monitor.run(cycles=1)
        assert completed == 1
        by_name = {d.name: d for d in store.all()}
        assert by_name["Router1"].last_status == STATE_ONLINE
        assert by_name["Switch1"].last_status == STATE_OFFLINE
        assert by_name["Router1"].uptime_pct == 100.0

        # Metrics were persisted to disk after the cycle.
        saved = json.loads((tmp_path / "d.json").read_text(encoding="utf-8"))
        assert len(saved) == 2

    def test_worker_exception_returns_error_without_recording_downtime(self, tmp_path, monkeypatch):
        path = tmp_path / "d.json"
        store = DeviceStore.load(str(path))
        device = store.add(_make_device())
        alternate = store.add(_make_device(name="Switch1", ip="192.0.2.2"))
        apply_ping_result(device, _online_ping(avg=9.5, loss=10.0))
        measured = device.to_dict()["metrics"]
        activity = Mock(spec=ActivityLog)
        on_cycle = Mock()
        monkeypatch.setattr(engine, "_iso_now", lambda: "2026-12-09T12:00:00")

        def fake_ping(target, count):
            if target == device.ip:
                raise RuntimeError("unexpected synthetic failure")
            return _online_ping()

        monkeypatch.setattr(engine, "ping", fake_ping)
        monitor = MonitorEngine(store, activity=activity)
        assert monitor.run(cycles=1, on_cycle=on_cycle) == 1
        error, ok = monitor.last_cycle_results
        on_cycle.assert_called_once_with(1, [error, ok])
        assert error.target == device.ip
        assert error.status == RESULT_ERROR
        assert error.error == "unexpected synthetic failure"
        assert error.sent == error.received == 0
        assert error.packet_loss_pct is None
        assert alternate.last_status == STATE_ONLINE
        activity.record.assert_any_call(device=device.name, operation="ping", result="PROBE_ERROR", error=error.error)
        assert activity.record.call_count == 2
        saved_device = DeviceStore.load(str(path)).get(device.id)
        assert saved_device.to_dict()["metrics"] == {
            **measured,
            "last_status": STATE_PROBE_ERROR,
            "last_probe_error": error.error,
            "last_probe_error_at": "2026-12-09T12:00:00",
        }

    @pytest.mark.parametrize("execution_error", [False, True], ids=["measured", "probe-error"])
    def test_activity_write_failure_does_not_reapply_result(self, tmp_path, monkeypatch, execution_error):
        store = DeviceStore.load(str(tmp_path / "d.json"))
        device = store.add(_make_device())
        activity = Mock(spec=ActivityLog)
        activity.record.side_effect = OSError("synthetic activity write failure")
        result = PingResult(target=device.ip, status=RESULT_ERROR) if execution_error else _online_ping()
        monkeypatch.setattr(engine, "ping", lambda *args, **kwargs: result)

        monitor = MonitorEngine(store, activity=activity)
        assert monitor.run_one_cycle() == [result]
        activity.record.assert_called_once()
        assert device.last_status == (STATE_PROBE_ERROR if execution_error else STATE_ONLINE)
        assert device.total_checks == len(device.history) == (0 if execution_error else 1)
        assert device.failed_checks == 0

    def test_engine_no_devices_returns_cleanly(self, tmp_path):
        store = DeviceStore(str(tmp_path / "d.json"))
        monitor = MonitorEngine(store, interval_sec=1)
        assert monitor.run(cycles=1) == 1


def test_dashboard_summary_counts_probe_errors_and_keeps_zero_latency(tmp_path):
    store = DeviceStore.load(str(tmp_path / "d.json"))
    device = store.add(_make_device())
    other = store.add(_make_device(name="Switch1", ip="192.0.2.2"))
    apply_ping_result(device, PingResult(target=device.ip, status=RESULT_ERROR))

    summary = compute_summary(store)
    assert summary[STATE_PROBE_ERROR] == summary[STATE_UNKNOWN] == 1
    assert summary[STATE_OFFLINE] == 0
    assert summary["avg_latency_ms"] is None
    assert summary["recent_failures"] == []

    apply_ping_result(other, _online_ping(avg=0.0))
    assert compute_summary(store)["avg_latency_ms"] == 0.0
    assert counts_by_state(store) == {
        STATE_ONLINE: 1, STATE_OFFLINE: 0, STATE_WARNING: 0, STATE_UNKNOWN: 0, STATE_PROBE_ERROR: 1,
    }
