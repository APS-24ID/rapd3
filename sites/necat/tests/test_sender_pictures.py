"""The sender and the beamline's pictures of crystals (ADR 0024), with made-up entries."""

import json
import os

import fakeredis
import pytest

from rapd3.bus import LocalBus
from rapd3.picture import content_of
from rapd3_necat.sender.config import ConfigError, load, parse
from rapd3_necat.sender.entrylog import EntryLog
from rapd3_necat.sender.follow import Follower, TargetAway

STREAM = "beamline-a:collections"


def jpeg(width=918, height=768, filling=b"\0" * 2000) -> bytes:
    """The least that is a JPEG by its headers."""
    frame = b"\x08" + height.to_bytes(2) + width.to_bytes(2) + b"\x01\x01\x11\x00"
    return b"\xff\xd8\xff\xc0" + (len(frame) + 2).to_bytes(2) + frame + filling + b"\xff\xd9"


class Sender:
    def __init__(self, tmp_path, server):
        self.tmp, self.server = tmp_path, server
        self.data = tmp_path / "data"
        self.data.mkdir()
        self.r = fakeredis.FakeRedis(server=server, decode_responses=True)
        self.bus = LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")
        self.start()

    def site(self) -> dict:
        import tomllib
        from pathlib import Path

        example = Path(__file__).resolve().parents[1] / "examples" / "sender.toml"
        data = tomllib.loads(example.read_text())
        data["log"]["directory"] = str(self.tmp / "log")
        data["storage"]["root"] = str(self.data)
        data["reader"].update(block_ms=10, consumer="test")
        data["pictures"].update(tries=3, every_s=0)
        return data

    def start(self, target=None, **pictures):
        data = self.site()
        data["pictures"].update(pictures)
        if data["pictures"]["ready"] is None:  # the site file asks for no pictures
            del data["pictures"]
        config = parse(data)
        self.f = Follower(self.r, config, EntryLog(config.log_directory), target=target or self.bus)
        self.f.step()

    def log(self) -> list[dict]:
        self.f.log.sync()
        lines = [p.read_text().splitlines() for p in sorted((self.tmp / "log").glob("*.jsonl"))]
        return [json.loads(line) for day in lines for line in day]

    def restart(self, **pictures):
        records = self.log()
        self.f.log.close()
        self.start(**pictures)
        self.f.recall(records)

    def say(self, *entries):
        for e in entries:
            self.r.xadd(STREAM, e)
        self.f.step()

    def sent(self, type="signal.picture") -> list[dict]:
        return [m.body for m in self.bus.entries("signals") if m.type == type]


@pytest.fixture
def sender(tmp_path):
    made = Sender(tmp_path, fakeredis.FakeServer())
    yield made
    made.f.log.close()


def entry(status, record="r1", action="run", **extra) -> dict[str, str]:
    given = {"record_id": record, "status": status, "action": action, "session_id": "5" * 24}
    return {k: str(v) for k, v in (given | extra).items()}


def picture(sender, name="x_1.jpg", content=None, **extra) -> dict[str, str]:
    path = sender.data / name
    if content is not False:
        path.write_bytes(jpeg() if content is None else content)
    given = {
        "image_file": path,
        "taken_at": "2026-12-24T17:09:00.002Z",
        "mount_seq": 208,
        "omega": 223.0,
        "zoom": 1,
        "um_per_px_x": 2.5,
        "um_per_px_y": 2.6,
        "beam_x_px": 459.0,
        "beam_y_px": 384.0,
        "sample_x_um": 99.2,
        "sample_y_um": -1275.3,
        "sample_z_um": -0.9,
    }
    return entry("image_ready", **(given | extra))


