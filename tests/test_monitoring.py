"""Unit tests for device persistence and the monitoring engine.

Network operations are mocked: ``netwatch.monitoring.engine.ping`` is
replaced with fast fakes so the tests never touch a real network.
"""

import json

import pytest

from netwatch.models.device import Device
from netwatch.models.results import STATE_OFFLINE, STATE_ONLINE, STATE_WARNING, PingResult
from netwatch.monitoring.engine import MonitorEngine, apply_ping_result, probe_device
from netwatch.monitoring.store import DeviceStore, DeviceStoreError


def _make_device(name="Router1", ip="192.168.1.1", device_type="Router"):
    return Device(name=name, ip=ip, device_type=device_type)


def _online_ping(avg=10.0, loss=0.0):
    return PingResult(
        target="any", sent=3, received=3, packet_loss_pct=loss,
        min_ms=5.0, avg_ms=avg, max_ms=15.0, latencies_ms=[5.0, 10.0, 15.0],
        status="ONLINE",
    )


class TestDeviceMetrics:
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
        store.add(Device(name="Switch1", ip="192.168.1.2", device_type="Switch"))

        reloaded = DeviceStore.load(str(path))
        assert reloaded.count() == 2
        assert {d.name for d in reloaded.all()} == {"Router1", "Switch1"}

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
    def test_apply_ping_result_online(self, tmp_path, monkeypatch):
        device = _make_device()
        apply_ping_result(device, _online_ping(), 150, 20)
        assert device.last_status == STATE_ONLINE
        assert device.total_checks == 1
        assert device.uptime_pct == 100.0

    def test_probe_device_updates_and_logs(self, tmp_path, monkeypatch):
        import netwatch.monitoring.engine as engine
        from netwatch.core.activity import ActivityLog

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

    def test_engine_runs_cycles_with_mocked_ping(self, tmp_path, monkeypatch):
        import netwatch.monitoring.engine as engine

        def fake_ping(target, count=None, timeout_ms=None, executor=None):
            if target == "192.168.1.2":
                return PingResult(target=target, sent=3, received=0,
                                  packet_loss_pct=100.0, status="OFFLINE")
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

    def test_engine_no_devices_returns_cleanly(self, tmp_path):
        store = DeviceStore(str(tmp_path / "d.json"))
        monitor = MonitorEngine(store, interval_sec=1)
        assert monitor.run(cycles=1) == 1
