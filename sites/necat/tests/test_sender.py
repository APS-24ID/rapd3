"""The read-only sender prototype, against a fake Redis with made-up entries (ADR 0012)."""

import json
import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import fakeredis
import pytest
import redis

from rapd3_necat import cli
from rapd3_necat.sender import check, command, entrylog
from rapd3_necat.sender.config import ConfigError, load, parse
from rapd3_necat.sender.entrylog import EntryLog
from rapd3_necat.sender.follow import Follower
from rapd3_necat.sender.interpret import interpret, message_id

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "sender.toml"
STREAM = "beamline-a:collections"


# A beamline whose entries hold one JSON document in a payload field.
JSON_FIELDS = {
    "payload": "data",
    "state": "event",
    "kind": "collection.type",
    "master_file": "collection.master_file",
    "modified": "collection.modified",
    "record_id": "record_id",
    "run_number": "collection.run_number",
    "puck": "collection.puck",
    "sample_position": "collection.position",
    "expected_frames": "collection.expected_frames",
    "frames_written": "collection.frames_written",
}
JSON_STATES = {
    "queued": "anticipated",
    "collection_started": "started",
    "collection_complete": "complete",
    "collection_aborted": "aborted",
}


def example(tmp_path) -> dict:
    """The example site file as a dict, logging under tmp_path."""
    import tomllib

    data = tomllib.loads(EXAMPLE.read_text())
    data["log"]["directory"] = str(tmp_path / "log")
    data.pop("files")  # most tests' entries say nothing of the files; `with_files` does
    return data


def site(tmp_path) -> dict:
    """The example site file, set for entries with a JSON payload."""
    data = example(tmp_path)
    data["fields"] = dict(JSON_FIELDS)
    data["states"] = dict(JSON_STATES)
    data.pop("series")  # its entries have no series id
    return data


def entry(event="collection_complete", record_id="rec-1", **collection) -> dict[str, str]:
    payload = {
        "type": "run",
        "master_file": "/data/group/session_7/run_1_master.h5",
        "modified": "2026-12-12T10:00:00+00:00",
        "run_number": 1,
        "puck": "P1",
        "position": 3,
        "frames_written": 3600,
        **collection,
    }
    return {"event": event, "record_id": record_id, "data": json.dumps({"collection": payload})}


@pytest.fixture
def server():
    return fakeredis.FakeServer()


def client(server):
    return fakeredis.FakeRedis(server=server, decode_responses=True)


# The site file


def test_example_site_file_loads():
    config = load(EXAMPLE)
    assert config.streams[0].name == STREAM
    assert config.states["success"] == "complete"
    assert config.master_file_template == "{directory}/{sample_name}_master.h5"
    assert config.start == "new"


def test_each_stream_can_name_its_beamline(tmp_path):
    data = example(tmp_path)
    data["streams"] = [{"name": "a"}, {"name": "b", "beamline": "beamline-b"}]
    config = parse(data)
    assert [s.beamline for s in config.streams] == ["beamline-a", "beamline-b"]
    reading = interpret(config, config.streams[1], "1-0", flat("running"))
    assert reading.signal["from"] == "sender:beamline-b"
    assert reading.signal["body"]["beamline"] == "beamline-b"


def test_a_stream_with_no_beamline_is_refused(tmp_path):
    data = example(tmp_path)
    del data["beamline"]
    with pytest.raises(ConfigError, match="no beamline"):
        parse(data)


def test_unknown_state_name_is_refused(tmp_path):
    data = site(tmp_path)
    data["states"]["queued"] = "waiting"
    with pytest.raises(ConfigError, match="waiting"):
        parse(data)


def test_unknown_field_key_is_refused(tmp_path):
    data = site(tmp_path)
    data["fields"]["detector"] = "det"
    with pytest.raises(ConfigError, match="detector"):
        parse(data)


def test_password_file_readable_by_others_is_refused(tmp_path):
    secret = tmp_path / "password"
    secret.write_text("s3cret\n")
    data = site(tmp_path)
    data["redis"]["password_file"] = str(secret)
    os.chmod(secret, 0o644)
    with pytest.raises(ConfigError, match="chmod 600"):
        parse(data).password()
    os.chmod(secret, 0o600)
    assert parse(data).password() == "s3cret"


# What an entry would give


def test_complete_run_gives_a_signal(tmp_path):
    config = parse(site(tmp_path))
    at = datetime(2026, 12, 12, 10, 1, tzinfo=UTC)
    reading = interpret(config, config.streams[0], "1-0", entry(), now=at)
    assert reading.no_signal is None and reading.problems == []
    assert reading.signal == {
        "type": "signal.dataset",
        "v": 1,
        "msg_id": message_id(STREAM, "1-0"),
        "at": at.isoformat(),
        "from": "sender:beamline-a",
        "body": {
            "state": "complete",
            "kind": "run",
            "storage": "beamline-a-data",
            "files": ["group/session_7/run_1_master.h5"],
            "modified": "2026-12-12T10:00:00+00:00",
            "sender_ref": "rec-1",
            "beamline": "beamline-a",
            "source_ids": {"controls": "rec-1"},
            "run_number": 1,
            "puck": "P1",
            "sample_position": 3,
            "frames_written": 3600,
        },
    }


def test_same_entry_gives_same_message_id():
    assert message_id(STREAM, "1-0") == message_id(STREAM, "1-0")
    assert message_id(STREAM, "1-0") != message_id(STREAM, "1-1")


def test_unmapped_state_gives_no_signal(tmp_path):
    config = parse(site(tmp_path))
    reading = interpret(config, config.streams[0], "1-0", entry(event="shutter_open"))
    assert reading.signal is None
    assert reading.no_signal == "state 'shutter_open' not mapped"


def test_unreadable_payload_gives_no_signal(tmp_path):
    config = parse(site(tmp_path))
    fields = {"event": "collection_complete", "data": "{not json"}
    reading = interpret(config, config.streams[0], "1-0", fields)
    assert reading.no_signal.startswith("payload not readable")


def test_missing_values_are_listed_as_problems(tmp_path):
    config = parse(site(tmp_path))
    fields = entry(master_file="/elsewhere/x_master.h5", modified=None, frames_written=None)
    reading = interpret(config, config.streams[0], "1-0", fields)
    assert reading.signal is not None
    assert reading.problems == [
        "master file /elsewhere/x_master.h5 is not under the storage root /data",
        "no modification time",
        "no frames written",
    ]


def test_modified_time_read_from_disk_when_allowed(tmp_path):
    master = tmp_path / "data" / "run_1_master.h5"
    master.parent.mkdir()
    master.write_bytes(b"")
    data = site(tmp_path)
    data["storage"].update(root=str(tmp_path / "data"), stat_files=True)
    config = parse(data)
    fields = entry(master_file=str(master), modified=None)
    reading = interpret(config, config.streams[0], "1-0", fields)
    assert reading.problems == []
    assert reading.signal["body"]["files"] == ["run_1_master.h5"]
    assert reading.signal["body"]["modified"].startswith(str(datetime.now(UTC).year))


def test_stream_can_fix_kind_and_state(tmp_path):
    data = site(tmp_path)
    data["streams"] = [{"name": "runs", "kind": "run", "state": "complete"}]
    config = parse(data)
    reading = interpret(config, config.streams[0], "1-0", entry(event="anything", type=None))
    assert reading.signal["body"]["state"] == "complete"
    assert reading.signal["body"]["kind"] == "run"


