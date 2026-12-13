import threading
import time

from rapd3.bus import LocalBus


def test_a_group_gets_each_entry_once_and_keeps_it_pending_until_acknowledged(tmp_path):
    bus = LocalBus(tmp_path / "bus.db")
    first = bus.add("jobs:w1", "job.offer", {"job_id": "a"}, sender="hub")
    bus.add("jobs:w1", "job.offer", {"job_id": "b"}, sender="hub")
    got = bus.read("w1", "w1", ["jobs:w1"], count=1)
    assert [(m.type, m.body, m.sender, m.v) for m in got] == [
        ("job.offer", {"job_id": "a"}, "hub", 1)
    ]
    assert got[0].entry_id == first and len(got[0].msg_id) == 32
    assert [m.body["job_id"] for m in bus.read("w1", "w1", ["jobs:w1"])] == ["b"]
    assert bus.read("w1", "w1", ["jobs:w1"]) == []
    assert [m.body["job_id"] for m in bus.pending("w1", "jobs:w1")] == ["a", "b"]
    bus.ack("w1", "jobs:w1", first)
    assert [m.body["job_id"] for m in bus.pending("w1", "jobs:w1")] == ["b"]
    assert [m.body["job_id"] for m in bus.read("other", "x", ["jobs:w1"])] == ["a", "b"]


def test_streams_are_read_together_and_trimmed(tmp_path):
    bus = LocalBus(tmp_path / "bus.db")
    bus.add("a", "t", {"n": 1}, sender="s")
    last = bus.add("b", "t", {"n": 2}, sender="s")
    assert [m.stream for m in bus.read("g", "c", ["a", "b"])] == ["a", "b"]
    assert bus.trim("b", last) == 1 and bus.entries("b") == []
    assert len(bus.entries("a")) == 1


def test_a_reader_waits_for_an_entry_from_another_process(tmp_path):
    reader, writer = LocalBus(tmp_path / "bus.db"), LocalBus(tmp_path / "bus.db")
    threading.Timer(0.2, lambda: writer.add("s", "t", {}, sender="x")).start()
    started = time.monotonic()
    got = reader.read("g", "c", ["s"], block_s=5)
    assert len(got) == 1 and 0.1 < time.monotonic() - started < 2
    assert reader.read("g", "c", ["s"], block_s=0.1) == []


def test_keys_expire(tmp_path):
    bus = LocalBus(tmp_path / "bus.db")
    bus.set_key("hb:w1", "idle", 0.2)
    bus.set_key("lock", "me")
    assert bus.get_key("hb:w1") == "idle"
    time.sleep(0.3)
    assert bus.get_key("hb:w1") is None and bus.get_key("lock") == "me"
    bus.delete_key("lock")
    assert bus.get_key("lock") is None


def test_the_prefix_keeps_installations_apart(tmp_path):
    a = LocalBus(tmp_path / "bus.db", prefix="rapd3:a:")
    b = LocalBus(tmp_path / "bus.db", prefix="rapd3:b:")
    a.add("signals", "t", {}, sender="s")
    a.set_key("k", "1")
    assert b.entries("signals") == [] and b.get_key("k") is None
    assert a.entries("signals")[0].stream == "signals"
