"""The message layer, on both back ends: one suite (signalling note, section 14)."""

import threading
import time


def test_a_group_gets_each_entry_once_and_keeps_it_pending_until_acknowledged(new_bus):
    bus = new_bus()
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
    assert bus.pending("nobody", "jobs:w1") == [] and bus.pending("w1", "nothing") == []


def test_streams_are_read_together_and_trimmed(new_bus):
    bus = new_bus()
    bus.add("a", "t", {"n": 1}, sender="s")
    first = bus.add("b", "t", {"n": 2}, sender="s")
    last = bus.add("b", "t", {"n": 3}, sender="s")
    assert [m.stream for m in bus.read("g", "c", ["a", "b"])] == ["a", "b", "b"]
    assert [m.body["n"] for m in bus.entries("b", after=first)] == [3]
    assert bus.trim("b", first) == 1 and [m.entry_id for m in bus.entries("b")] == [last]
    assert bus.trim("b", last) == 1 and bus.entries("b") == []
    assert len(bus.entries("a")) == 1


def test_old_entries_are_trimmed_by_age(new_bus):
    bus = new_bus()
    bus.add("events", "t", {"n": 1}, sender="s")
    time.sleep(0.2)
    between = time.time()  # the cut, however long the trim itself is delayed
    time.sleep(0.2)
    bus.add("events", "t", {"n": 2}, sender="s")
    assert bus.trim_older("events", time.time() - between) == 1
    assert [m.body["n"] for m in bus.entries("events")] == [2]


def test_a_reader_waits_for_an_entry_from_another_process(new_bus):
    reader, writer = new_bus(), new_bus()
    threading.Timer(0.2, lambda: writer.add("s", "t", {}, sender="x")).start()
    started = time.monotonic()
    got = reader.read("g", "c", ["s"], block_s=5)
    assert len(got) == 1 and 0.1 < time.monotonic() - started < 2
    started = time.monotonic()
    assert reader.read("g", "c", ["s"], block_s=0.1) == []
    assert time.monotonic() - started < 1
    assert reader.read("g", "c", ["s"]) == []  # no wait at all


def test_keys_expire(new_bus):
    # Long enough that a slow runner still reads the key before it goes (0.2 s was
    # not, through Sentinel), and then waited for rather than slept past.
    bus = new_bus()
    bus.set_key("hb:w1", "idle", 1.0)
    bus.set_key("lock", "me")
    assert bus.get_key("hb:w1") == "idle"
    deadline = time.monotonic() + 10
    while bus.get_key("hb:w1") is not None:
        assert time.monotonic() < deadline, "the key outlived its time by 9 s"
        time.sleep(0.05)
    assert bus.get_key("lock") == "me"
    bus.delete_key("lock")
    assert bus.get_key("lock") is None


def test_the_prefix_keeps_installations_apart(new_bus):
    a = new_bus("rapd3:t:a:")
    b = new_bus("rapd3:t:b:")
    a.add("signals", "t", {}, sender="s")
    a.set_key("k", "1")
    assert b.entries("signals") == [] and b.get_key("k") is None
    assert a.entries("signals")[0].stream == "signals"