def test_anticipated_needs_no_file_time(tmp_path):
    config = parse(site(tmp_path))
    fields = entry(event="queued", modified=None, frames_written=None, expected_frames=1800)
    reading = interpret(config, config.streams[0], "1-0", fields)
    assert reading.problems == []
    assert reading.signal["body"]["state"] == "anticipated"
    assert reading.signal["body"]["expected_frames"] == 1800


# Following the streams


def logged(tmp_path) -> list[dict]:
    files = sorted((tmp_path / "log").glob("*.jsonl"))
    return [json.loads(line) for f in files for line in f.read_text().splitlines()]


def follower(server, tmp_path, start="new"):
    data = site(tmp_path)
    data["reader"].update(start=start, block_ms=10, consumer="test")
    config = parse(data)
    return Follower(client(server), config, EntryLog(config.log_directory)), config


def test_does_not_create_a_missing_stream(server, tmp_path):
    f, _ = follower(server, tmp_path)
    f.step()
    assert not client(server).exists(STREAM)
    client(server).xadd(STREAM, entry())  # the beamline starts writing
    f.step()
    assert STREAM in f.ready


def test_stream_that_appears_later_is_read_from_its_first_entry(server, tmp_path):
    f, _ = follower(server, tmp_path, start="new")
    f.step()
    client(server).xadd(STREAM, entry(record_id="first"))
    f.step()
    f.step()
    assert [x["signal"]["body"]["sender_ref"] for x in logged(tmp_path)] == ["first"]


def test_new_group_starts_at_new_entries(server, tmp_path):
    r = client(server)
    r.xadd(STREAM, entry(record_id="old"))
    f, _ = follower(server, tmp_path, start="new")
    f.step()
    r.xadd(STREAM, entry(record_id="new"))
    f.step()
    assert [x["signal"]["body"]["sender_ref"] for x in logged(tmp_path)] == ["new"]


def test_a_group_lost_while_running_is_made_again_where_the_log_ends(server, tmp_path):
    """Made again at new entries, as a first start is, it would pass over whatever
    was written between the last entry logged and the moment it was made."""
    r = client(server)
    f, config = follower(server, tmp_path, start="new")
    r.xadd(STREAM, entry(record_id="before"))  # older than the sender: never read
    f.step()
    r.xadd(STREAM, entry(record_id="first"))
    f.step()
    r.xgroup_destroy(STREAM, config.group)  # as a new master that never had it
    for name in ("second", "third"):
        r.xadd(STREAM, entry(record_id=name))
    f.step()  # finds the group gone
    f.step()
    refs = [x["signal"]["body"]["sender_ref"] for x in logged(tmp_path)]
    assert refs == ["first", "second", "third"]
    assert r.xpending(STREAM, config.group)["pending"] == 0


def test_group_can_start_at_the_oldest_entry(server, tmp_path):
    r = client(server)
    r.xadd(STREAM, entry(record_id="old"))
    f, _ = follower(server, tmp_path, start="all")
    f.step()
    assert [x["signal"]["body"]["sender_ref"] for x in logged(tmp_path)] == ["old"]


def test_entries_are_logged_raw_and_acknowledged(server, tmp_path):
    r = client(server)
    f, config = follower(server, tmp_path)
    f.step()
    fields = entry()
    entry_id = r.xadd(STREAM, fields)
    f.step()
    f.log.close()
    [record] = logged(tmp_path)
    assert record["stream"] == STREAM and record["id"] == entry_id
    assert record["fields"] == fields
    assert record["signal"]["body"]["state"] == "complete"
    assert r.xpending(STREAM, config.group)["pending"] == 0


def test_other_groups_are_left_alone(server, tmp_path):
    r = client(server)
    r.xadd(STREAM, entry(record_id="first"))
    r.xgroup_create(STREAM, "rapd2-monitor", id="0")
    before = r.xinfo_groups(STREAM)[0]
    f, _ = follower(server, tmp_path, start="all")
    f.step()
    r.xadd(STREAM, entry(record_id="second"))
    f.step()
    after = next(g for g in r.xinfo_groups(STREAM) if g["name"] == "rapd2-monitor")
    assert after["last-delivered-id"] == before["last-delivered-id"]
    assert after["pending"] == before["pending"] == 0
    assert len(logged(tmp_path)) == 2


def test_pending_entries_are_read_again_after_a_crash(server, tmp_path):
    r = client(server)
    f, config = follower(server, tmp_path)
    r.xadd(STREAM, entry())
    f.ensure_groups()
    r.xadd(STREAM, entry(record_id="lost"))
    # A sender that read the entry and died before logging it.
    r.xreadgroup(config.group, config.consumer, {STREAM: ">"})
    assert r.xpending(STREAM, config.group)["pending"] == 1
    again, _ = follower(server, tmp_path)
    again.ensure_groups()
    again.drain_pending()
    assert [x["signal"]["body"]["sender_ref"] for x in logged(tmp_path)] == ["lost"]
    assert r.xpending(STREAM, config.group)["pending"] == 0


def test_trimmed_pending_entry_is_logged_as_such(server, tmp_path):
    r = client(server)
    r.xadd(STREAM, entry())
    f, config = follower(server, tmp_path, start="all")
    f.ensure_groups()
    r.xreadgroup(config.group, config.consumer, {STREAM: ">"})
    r.xtrim(STREAM, maxlen=0)
    f.drain_pending()
    [record] = logged(tmp_path)
    assert record["fields"] is None
    assert record["no_signal"] == "entry trimmed from the stream before it was logged"


def test_run_stops_when_told(server, tmp_path):
    r = client(server)
    r.xadd(STREAM, entry())
    f, _ = follower(server, tmp_path, start="all")
    stop = threading.Event()
    thread = threading.Thread(target=f.run, args=(stop,))
    thread.start()
    for _ in range(200):
        if f.entries_logged:
            break
        stop.wait(0.01)
    stop.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert f.entries_logged == 1


# Checking the log against the stream


def test_check_finds_nothing_missing_then_a_missing_entry(server, tmp_path):
    r = client(server)
    f, config = follower(server, tmp_path)
    before_group = r.xadd(STREAM, entry(record_id="a"))
    f.ensure_groups()
    r.xadd(STREAM, entry(record_id="b"))
    r.xadd(STREAM, entry(event="queued", record_id="c"))
    r.xadd(STREAM, entry(event="shutter_open", record_id="d"))
    f.step()
    f.log.close()
    since = datetime.now(UTC) - timedelta(hours=1)
    until = datetime.now(UTC) + timedelta(minutes=1)

    result = check.check(r, config, since, until)
    [s] = result.streams
    assert (s.in_stream, s.logged, s.missing) == (4, 3, [before_group])
    assert result.signals == {("run", "complete"): 1, ("run", "anticipated"): 1}
    assert result.no_signal == {"state 'shutter_open' not mapped": 1}
    assert {g["name"] for g in s.groups} == {config.group}
    assert "1 missing" in check.table(result, config.group)


def test_check_reports_logged_entries_trimmed_since(server, tmp_path):
    r = client(server)
    f, config = follower(server, tmp_path)
    r.xadd(STREAM, entry(record_id="a"))
    f.ensure_groups()
    r.xadd(STREAM, entry(record_id="b"))
    f.step()
    f.log.close()
    r.xtrim(STREAM, maxlen=0)
    result = check.check(
        r, config, datetime.now(UTC) - timedelta(hours=1), datetime.now(UTC) + timedelta(minutes=1)
    )
    [s] = result.streams
    assert s.missing == [] and len(s.gone) == 1