def test_a_picture_is_sent_with_what_its_entry_says(sender):
    sender.say(picture(sender, dark=1))
    (body,) = sender.sent()
    assert content_of(body) == jpeg()
    kept = {k: v for k, v in body.items() if k not in ("content", "sha256")}
    assert kept == {
        "record_id": "r1",
        "beamline": "beamline-a",
        "session_id": "5" * 24,
        "action": "run",
        "kind": "run",
        "taken_at": "2026-12-24T17:09:00.002Z",
        "mount_seq": 208,
        "omega": 223.0,
        "zoom": 1.0,
        "um_per_px": [2.5, 2.6],
        "beam_px": [459.0, 384.0],
        "sample_um": [99.2, -1275.3, -0.9],
        "dark": True,
        "name": "x_1.jpg",
    }
    first, outcome = sender.log()
    assert first["picture"] == {"waiting": True} and "no_signal" not in first
    assert outcome["picture"]["bytes"] == len(jpeg())  # and not the picture itself
    assert "content" not in json.dumps(sender.log())


def test_an_entry_may_leave_out_all_but_the_record_and_the_file(sender):
    path = sender.data / "y.jpg"
    path.write_bytes(jpeg())
    fields = {"record_id": "r2", "status": "image_ready", "image_file": str(path), "omega": "?"}
    sender.say(fields)
    (body,) = sender.sent()
    assert set(body) == {"record_id", "beamline", "taken_at", "name", "content", "sha256"}
    assert body["taken_at"].endswith("+00:00")  # when the entry was written


@pytest.mark.parametrize("ready", ["image_ready", None])
@pytest.mark.parametrize("restarts", [False, True])
def test_a_picture_of_a_later_point_does_not_change_the_point_before_it(sender, ready, restarts):
    """The beamline sends a point's picture before it arms the point, whether or not the
    site file asks for pictures."""
    sender.restart(ready=ready)
    d = str(sender.data)
    point = lambda status, **x: entry(status, "mp", "multipoint", **x)  # noqa: E731
    shot = lambda n: picture(sender, f"p{n}.jpg", record="mp", action="multipoint", arm_index=n)  # noqa: E731
    sender.say(
        point("requested", directory=d, sample_name="x", num_frames=10, mount_seq=9),
        shot(0),
        point("armed", arm_index=0, series_unique_id="S0"),
        point("running", series_unique_id="S0"),
        shot(1),
    )
    if restarts:
        sender.restart(ready=ready)
    sender.say(
        point("armed", arm_index=1, series_unique_id="S1"),
        point("success", series_unique_id="S1"),
        point("files_ready", series_unique_id="S0", master_file=f"{d}/a.nxs"),
        point("files_ready", series_unique_id="S1", master_file=f"{d}/b.nxs"),
    )
    done = [b for b in sender.sent("signal.dataset") if b["state"] == "complete"]
    assert [(b["series_unique_id"], b["point"], b["mount_seq"]) for b in done] == [
        ("S0", 0, 9),
        ("S1", 1, 9),
    ]
    assert [b["point"] for b in sender.sent()] == ([0, 1] if ready else [])


def test_a_picture_after_its_records_end_leaves_nothing_remembered(sender):
    sender.say(picture(sender))
    assert len(sender.f.memory) == 0
    sender.restart()
    assert len(sender.f.memory) == 0 and not sender.f.pictures


def test_a_picture_of_a_kind_rapd3_does_not_record_is_sent_too(sender):
    sender.say(picture(sender, action="raster"))
    (body,) = sender.sent()
    assert body["action"] == "raster" and "kind" not in body


def test_an_unreadable_picture_is_tried_a_few_times_and_holds_nothing_up(sender):
    sender.say(
        picture(sender, "late.jpg", content=False),
        entry("running", directory="/d", sample_name="x"),
    )
    assert len(sender.sent("signal.dataset")) == 1  # its collection's signal went at once
    assert sender.r.xpending(STREAM, "rapd3-sender")["pending"] == 0
    assert sender.f.pictures and not sender.sent()
    (sender.data / "late.jpg").write_bytes(jpeg())
    sender.f.step()
    assert len(sender.sent()) == 1 and not sender.f.pictures

    sender.say(picture(sender, "never.jpg", content=False))
    sender.f.step()
    sender.f.step()
    assert not sender.f.pictures and sender.f.pictures_given_up == 1
    assert sender.log()[-1]["picture"] == {"given_up": "No such file or directory", "tries": 3}


