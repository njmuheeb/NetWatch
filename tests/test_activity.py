"""Activity log reads tolerate damaged text without dropping adjacent rows."""

from netwatch.core.activity import ActivityLog


def test_reads_bounded_recent_rows_even_with_invalid_utf8(tmp_path):
    path = tmp_path / "activity.csv"
    path.write_bytes(
        b"timestamp,device,operation,result,error\n"
        b"time,older,check,OK,\n"
        b"time,local,probe,PROBE_ERROR,unavailable \xff\n"
        b"time,current,check,OK,\n"
    )
    log = ActivityLog(str(path))
    latest = log.read(limit=2)
    assert [row["device"] for row in latest] == ["current", "local"]
    assert latest[1]["error"] == "unavailable \ufffd"
    assert log.read(limit=0) == []