def test_stream_ids_cross_batches(server, monkeypatch):
    r = client(server)
    monkeypatch.setattr(check, "BATCH", 3)
    ids = [r.xadd("s", {"n": str(i)}) for i in range(7)]
    since = datetime.now(UTC) - timedelta(hours=1)
    until = datetime.now(UTC) + timedelta(minutes=1)
    assert check.stream_ids(r, "s", since, until) == ids


def test_log_read_takes_the_day_either_side(tmp_path):
    day = datetime(2026, 12, 12, 23, 59, tzinfo=UTC)
    with EntryLog(tmp_path) as log:
        log.write({"n": 1}, now=day)
        log.write({"n": 2}, now=day + timedelta(minutes=2))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026-12-12.jsonl", "2026-12-13.jsonl"]
    records = list(entrylog.read(tmp_path, day, day))
    assert [r["n"] for r in records] == [1, 2]


# The command


def test_check_command_exits_1_when_entries_are_missing(server, tmp_path, monkeypatch, capsys):
    r = client(server)
    r.xadd(STREAM, entry())
    path = tmp_path / "site.toml"
    path.write_text(EXAMPLE.read_text().replace("~/rapd3-sender-log", str(tmp_path / "log")))
    monkeypatch.setattr(command, "connect", lambda _config: r)
    code = cli.main(
        ["sender", "check", "--site", str(path), "--since", "2000-01-01", "--until", "2099-01-01"]
    )
    assert code == 1
    assert "1 in stream, 0 logged, 1 missing" in capsys.readouterr().out


def test_bad_site_file_exits_2(tmp_path, capsys):
    path = tmp_path / "site.toml"
    path.write_text('beamline = "x"\n')
    assert cli.main(["sender", "follow", "--site", str(path)]) == 2
    assert "missing setting" in capsys.readouterr().err


# Entries in the shape NE-CAT's beamline controls write: flat fields, and only the
# first entry for a collection carries where it is written (all values made up).


def flat(status, record_id="0123abcd", **extra) -> dict[str, str]:
    return {"record_id": record_id, "action": "run", "status": status, **extra}


REQUESTED = flat("requested", sample_name="xtal_7", directory="/data/project_x", num_frames="900")


def test_a_collection_put_together_from_its_entries(server, tmp_path):
    r = client(server)
    data = example(tmp_path)
    data["reader"].update(block_ms=10, consumer="test")
    config = parse(data)
    f = Follower(client(server), config, EntryLog(config.log_directory))
    f.step()  # waiting for the stream
    r.xadd(STREAM, REQUESTED)
    f.step()
    for status, extra in [
        ("preparing", {}),
        ("armed", {"series_unique_id": "SERIES1", "arm_index": "0"}),
        ("running", {"task_id": "42"}),
        ("success", {}),
    ]:
        r.xadd(STREAM, flat(status, **extra))
    f.step()
    f.log.close()
    records = logged(tmp_path)
    states = [x["signal"]["body"]["state"] if "signal" in x else x["no_signal"] for x in records]
    assert states == [
        "anticipated",
        "state 'preparing' needs no signal",
        "state 'armed' needs no signal",
        "started",
        "complete",
    ]
    done = records[-1]
    body = done["signal"]["body"]
    assert body["files"] == ["project_x/xtal_7_master.h5"]
    assert body["expected_frames"] == 900
    assert body["kind"] == "run"
    assert body["source_ids"] == {"controls": "0123abcd"}
    # The detector's series id, first given on `armed`, goes with every later signal.
    ids = [x["signal"]["body"].get("series_unique_id") for x in records if "signal" in x]
    assert ids == [None, "SERIES1", "SERIES1"]
    assert done["carried"] == ["series_unique_id", "expected_frames"]
    assert done["problems"] == ["no modification time", "no frames written"]
    assert len(f.memory) == 0  # forgotten once complete


def test_a_snapshot_pair_is_sent_with_its_two_wedges(tmp_path):
    config = parse(example(tmp_path))
    requested = flat(
        "requested",
        action="snapshot_pair",
        sample_name="xtal_7_sn1",
        directory="/data/project_x",
        num_frames="2",
        omega_start="290.0",
        delta_omega="1.0",
        pair_offset="90.0",
        exposure="0.05",
        transmission="25.0",
    )
    first = interpret(config, config.streams[0], "1-0", requested)
    body = first.signal["body"]
    assert body["kind"] == "snapshot" and body["exposure"] == 0.05 and body["transmission"] == 25
    assert body["wedges"] == [
        {"start": 290.0, "width": 1.0, "images": 1},
        {"start": 380.0, "width": 1.0, "images": 1},
    ]
    done = interpret(
        config,
        config.streams[0],
        "1-4",
        flat("success", action="snapshot_pair"),
        earlier=first.values,
    )
    assert done.signal["body"]["wedges"] == body["wedges"]
    assert {"wedge_start", "wedge_width", "wedge_offset"} <= set(done.carried)


@pytest.mark.parametrize(
    ("values", "wedges"),
    [
        ({"omega_start": "10", "delta_omega": "0.2", "num_frames": "900"}, [(10.0, 0.2, 900)]),
        ({"omega_start": "10", "delta_omega": "1"}, [(10.0, 1.0, 1)]),  # one image, no count
        ({"omega_start": "10", "delta_omega": "1", "pair_offset": "90"}, [(10, 1, 1), (100, 1, 1)]),
        (
            {"omega_start": "0", "delta_omega": "1", "pair_offset": "90", "num_frames": "4"},
            [(0, 1, 2), (90, 1, 2)],
        ),
        ({"omega_start": "0", "delta_omega": "1", "pair_offset": "90", "num_frames": "3"}, None),
        ({"omega_start": "0", "delta_omega": "0"}, None),
        ({"omega_start": "x", "delta_omega": "1"}, None),
        ({"delta_omega": "1"}, None),
    ],
)
def test_wedges_come_from_the_start_width_offset_and_frames(tmp_path, values, wedges):
    config = parse(example(tmp_path))
    reading = interpret(
        config,
        config.streams[0],
        "1-0",
        flat("requested", directory="/d", sample_name="s", **values),
    )
    got = reading.signal["body"].get("wedges")
    expected = [{"start": a, "width": w, "images": n} for a, w, n in wedges] if wedges else None
    assert got == expected


def test_failure_before_running_is_withdrawn(tmp_path):
    config = parse(example(tmp_path))
    stream = config.streams[0]
    earlier = {"directory": "/data/d", "sample_name": "s"}
    before = interpret(config, stream, "2-0", flat("failed"), earlier=earlier, started=False)
    during = interpret(config, stream, "2-0", flat("failed"), earlier=earlier, started=True)
    unknown = interpret(config, stream, "2-0", flat("failed"), earlier=earlier, started=None)
    assert before.signal["body"]["state"] == "withdrawn"
    assert during.signal["body"]["state"] == "aborted"
    assert unknown.signal["body"]["state"] == "aborted"


def test_success_with_nothing_earlier_names_what_is_missing(tmp_path):
    config = parse(example(tmp_path))
    reading = interpret(config, config.streams[0], "3-0", flat("success"))
    assert reading.signal["body"]["state"] == "complete"
    assert reading.problems[0] == "no directory for the master file name"