def test_a_picture_waits_between_tries(sender):
    sender.f.log.close()
    sender.start(every_s=60)
    sender.say(picture(sender, "late.jpg", content=False))
    for _ in range(5):
        sender.f.step()
    assert next(iter(sender.f.pictures.values())).tries == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_picture_it_may_not_read_is_given_up_saying_so(sender):
    said = picture(sender)
    (sender.data / "x_1.jpg").chmod(0)
    sender.say(said)
    sender.f.step()
    sender.f.step()
    assert sender.log()[-1]["picture"]["given_up"] == "Permission denied"


def test_only_a_picture_under_the_storage_root_is_read(sender, tmp_path):
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(jpeg())
    (sender.data / "link.jpg").symlink_to(outside)
    (sender.data / "folder.jpg").mkdir()
    os.mkfifo(sender.data / "pipe.jpg")
    for path, why in (
        (outside, "not under the storage root"),
        (sender.data / ".." / "secret.jpg", "not under the storage root"),
        (sender.data / "link.jpg", "not under the storage root"),
        (sender.data / "folder.jpg", "directory"),
        (sender.data / "pipe.jpg", "not a file"),
    ):
        sender.say(picture(sender, "unused.jpg", image_file=path))
        sender.f.step()
        sender.f.step()
        assert why in sender.log()[-1]["picture"]["given_up"].lower(), path
    for name, content in (
        ("a", b"#!/bin/sh\n"),
        ("b", jpeg()[:-40]),
        ("c", b""),
        ("d", jpeg() + b"\0" * 2_000_000),
    ):
        sender.say(picture(sender, name, content=content))
    sender.f.step()
    sender.f.step()
    assert sender.sent() == [] and not sender.f.pictures


def test_a_picture_not_yet_sent_is_sent_after_a_restart_and_a_sent_one_is_not(sender):
    sender.say(picture(sender), picture(sender, "late.jpg", content=False, record="r2"))
    (sender.data / "late.jpg").write_bytes(jpeg())
    sender.restart()
    sender.f.step()
    assert [b["record_id"] for b in sender.sent()] == ["r1", "r2"]


def test_a_picture_that_could_not_be_sent_is_still_owed(sender):
    class Away:
        def __init__(self, bus):
            self.bus, self.away = bus, True

        def add(self, *args, **kw):
            import redis

            if self.away:
                raise redis.ConnectionError("away")
            return self.bus.add(*args, **kw)

    target = Away(sender.bus)
    sender.f.log.close()
    sender.start(target=target)
    with pytest.raises(TargetAway):
        sender.say(picture(sender))
    assert sender.r.xpending(STREAM, "rapd3-sender")["pending"] == 0
    target.away = False
    sender.f.step()
    assert len(sender.sent()) == 1
    assert [s["type"] for _, s in sender.f.recent] == ["signal.picture"]  # for a failover


def test_the_example_reads_pictures_and_without_the_section_none_are_sent(sender):
    from pathlib import Path

    example = load(Path(__file__).resolve().parents[1] / "examples" / "sender.toml")
    assert (example.pictures.ready, example.pictures.tries) == ("image_ready", 5)
    data = sender.site()
    data.pop("pictures")
    assert parse(data).pictures.ready is None


@pytest.mark.parametrize(
    "change, message",
    [
        ({"tries": 2}, "needs ready"),
        ({"ready": "files_ready"}, "is a status"),
        ({"ready": "x", "odd": 1}, "unknown keys"),
        ({"ready": "x", "fields": {"odd": "y"}}, "unknown keys"),
    ],
)
def test_bad_picture_settings_are_refused(sender, change, message):
    with pytest.raises(ConfigError, match=message):
        parse(sender.site() | {"pictures": change})


def test_pictures_need_a_storage_root(sender):
    data = sender.site()
    del data["storage"]["root"]
    with pytest.raises(ConfigError, match="root"):
        parse(data)