def test_master_file_not_on_disk_yet_is_a_note_not_a_problem(tmp_path):
    # The detector writes its files after the controls say success, and workers wait.
    data = example(tmp_path)
    data["storage"].update(root=str(tmp_path), stat_files=True)
    config = parse(data)
    earlier = {"directory": str(tmp_path), "sample_name": "absent"}
    reading = interpret(config, config.streams[0], "4-0", flat("success"), earlier=earlier)
    assert reading.signal["body"]["state"] == "complete"
    assert reading.notes == [f"master file {tmp_path}/absent_master.h5 not on disk yet"]
    assert not any("master file" in p or "modification" in p for p in reading.problems)


def test_an_unmapped_kind_gives_no_signal(tmp_path):
    # The hub refuses a signal with no kind ("refused: no kind"), so none is sent.
    config = parse(example(tmp_path))
    earlier = {"directory": "/data/d", "sample_name": "s"}
    for status in ("requested", "running", "success", "error"):
        fields = flat(status, action="raster")
        reading = interpret(config, config.streams[0], "5-0", fields, earlier=earlier)
        assert reading.signal is None
        assert reading.no_signal == "kind 'raster' not mapped"


def test_a_status_marked_none_needs_no_signal(tmp_path):
    config = parse(example(tmp_path))
    earlier = {"directory": "/data/d", "sample_name": "s"}
    armed = interpret(config, config.streams[0], "6-0", flat("armed"), earlier=earlier)
    unknown = interpret(config, config.streams[0], "6-1", flat("paused"), earlier=earlier)
    assert armed.signal is None and armed.no_signal == "state 'armed' needs no signal"
    assert unknown.signal is None and unknown.no_signal == "state 'paused' not mapped"


def test_restart_mid_collection_remembers_from_the_log(server, tmp_path):
    r = client(server)
    data = example(tmp_path)
    data["reader"].update(block_ms=10, consumer="test")
    config = parse(data)
    first = Follower(client(server), config, EntryLog(config.log_directory))
    first.step()  # waiting for the stream
    r.xadd(STREAM, REQUESTED)
    first.step()
    r.xadd(STREAM, flat("running"))
    first.step()
    first.log.close()

    # A new sender process: nothing in memory until it reads its log.
    again = Follower(client(server), config, EntryLog(config.log_directory))
    now = datetime.now(UTC)
    again.recall(entrylog.read(config.log_directory, now - timedelta(days=2), now))
    assert "0123abcd" in again.memory
    r.xadd(STREAM, flat("success"))
    again.step()
    again.log.close()
    body = logged(tmp_path)[-1]["signal"]["body"]
    assert body["state"] == "complete"
    assert body["files"] == ["project_x/xtal_7_master.h5"]


# Sending to rapd3 (its own Redis; here the local back end, which has the same operations)


class Flaky:
    """rapd3's message layer, away for the first `fails` sends."""

    def __init__(self, bus, fails=1):
        self.bus, self.fails = bus, fails

    def add(self, *args, **kw):
        if self.fails:
            self.fails -= 1
            raise redis.ConnectionError("rapd3's Redis is away")
        return self.bus.add(*args, **kw)

    def __getattr__(self, name):  # all else is the message layer's own
        return getattr(self.bus, name)


def sending(server, tmp_path, target):
    data = example(tmp_path)
    data["reader"].update(block_ms=10, consumer="test")
    config = parse(data)
    f = Follower(client(server), config, EntryLog(config.log_directory), target=target)
    f.step()  # waiting for the stream
    return f


def test_signals_are_sent_to_rapd3_and_the_hub_records_the_collection(
    server, tmp_path, mongo_database
):
    from rapd3.bus import LocalBus
    from rapd3.hub import Hub, open_store
    from rapd3.hub.dispatch import Dispatcher
    from rapd3.planner import start_planner

    bus = LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")
    r = client(server)
    f = sending(server, tmp_path, bus)
    ids = [r.xadd(STREAM, REQUESTED)]
    f.step()
    for status in ("preparing", "running", "success"):
        series = {} if status == "preparing" else {"series_unique_id": "SERIES1"}
        ids.append(r.xadd(STREAM, flat(status, **series)))
    f.step()
    f.log.close()
    sent = bus.entries("signals")
    assert [m.body["state"] for m in sent] == ["anticipated", "started", "complete"]
    assert [m.msg_id for m in sent] == [message_id(STREAM, i) for i in (ids[0], ids[2], ids[3])]
    assert {m.sender for m in sent} == {"sender:beamline-a"}
    assert [x.get("sent") is not None for x in logged(tmp_path)] == [True, False, True, True]
    assert f.signals_sent == 3

    hub = Hub(open_store())  # this test's own database
    start_planner(hub, without=["dimple-after-reduce"])
    Dispatcher(hub, bus, storages={"results": tmp_path}).tick()
    (dataset,) = hub.datasets()
    assert dataset.state == "complete" and dataset.source == "beamline-a:controls"
    assert dataset.meta["series_unique_id"] == "SERIES1"
    assert dataset.locations[0].key == "project_x/xtal_7_master.h5"
    assert "anticipated_at" in dataset.meta
    (job,) = hub.jobs()
    assert (job.pipeline, job.standard) == ("mxi-reduce", True)


def test_an_entry_whose_signal_could_not_be_sent_is_sent_when_read_again(server, tmp_path):
    from rapd3.bus import LocalBus

    bus = LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")
    r = client(server)
    f = sending(server, tmp_path, Flaky(bus))
    r.xadd(STREAM, REQUESTED)
    with pytest.raises(redis.ConnectionError):
        f.step()
    assert logged(tmp_path) == [] and bus.entries("signals") == []
    f.drain_pending()  # as `run` does after a lost connection
    f.log.close()
    (record,) = logged(tmp_path)
    (message,) = bus.entries("signals")
    assert record["sent"] == message.entry_id
    assert client(server).xpending(STREAM, "rapd3-sender")["pending"] == 0


def test_the_rapd3_target_is_read_from_the_site_file(tmp_path):
    data = example(tmp_path)
    secret = tmp_path / "pw"
    secret.write_text("s3cret\n")
    secret.chmod(0o600)
    data["rapd3"] = {
        "url": "rediss://hub:6380/0",
        "site": "demo",
        "username": "rapd3-sender-a",
        "password_file": str(secret),
        "ca": "~/ca.pem",
    }
    config = parse(data)
    assert config.rapd3.site == "demo" and config.rapd3.password() == "s3cret"
    assert config.rapd3.ca == Path("~/ca.pem").expanduser()
    assert parse(example(tmp_path)).rapd3 is None
    secret.chmod(0o644)
    with pytest.raises(ConfigError, match="chmod 600"):
        config.rapd3.password()


def test_the_rapd3_target_may_be_sentinels_and_the_masters_name(tmp_path):
    from rapd3.bus import prefix_for
    from rapd3.bus.redis_bus import RedisBus

    data = example(tmp_path)
    secret = tmp_path / "sentinel-pw"
    secret.write_text("watch\n")
    secret.chmod(0o600)
    data["rapd3"] = {
        "url": "redis+sentinel://s1:26379,s2:26379,s3:26379/shared/0",
        "site": "demo",
        "username": "rapd3-sender-a",
        "sentinel_password_file": str(secret),
        "cert": "~/sender.pem",
        "key": "~/sender.key",
    }
    t = parse(data).rapd3
    assert t.sentinel_password() == "watch"
    assert (t.cert, t.key) == (Path("~/sender.pem").expanduser(), Path("~/sender.key").expanduser())
    bus = RedisBus(  # as `sender follow` makes it; it connects only when used
        t.url, prefix=prefix_for(t.site), username=t.username, sentinel_password="watch"
    )
    assert bus.address.hosts == (("s1", 26379), ("s2", 26379), ("s3", 26379))
    assert bus.address.master == "shared" and bus.sentinel is not None
    data["rapd3"]["url"] = "redis://s1,s2/0"
    with pytest.raises(ConfigError, match=r"\[rapd3\] url: .*redis\+sentinel"):
        parse(data)


# Redis Sentinel


def sentinel_site(tmp_path) -> dict:
    data = example(tmp_path)
    del data["redis"]["url"]
    data["redis"].update(
        sentinels=["r1.example.org:26379", "r2.example.org:26379", "r3.example.org:26379"],
        service="beamline",
    )
    return data


def test_sentinels_are_read_from_the_site_file(tmp_path):
    config = parse(sentinel_site(tmp_path))
    assert config.redis_url is None
    assert config.sentinels[0] == ("r1.example.org", 26379)
    assert config.service == "beamline"


@pytest.mark.parametrize(
    "change, message",
    [
        ({"url": "redis://x:6379"}, "not both"),
        ({"service": None}, "service"),
        ({"sentinels": ["no-port"]}, "host:port"),
    ],
)
def test_bad_sentinel_settings_are_refused(tmp_path, change, message):
    data = sentinel_site(tmp_path)
    for key, value in change.items():
        if value is None:
            del data["redis"][key]
        else:
            data["redis"][key] = value
    with pytest.raises(ConfigError, match=message):
        parse(data)


def test_connect_asks_the_sentinels_for_the_master(tmp_path, monkeypatch):
    from rapd3_necat.sender import follow

    secret = tmp_path / "sentinel-password"
    secret.write_text("s3\n")
    os.chmod(secret, 0o600)
    data = sentinel_site(tmp_path)
    data["redis"].update(sentinel_username="watcher", sentinel_password_file=str(secret))
    calls = {}

    class FakeSentinel:
        def __init__(self, sentinels, sentinel_kwargs):
            calls["sentinels"], calls["sentinel_kwargs"] = sentinels, sentinel_kwargs

        def master_for(self, service, **options):
            calls["service"], calls["options"] = service, options
            return "master client"

    monkeypatch.setattr(follow, "Sentinel", FakeSentinel)
    assert follow.connect(parse(data)) == "master client"
    assert calls["sentinels"][2] == ("r3.example.org", 26379)
    assert calls["sentinel_kwargs"]["username"] == "watcher"
    assert calls["sentinel_kwargs"]["password"] == "s3"
    assert calls["service"] == "beamline"
    assert calls["options"]["decode_responses"] is True


def test_entries_delivered_again_after_a_failover_change_nothing(server, tmp_path):
    r = client(server)
    data = example(tmp_path)
    data["reader"].update(block_ms=10, consumer="test")
    config = parse(data)
    f = Follower(client(server), config, EntryLog(config.log_directory))
    f.step()
    r.xadd(STREAM, REQUESTED)
    r.xadd(STREAM, flat("running"))
    r.xadd(STREAM, flat("success"))
    f.step()
    # The new master never got the group's last position: everything comes again.
    r.xgroup_setid(STREAM, config.group, id="0")
    f.step()
    f.log.close()
    records = logged(tmp_path)
    assert [x.get("redelivered", False) for x in records] == [False] * 3 + [True] * 3
    assert {x["no_signal"] for x in records[3:]} == {
        "already logged; delivered again (after a failover or a crash before XACK)"
    }
    assert len(f.memory) == 0  # the requested entry did not reopen the collection


def test_restart_recognises_entries_it_logged_before(server, tmp_path):
    r = client(server)
    data = example(tmp_path)
    data["reader"].update(block_ms=10, consumer="test")
    config = parse(data)
    first = Follower(client(server), config, EntryLog(config.log_directory))
    first.step()
    r.xadd(STREAM, REQUESTED)
    first.step()
    first.log.close()
    r.xgroup_setid(STREAM, config.group, id="0")

    again = Follower(client(server), config, EntryLog(config.log_directory))
    now = datetime.now(UTC)
    again.recall(entrylog.read(config.log_directory, now - timedelta(days=2), now))
    again.step()
    again.log.close()
    assert logged(tmp_path)[-1]["redelivered"] is True


def test_run_reconnects_after_losing_the_master(server, tmp_path, monkeypatch):
    import redis as redis_module

    r = client(server)
    r.xadd(STREAM, entry())
    f, _ = follower(server, tmp_path, start="all")
    monkeypatch.setattr("rapd3_necat.sender.follow.MAX_BACKOFF_S", 0.01)
    real_step, failures = f.step, []

    def step():
        if not failures:
            failures.append(1)
            raise redis_module.ConnectionError("The previous master is now a slave")
        real_step()

    f.step = step
    stop = threading.Event()
    thread = threading.Thread(target=f.run, args=(stop,))
    thread.start()
    for _ in range(300):
        if f.entries_logged:
            break
        stop.wait(0.01)
    stop.set()
    thread.join(timeout=5)
    assert failures == [1] and f.entries_logged == 1


def test_run_goes_on_after_the_beamlines_redis_refuses_it(server, tmp_path, monkeypatch):
    """A server that became a replica, or a new master that lacks this user's rights,
    answers with a refusal, not a lost connection: the sender used to stop on it."""
    r = client(server)
    r.xadd(STREAM, entry())
    f, _ = follower(server, tmp_path, start="all")
    monkeypatch.setattr("rapd3_necat.sender.follow.MAX_BACKOFF_S", 0.01)
    real_step, refusals = f.step, []

    def step():
        if not refusals:
            refusals.append(1)
            raise redis.exceptions.NoPermissionError("no permissions to run 'xreadgroup'")
        real_step()

    f.step = step
    stop = threading.Event()
    thread = threading.Thread(target=f.run, args=(stop,))
    thread.start()
    for _ in range(300):
        if f.entries_logged:
            break
        stop.wait(0.01)
    stop.set()
    thread.join(timeout=5)
    assert refusals == [1] and f.entries_logged == 1


# Multipoint records: one detector series per point, each its own dataset (ADR 0017).
# The entries' shape is the controls' (series ids and names made up).


def point(status, series=None, index=None, **extra) -> dict[str, str]:
    fields = flat(status, action="multipoint", record_id="mp01", **extra)
    if series is not None:
        fields["series_unique_id"] = series
    if index is not None:
        fields["arm_index"] = str(index)
    return fields


MP_REQUESTED = point("requested", sample_name="xtal_9", directory="/data/proj", num_frames="900")


def master(path: Path, series: str) -> Path:
    """A minimal NXmx master holding the detector's series id."""
    import h5py

    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as f:
        f["entry/instrument/detector/detectorSpecific/series_unique_id"] = series.encode()
    return path


def walk(config, entries, earlier=None):
    """Interpret entries in order, carrying values as the follower's memory does."""
    from rapd3_necat.sender.records import RecordMemory

    memory = RecordMemory()
    readings = []
    for n, fields in enumerate(entries):
        before, started = memory.earlier("mp01")
        reading = interpret(
            config, config.streams[0], f"{n}-0", fields, earlier=before, started=started
        )
        memory.remember("mp01", reading.values, reading.state)
        readings.append(reading)
    return readings


def test_each_point_is_its_own_dataset_when_the_controls_name_its_file(tmp_path):
    config = parse(example(tmp_path))
    files = {"S1": "/data/proj/xtal_9_p1.nxs", "S2": "/data/proj/xtal_9_p2.nxs"}
    readings = walk(
        config,
        [
            MP_REQUESTED,
            point("preparing"),
            point("armed", "S1", 0, master_file=files["S1"]),
            point("running", "S1"),
            point("armed", "S2", 1, master_file=files["S2"]),
            point("running", "S2"),
            point("success", "S2"),
        ],
    )
    bodies = [r.signal["body"] if r.signal else r.no_signal for r in readings]
    assert bodies[1] == "state 'preparing' needs no signal"
    assert bodies[2] == "state 'armed' needs no signal"
    anticipated = bodies[0]
    assert anticipated["state"] == "anticipated" and "files" not in anticipated
    assert "source_ids" not in anticipated  # its first series fulfils it, by sender_ref
    assert readings[0].problems == []
    # A point that ends when the next is armed keeps its own series id, not the next's.
    assert all(b["series_unique_id"] == b["source_ids"]["detector"] for b in bodies[3:])
    assert "series_unique_id" not in anticipated
    states = [(b["state"], b["source_ids"], b["files"], b["point"]) for b in bodies[3:]]
    assert states == [
        ("started", {"detector": "S1"}, ["proj/xtal_9_p1.nxs"], 0),
        ("complete", {"detector": "S1"}, ["proj/xtal_9_p1.nxs"], 0),  # S2 armed: S1 ended
        ("started", {"detector": "S2"}, ["proj/xtal_9_p2.nxs"], 1),
        ("complete", {"detector": "S2"}, ["proj/xtal_9_p2.nxs"], 1),
    ]
    for body in bodies[3:]:
        assert body["sender_ref"] == "mp01" and body["kind"] == "run"
        assert body["expected_frames"] == 900  # each point is a full sweep


def test_an_error_on_a_later_point_leaves_the_earlier_ones_complete(tmp_path):
    config = parse(example(tmp_path))
    readings = walk(
        config,
        [
            MP_REQUESTED,
            point("armed", "S1", 0, master_file="/data/proj/a.nxs"),
            point("running", "S1"),
            point("armed", "S2", 1, master_file="/data/proj/b.nxs"),
            point("running", "S2"),
            point("error", "S2"),
        ],
    )
    ends = [(r.signal["body"]["state"], r.signal["body"]["source_ids"]) for r in readings[3::2]]
    assert ends == [("complete", {"detector": "S1"}), ("aborted", {"detector": "S2"})]


def test_without_a_file_name_a_point_is_found_by_its_series_id(tmp_path):
    data = example(tmp_path)
    data["storage"].update(root=str(tmp_path), stat_files=True)
    config = parse(data)
    directory = tmp_path / "proj"
    master(directory / "xtal_9_q1.nxs", "S1")
    master(directory / "other_q1.nxs", "S1")  # not matched by the search
    requested = dict(MP_REQUESTED, directory=str(directory))
    readings = walk(
        config,
        [
            requested,
            point("armed", "S1", 0),
            point("running", "S1"),
            point("armed", "S2", 1),
            point("running", "S2"),
            point("success", "S2"),
        ],
    )
    assert readings[2].no_signal == "master file of series S1 not known until written"
    first = readings[3].signal["body"]
    assert (first["state"], first["files"]) == ("complete", ["proj/xtal_9_q1.nxs"])
    assert "modified" in first
    assert readings[3].problems == ["no frames written"]
    last = readings[5]
    assert last.signal is None and last.no_signal == "waiting for the master file of series S2"
    assert (
        last.waiting.series_unique_id == "S2" and last.waiting.search == f"{directory}/xtal_9_*.nxs"
    )
    assert last.state == "complete"


def mp_follower(server, tmp_path, target=None):
    data = example(tmp_path)
    data["reader"].update(block_ms=10, consumer="test")
    data["storage"].update(root=str(tmp_path), stat_files=True)
    data["series"]["search_for_s"] = 60
    config = parse(data)
    f = Follower(client(server), config, EntryLog(config.log_directory), target=target)
    f.step()  # waiting for the stream
    return f


def mp_entries(directory):
    return [
        dict(MP_REQUESTED, directory=str(directory)),
        point("armed", "S1", 0),
        point("running", "S1"),
        point("success", "S1"),
    ]


def test_a_held_signal_is_sent_once_its_file_is_written(server, tmp_path):
    from rapd3.bus import LocalBus

    bus = LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")
    r = client(server)
    f = mp_follower(server, tmp_path, bus)
    directory = tmp_path / "proj"
    ids = [r.xadd(STREAM, e) for e in mp_entries(directory)]
    f.step()
    assert len(f.waiting) == 1
    assert r.xpending(STREAM, "rapd3-sender")["pending"] == 0  # acknowledged while held
    f.step()
    assert len(f.waiting) == 1  # not written yet
    master(directory / "xtal_9_q1.nxs", "S1")
    f.step()
    f.log.close()
    assert f.waiting == {}
    sent = bus.entries("signals")
    assert [m.body["state"] for m in sent] == ["anticipated", "complete"]
    assert sent[1].msg_id == message_id(STREAM, ids[3])
    assert sent[1].body["files"] == ["proj/xtal_9_q1.nxs"]
    records = logged(tmp_path)
    assert "waiting" in records[3] and records[4]["held"] and records[4]["id"] == ids[3]
    assert records[4]["sent"] == sent[1].entry_id


def test_a_held_signal_is_given_up_when_its_time_is_past(server, tmp_path):
    r = client(server)
    f = mp_follower(server, tmp_path)
    for e in mp_entries(tmp_path / "proj"):
        r.xadd(STREAM, e)
    f.step()
    f.look_again(datetime.now(UTC) + timedelta(seconds=61))
    f.log.close()
    assert f.waiting == {}
    last = logged(tmp_path)[-1]
    assert last["held"] and "signal" not in last
    assert last["no_signal"].startswith("master file of series S1 not found in ")


def test_a_held_signal_is_held_again_after_a_restart(server, tmp_path):
    r = client(server)
    f = mp_follower(server, tmp_path)
    for e in mp_entries(tmp_path / "proj"):
        r.xadd(STREAM, e)
    f.step()
    f.log.close()
    again = mp_follower(server, tmp_path)
    again.recall(logged(tmp_path))
    assert [h.series_unique_id for h in again.waiting.values()] == ["S1"]
    master(tmp_path / "proj" / "xtal_9_q1.nxs", "S1")
    again.look_again()
    again.log.close()
    third = mp_follower(server, tmp_path)
    third.recall(logged(tmp_path))
    assert third.waiting == {}  # sent before this restart


def test_series_actions_need_the_series_id_field(tmp_path):
    data = example(tmp_path)
    del data["fields"]["series_unique_id"]
    with pytest.raises(ConfigError, match="series_unique_id"):
        parse(data)


def test_the_hub_makes_a_dataset_per_point_and_the_first_fulfils_the_anticipation(
    server, tmp_path, mongo_database
):
    from rapd3.bus import LocalBus
    from rapd3.hub import Hub, open_store
    from rapd3.hub.dispatch import Dispatcher

    bus = LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")
    r = client(server)
    f = mp_follower(server, tmp_path, bus)
    for e in [
        MP_REQUESTED,
        point("armed", "S1", 0, master_file=f"{tmp_path}/proj/a_1.nxs"),
        point("running", "S1"),
        point("armed", "S2", 1, master_file=f"{tmp_path}/proj/a_2.nxs"),
        point("running", "S2"),
        point("success", "S2"),
    ]:
        r.xadd(STREAM, e)
    f.step()
    f.log.close()
    hub = Hub(open_store())
    Dispatcher(hub, bus, storages={"results": tmp_path}).tick()
    datasets = sorted(hub.datasets(), key=lambda d: d.meta["point"])
    assert [(d.source, d.source_dataset_id, d.state) for d in datasets] == [
        ("beamline-a:detector", "S1", "complete"),
        ("beamline-a:detector", "S2", "complete"),
    ]
    assert [d.locations[0].key for d in datasets] == ["proj/a_1.nxs", "proj/a_2.nxs"]
    assert {d.meta["sender_ref"] for d in datasets} == {"mp01"}
    assert "anticipated_at" in datasets[0].meta and "anticipated_at" not in datasets[1].meta
    assert hub.anticipations() == []


# The entry that says a series' files are written (ADR 0020).


FILES = {"ready": "files_ready", "timeout": "files_timeout", "error": "files_error", "wait_s": 180}


class Told:
    """A sender told of files, its beamline's stream, and the signals it sent."""

    def __init__(self, server, tmp_path):
        from rapd3.bus import LocalBus

        self.server, self.tmp_path = server, tmp_path
        self.r = client(server)
        self.bus = LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")
        self.start()

    def start(self):
        data = example(self.tmp_path)
        data["files"] = FILES
        data["reader"].update(block_ms=10, consumer="test")
        config = parse(data)
        self.f = Follower(
            client(self.server), config, EntryLog(config.log_directory), target=self.bus
        )
        self.f.step()

    def restart(self):
        self.f.log.close()
        records = logged(self.tmp_path)
        self.start()
        self.f.recall(records)

    def say(self, *entries):
        for e in entries:
            self.r.xadd(STREAM, e)
        self.f.step()

    def ended(self) -> list[tuple]:
        """The closing signals sent: state, series, file."""
        return [
            (m.body["state"], m.body["series_unique_id"], m.body["files"][0])
            for m in self.bus.entries("signals")
            if m.body["state"] in ("complete", "aborted")
        ]


@pytest.fixture
def told(server, tmp_path):
    made = Told(server, tmp_path)
    yield made
    made.f.log.close()


RUN = (REQUESTED, flat("armed", series_unique_id="S1"), flat("running", series_unique_id="S1"))
RUN_END = flat("success", series_unique_id="S1")


def files(status, series="S1", make=flat, **extra):
    return make(status, **{"series_unique_id": series, **extra})


def test_a_run_is_complete_when_its_files_are_written_under_the_name_given(told):
    told.say(*RUN, RUN_END)
    assert told.ended() == [] and len(told.f.waiting) == 1
    assert told.r.xpending(STREAM, "rapd3-sender")["pending"] == 0  # acknowledged while held
    told.say(files("files_ready", master_file="/data/project_x/other_name.nxs"))
    assert told.ended() == [("complete", "S1", "project_x/other_name.nxs")]
    last = told.bus.entries("signals")[-1].body
    assert last["expected_frames"] == 900 and last["source_ids"] == {"controls": "0123abcd"}
    assert told.f.waiting == {} and len(told.f.memory) == 0  # the entry starts no new record


def test_a_points_files_may_be_written_after_the_next_point_has_started(told):
    told.say(
        MP_REQUESTED,
        point("armed", "S1", 0),
        point("running", "S1"),
        point("armed", "S2", 1),  # ends S1
        point("running", "S2"),
    )
    assert told.ended() == []
    told.say(files("files_ready", "S1", point0, master_file="/data/proj/xtal_9_p1.nxs"))
    # S2 is still being collected: the entry on S1 does not end it.
    assert told.ended() == [("complete", "S1", "proj/xtal_9_p1.nxs")] and not told.f.waiting
    told.say(point("success", "S2"))
    assert len(told.ended()) == 1
    told.say(files("files_ready", "S2", point0, master_file="/data/proj/xtal_9_p2.nxs"))
    assert told.ended()[1:] == [("complete", "S2", "proj/xtal_9_p2.nxs")]
    points = [m.body.get("point") for m in told.bus.entries("signals")]
    assert points == [None, 0, 1]


def point0(status, **fields):
    return point(status, fields.pop("series_unique_id"), **fields)


def test_a_points_files_may_be_written_before_the_next_point_is_armed(told):
    told.say(MP_REQUESTED, point("armed", "S1", 0), point("running", "S1"))
    told.say(files("files_ready", "S1", point0, master_file="/data/proj/xtal_9_p1.nxs"))
    assert told.ended() == []  # nothing yet says the point has ended
    told.restart()
    told.say(point("armed", "S2", 1))
    assert told.ended() == [("complete", "S1", "proj/xtal_9_p1.nxs")] and not told.f.waiting


def test_late_files_fall_back_on_the_expected_name_and_are_sent_once(told):
    told.say(*RUN, RUN_END, files("files_timeout"))
    assert told.ended() == [("complete", "S1", "project_x/xtal_7_master.h5")]
    told.say(files("files_ready", master_file="/data/project_x/xtal_7_master.h5"))
    assert len(told.ended()) == 1


def test_files_never_heard_of_are_given_up_after_the_wait(told):
    told.say(*RUN, RUN_END)
    told.f.look_again(datetime.now(UTC) + timedelta(seconds=170))
    assert told.ended() == []
    told.f.look_again(datetime.now(UTC) + timedelta(seconds=190))
    assert told.ended() == [("complete", "S1", "project_x/xtal_7_master.h5")]
    assert not told.f.waiting
    assert "not announced in time" in logged(told.tmp_path)[-1]["notes"][0]


def test_a_points_files_never_heard_of_are_looked_for(told):
    told.say(*mp_entries("/nowhere"))
    told.f.look_again(datetime.now(UTC) + timedelta(seconds=190))
    (held,) = told.f.waiting.values()
    assert not held.for_files and held.search == "/nowhere/xtal_9_*.nxs"
    told.say(files("files_ready", "S1", point0, master_file="/data/proj/late.nxs"))
    assert told.ended() == [("complete", "S1", "proj/late.nxs")] and not told.f.waiting


def test_files_that_failed_end_the_collection_aborted_with_the_reason(told):
    data = example(told.tmp_path)
    reason = data["fields"]["reason"]
    told.say(*RUN, RUN_END, files("files_error", **{reason: "ERROR-missing"}))
    (_, _, last) = told.bus.entries("signals")
    assert last.body["state"] == "aborted"
    assert last.body["reason"] == "files not written: ERROR-missing"


def test_a_runs_end_that_could_not_be_sent_is_sent_when_its_files_entry_is_read_again(told):
    told.say(*RUN, RUN_END)
    told.f.target = Flaky(told.bus)  # rapd3's Redis is away as the files are announced
    with pytest.raises(redis.ConnectionError):
        told.say(files("files_ready", master_file="/data/project_x/other_name.nxs"))
    assert told.ended() == [] and len(told.f.waiting) == 1  # not sent, so still held
    told.f.drain_pending()  # as `run` does after a send that failed
    assert told.ended() == [("complete", "S1", "project_x/other_name.nxs")]
    assert told.f.waiting == {}
    assert told.r.xpending(STREAM, "rapd3-sender")["pending"] == 0


def test_run_goes_on_after_a_signal_could_not_be_sent(server, tmp_path):
    from rapd3.bus import LocalBus

    bus = LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")
    f = sending(server, tmp_path, Flaky(bus))
    client(server).xadd(STREAM, REQUESTED)
    stop = threading.Event()
    thread = threading.Thread(target=f.run, args=(stop,))
    thread.start()
    for _ in range(500):
        if f.signals_sent:
            break
        stop.wait(0.01)
    stop.set()
    thread.join(timeout=5)
    f.log.close()
    assert [m.body["state"] for m in bus.entries("signals")] == ["anticipated"]
    assert client(server).xpending(STREAM, "rapd3-sender")["pending"] == 0


class Moves:
    """rapd3's message layer behind Sentinel: a new master lacks what the old one took."""

    def __init__(self, bus):
        self.bus, self.failures, self.at, self.fails = bus, 0, ("a", 6379), 0

    def master(self):
        return self.at

    def add(self, *args, **kw):
        if self.fails:
            self.fails -= 1
            raise redis.ConnectionError("rapd3's Redis is away")
        return self.bus.add(*args, **kw)

    def __getattr__(self, name):
        return getattr(self.bus, name)


@pytest.fixture
def moving(told, monkeypatch):
    monkeypatch.setattr("rapd3_necat.sender.follow.ASK_MASTER_S", 0)
    told.f.target = Moves(told.bus)
    assert told.f.resend_lost() == 0
    return told


def states(told) -> list[str]:
    return [m.body["state"] for m in told.bus.entries("signals")]


def test_a_new_master_is_sent_the_last_signals_again_in_order_and_once(moving):
    moving.say(*RUN)
    assert moving.f.resend_lost() == 0
    moving.f.target.at = None  # the Sentinels cannot say: nothing is known to be lost
    assert moving.f.resend_lost() == 0
    moving.f.target.at = ("b", 6379)
    assert moving.f.resend_lost() == 2
    assert moving.f.resend_lost() == 0
    assert states(moving) == ["anticipated", "started"] * 2
    first, second, *again = [m.msg_id for m in moving.bus.entries("signals")]
    assert again == [first, second]  # the ids they had
    assert moving.f.signals_sent == 2


def test_signals_are_sent_again_after_a_lost_connection_to_the_same_master(moving):
    moving.say(*RUN)
    moving.f.target.failures += 1
    assert (moving.f.resend_lost(), moving.f.resend_lost()) == (2, 0)


def test_signals_are_sent_once_more_when_the_change_has_settled(moving, monkeypatch):
    moving.say(*RUN)
    monkeypatch.setattr("rapd3_necat.sender.follow.SETTLE_S", 0)
    moving.f.target.at = ("b", 6379)
    assert [moving.f.resend_lost() for _ in range(3)] == [2, 2, 0]


def test_signals_that_could_not_be_sent_again_are_still_owed(moving):
    moving.say(*RUN)
    moving.f.target.at, moving.f.target.fails = ("b", 6379), 1
    with pytest.raises(redis.ConnectionError):
        moving.f.resend_lost()
    assert moving.f.resend_lost() == 2


def test_only_the_last_minutes_signals_are_sent_again(moving, monkeypatch):
    moving.say(*RUN)
    monkeypatch.setattr("rapd3_necat.sender.follow.RESEND_S", 0)
    moving.f.target.at = ("b", 6379)
    assert moving.f.resend_lost() == 0


def test_signals_sent_again_change_nothing_at_the_hub(moving, tmp_path, mongo_database):
    from rapd3.hub import Hub, open_store
    from rapd3.hub.dispatch import Dispatcher

    hub = Hub(open_store())
    dispatcher = Dispatcher(hub, moving.bus, storages={"results": tmp_path})
    ready = files("files_ready", master_file="/data/project_x/a.nxs")
    moving.say(*RUN, RUN_END, ready)
    dispatcher.tick()
    before = hub.datasets(), hub.event_head()
    assert [d.state for d in before[0]] == ["complete"]
    moving.f.target.at = ("b", 6379)
    assert moving.f.resend_lost() == 3
    dispatcher.tick()
    assert (hub.datasets(), hub.event_head()) == before
    assert hub.anticipations() == []


def test_a_signal_held_for_its_files_is_held_again_after_a_restart(told):
    told.say(*RUN, RUN_END)
    told.restart()
    assert [h.for_files for h in told.f.waiting.values()] == [True]
    told.say(files("files_ready", master_file="/data/project_x/xtal_7.nxs"))
    assert told.ended() == [("complete", "S1", "project_x/xtal_7.nxs")]
    told.restart()
    assert not told.f.waiting  # settled before this restart


def test_a_restart_between_points_forgets_nothing_of_the_record(told):
    told.say(MP_REQUESTED, point("armed", "S1", 0), point("running", "S1"), point("armed", "S2", 1))
    told.restart()
    told.say(point("running", "S2"), point("success", "S2"))
    ready = "files_ready"
    told.say(files(ready, "S2", point0, master_file="/data/proj/p2.nxs"))
    told.say(files(ready, "S1", point0, master_file="/data/proj/p1.nxs"))
    assert told.ended() == [("complete", "S2", "proj/p2.nxs"), ("complete", "S1", "proj/p1.nxs")]
    assert told.bus.entries("signals")[1].body["expected_frames"] == 900


def test_the_files_of_a_collection_that_gives_no_signal_give_none(told):
    raster = {"action": "raster", "series_unique_id": "S9"}
    told.say(flat("requested") | raster, flat("success") | raster)
    told.say(flat("files_ready", master_file="/data/r.nxs") | raster)
    assert told.bus.entries("signals") == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"files": {"timeout": "late"}}, "needs ready"),
        ({"files": FILES | {"when": 1}}, "unknown keys"),
        ({"files": FILES | {"error": "files_ready"}}, "different statuses"),
    ],
)
def test_bad_files_settings_are_refused(tmp_path, change, message):
    with pytest.raises(ConfigError, match=message):
        parse(example(tmp_path) | change)


def test_the_examples_files_settings_load():
    assert load(EXAMPLE).files.outcome("files_ready") == "ready"


# The heartbeat, for the hub's page on what runs where


def test_the_sender_says_where_it_runs_and_what_it_follows(told):
    told.say(*RUN, RUN_END)
    told.f.beat()
    beat = json.loads(told.bus.get_key("sender:hb"))
    assert beat["host"] and beat["pid"] and beat["problem"] is None
    assert beat["details"]["follows"] == STREAM
    assert beat["details"]["since it started"] == "4 entries, 2 signals"
    assert beat["details"]["collections held for their files"] == "1"
    told.f.beat("cannot reach the beamline's Redis")  # too soon to say again
    assert json.loads(told.bus.get_key("sender:hb")) == beat


def test_a_heartbeat_rapd3s_redis_cannot_take_is_tried_once_and_left_a_while(told):
    """It is only shown: reading the beamline's streams must not wait on it."""

    class Away:
        prefix = "rapd3:t:"
        asked: list = []

        def set_key(self, key, value, **options):
            self.asked.append(options)
            raise redis.ConnectionError("rapd3's Redis is away")

    told.f.target = Away()
    for _ in range(3):
        told.f._beaten = None  # as if its few seconds had passed
        told.f.beat()
    assert Away.asked == [{"once": True}]
    told.f.target = told.bus


def test_a_sender_that_may_not_set_its_heartbeat_goes_on(told):
    class Refuses:
        prefix = "rapd3:t:"
        asked = 0

        def set_key(self, *a, **kw):
            self.asked += 1
            raise redis.exceptions.NoPermissionError("no")

    told.f.target = Refuses()
    for _ in range(3):
        told.f._beaten = None
        told.f.beat()
    assert told.f.target.asked == 1
    told.f.target = told.bus
