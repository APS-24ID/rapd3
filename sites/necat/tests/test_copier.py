"""The copier, on scratch directories and a throwaway hub with made-up results."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import tomllib
from pathlib import Path

import pytest
import uvicorn

from rapd3.bus import LocalBus, open_bus
from rapd3.hub import Hub, open_store
from rapd3.hub.api import make_app
from rapd3.hub.client import HubClient
from rapd3.hub.dispatch import Dispatcher
from rapd3.hub.models import Job, Result
from rapd3.ids import new_id
from rapd3_necat import cli
from rapd3_necat.copier import command, folders, follow
from rapd3_necat.copier.config import ConfigError, load, parse
from rapd3_necat.copier.folders import NotYet, Refused, file_names, look, place, write
from rapd3_necat.copier.follow import Copier, OtherLog
from rapd3_necat.copier.hub import Hub as HubReader
from rapd3_necat.copier.hub import HubAway
from rapd3_necat.copier.state import State

SITE_PACKAGE = Path(__file__).resolve().parents[1]
EXAMPLE = SITE_PACKAGE / "examples" / "copier.toml"
AT = "2026-12-12T10:20:30.123+00:00"
KEY = "some_lab/1234A/data/lysozyme/lyso_1.nxs"
RUN = "process/lysozyme/lyso_1/rapd"


def example(tmp_path) -> dict:
    data = tomllib.loads(EXAMPLE.read_text())
    data["copier"] |= {"enabled": True, "state": str(tmp_path / "state")}
    data["storage"][0]["root"] = str(tmp_path / "data")
    del data["rapd3"]["password_file"]
    return data


@pytest.fixture
def config(tmp_path):
    return parse(example(tmp_path))


@pytest.fixture
def session(tmp_path) -> Path:
    """A session as the site makes it, with its results folder."""
    folder = tmp_path / "data" / "some_lab" / "1234A"
    (folder / "process").mkdir(parents=True)
    (folder / "data" / "lysozyme").mkdir(parents=True)
    return folder


@pytest.fixture
def storage(config):
    return config.storages["beamline-a-data"]


def everything(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


# The site file


def test_the_example_site_file_loads_and_is_switched_off():
    config = load(EXAMPLE)
    assert config.enabled is False
    assert config.storages["beamline-a-data"].data == ("*", "*", "data")
    assert config.questions == {"reduce", "fit-ligand"}


def test_a_site_file_that_does_not_say_is_switched_off(tmp_path):
    data = example(tmp_path)
    del data["copier"]["enabled"]
    assert parse(data).enabled is False


@pytest.mark.parametrize(
    ("table", "key", "value", "says"),
    [
        ("copier", "enable", True, "unknown keys"),
        ("copier", "enabled", "yes", "true or false"),
        ("copier", "under", "../rapd", "plain relative path"),
        ("rapd3", "url", "http://redis", "url"),
    ],
)
def test_wrong_settings_are_refused(tmp_path, table, key, value, says):
    data = example(tmp_path)
    data[table][key] = value
    with pytest.raises(ConfigError, match=says):
        parse(data)


@pytest.mark.parametrize(
    ("key", "value"),
    [("root", "/"), ("root", "data"), ("data", "/x"), ("results", ".."), ("results", "a/b")],
)
def test_wrong_storage_is_refused(tmp_path, key, value):
    data = example(tmp_path)
    data["storage"][0][key] = value
    with pytest.raises(ConfigError):
        parse(data)


# Where a result goes


def test_a_results_folder_mirrors_its_datas(storage):
    def at(key):
        return place(storage, key, ("rapd",), "mxi-reduce", AT).path()

    root = f"{storage.root}/some_lab/1234A/process"
    assert at(KEY) == f"{root}/lysozyme/lyso_1/rapd/mxi-reduce_20261212-102030"
    # directly in the data folder, deeper in it, and a master named as some detectors do
    assert at("some_lab/1234A/data/x.nxs").startswith(f"{root}/x/rapd/")
    assert at("some_lab/1234A/data/a/b/x_1_master.h5").startswith(f"{root}/a/b/x_1/rapd/")


@pytest.mark.parametrize(
    "key",
    [
        "/some_lab/1234A/data/x.nxs",
        "some_lab/1234A/data/../../../other/1A/data/x.nxs",
        "../1234A/data/x.nxs",
        "some_lab/1234A/data//x.nxs",
        "some_lab/1234A/data/a\nb/x.nxs",
        "some_lab/1234A/data",
        "some_lab/1234A/scratch/x.nxs",
        "elsewhere/x.nxs",
    ],
)
def test_a_path_that_is_not_a_sessions_data_is_refused(storage, key):
    with pytest.raises(Refused):
        place(storage, key, ("rapd",), "mxi-reduce", AT)


@pytest.mark.parametrize("name", ["../x.mtz", "a/b.mtz", ".hidden", "a\nb"])
def test_a_file_name_that_could_lead_elsewhere_is_refused(name):
    with pytest.raises(Refused):
        file_names("run", [{"name": name}])


# Writing one


CONTENT = {"merged.mtz": b"merged" * 1000, "mxi.log": b"finished\n"}


def refs(content=CONTENT) -> list[dict]:
    return [
        {
            "role": "log" if name.endswith("log") else "merged",
            "name": name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
        }
        for name, data in content.items()
    ]


def put(storage, result_id="a" * 24, *, fetch=lambda n: [CONTENT[n]], files=None, key=KEY):
    where = place(storage, key, ("rapd",), "mxi-reduce", AT)
    return write(where, {"result_id": result_id}, files or refs(), fetch)


def test_a_result_is_written_whole_with_its_checksums(session, storage):
    folder, there = put(storage)
    folder = Path(folder)
    assert not there
    assert folder == session / RUN / "mxi-reduce_20261212-102030"
    assert everything(folder) == [
        "SHA256SUMS",
        "lyso_1_merged.mtz",
        "lyso_1_mxi.log",
        "rapd3.json",
    ]
    assert (folder / "lyso_1_merged.mtz").read_bytes() == CONTENT["merged.mtz"]
    for line in (folder / "SHA256SUMS").read_text().splitlines():
        sha, name = line.split("  ")
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == sha
    assert folder.stat().st_mode & 0o777 == 0o750
    assert (folder / "lyso_1_mxi.log").stat().st_mode & 0o777 == 0o640
    assert os.listdir(folder.parent) == [folder.name]  # nothing left beside it


def test_a_result_written_already_is_left_as_it_is(session, storage):
    first, _ = put(storage)

    def fetch(name):
        raise AssertionError("fetched again")

    assert put(storage, fetch=fetch) == (first, True)


def test_nothing_shows_until_every_file_is_checked(session, storage):
    seen = []

    def fetch(name):
        seen.append(os.listdir(session / RUN))
        yield CONTENT[name]

    put(storage, fetch=fetch)
    assert seen == [[f".rapd3-{'a' * 24}.partial"]] * 2


@pytest.mark.parametrize("sent", [b"other!" * 1000, b"merged", b"merged" * 1001])
def test_a_file_that_is_not_the_recorded_one_is_never_shown(session, storage, sent):
    with pytest.raises(NotYet):
        put(storage, fetch=lambda n: [sent if n == "merged.mtz" else CONTENT[n]])
    assert everything(session / RUN) == []


def test_what_a_crash_left_is_cleared_but_nothing_else(session, storage):
    partial = session / RUN / f".rapd3-{'a' * 24}.partial"
    partial.mkdir(parents=True)
    (partial / "lyso_1_merged.mtz").write_bytes(b"half")
    put(storage)
    assert not partial.exists()
    # one with something in it the copier does not write is not touched
    other = session / RUN / f".rapd3-{'b' * 24}.partial"
    other.mkdir()
    (other / "notes.txt").write_text("mine")
    with pytest.raises(NotYet):
        put(storage, "b" * 24)
    assert (other / "notes.txt").read_text() == "mine"


def test_a_name_already_taken_is_left_and_another_used(session, storage):
    taken = session / RUN / "mxi-reduce_20261212-102030"
    taken.mkdir(parents=True)
    (taken / "lyso_1_merged.mtz").write_text("mine")
    folder, _ = put(storage)
    assert folder == f"{taken}_{'a' * 24}"
    assert (taken / "lyso_1_merged.mtz").read_text() == "mine"
    assert everything(taken) == ["lyso_1_merged.mtz"]
    # found again after a restart, by its own id
    assert put(storage) == (folder, True)


def test_two_results_that_finished_together_each_get_a_folder(session, storage):
    assert put(storage, "a" * 24)[0] != put(storage, "b" * 24)[0]
    assert len(os.listdir(session / RUN)) == 2


@pytest.mark.parametrize("at", ["process", "process/lysozyme", "process/lysozyme/lyso_1/rapd"])
def test_a_link_on_the_way_is_refused(tmp_path, session, storage, at):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = session / at
    if link.exists():
        link.rmdir()
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside)
    with pytest.raises(Refused, match="link"):
        put(storage)
    assert everything(outside) == []


def test_a_link_in_place_of_the_unfinished_folder_is_refused(tmp_path, session, storage):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "lyso_1_merged.mtz").write_text("mine")
    (session / RUN).mkdir(parents=True)
    (session / RUN / f".rapd3-{'a' * 24}.partial").symlink_to(outside)
    with pytest.raises(Refused):
        put(storage)
    assert (outside / "lyso_1_merged.mtz").read_text() == "mine"


def test_a_link_with_the_results_name_is_left(tmp_path, session, storage):
    outside = tmp_path / "outside"
    outside.mkdir()
    (session / RUN).mkdir(parents=True)
    (session / RUN / "mxi-reduce_20261212-102030").symlink_to(outside)
    folder, _ = put(storage)
    assert folder.endswith("a" * 24)
    assert everything(outside) == []


def test_a_missing_session_is_waited_for_and_never_made(tmp_path, storage):
    """As when the storage is not mounted and its mount point is empty."""
    storage.root.mkdir()
    with pytest.raises(NotYet, match="mounted"):
        put(storage)
    assert everything(storage.root) == []


def test_looking_writes_nothing(session, storage):
    where = place(storage, KEY, ("rapd",), "mxi-reduce", AT)
    before = everything(session)
    assert look(where, "a" * 24) == (where.path(), False)
    assert everything(session) == before
    put(storage)
    assert look(where, "a" * 24) == (where.path(), True)


# With a hub


class Site:
    """A throwaway hub, its events on a message layer, and results made up by hand."""

    def __init__(self, tmp_path, config, bus):
        self.config, self.bus, self.tmp_path = config, bus, tmp_path
        self.hub = Hub(open_store())
        self.results = tmp_path / "results"
        self.results.mkdir()
        Dispatcher(self.hub, bus, storages={})  # puts each event on the stream
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server = None
        self.up()
        self.client = HubClient(f"http://127.0.0.1:{self.port}")
        self.copiers = []

    def up(self):
        app = make_app(self.hub, storages={"results": self.results}, site=None)
        self.server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning")
        )
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)

    def down(self):
        self.server.should_exit = True
        self.thread.join(10)

    def result(self, run="lyso_1", *, question="reduce", outcome="succeeded", key=None, **more):
        """A finished job with a result, recorded as the hub does; the result's id."""
        dataset, _ = self.hub.add_dataset(
            storage=more.get("storage", "beamline-a-data"),
            key=key or f"some_lab/1234A/data/lysozyme/{run}.nxs",
        )
        result_id, job_id = new_id(), new_id()
        held = []
        for ref in refs():
            path = self.results / result_id / ref["name"]
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(CONTENT[ref["name"]])
            where = {
                "kind": "storage",
                "storage": "results",
                "path": f"{result_id}/{ref['name']}",
            }
            held.append(ref | {"format": "any", "where": where})
        record_hash = hashlib.sha256(result_id.encode()).hexdigest()
        document = {"result_id": result_id, "record_hash": record_hash, "files": held}
        now = self.hub.clock()
        job = Job(
            id=job_id,
            dataset_id=dataset.id,
            question=question,
            pipeline="mxi-reduce",
            state=outcome,
            queued_at=now,
            time_limit_s=60,
            result_id=result_id,
            attempt=1,
        )

        def record(tx):
            tx.insert(job)
            tx.insert(
                Result(
                    id=result_id,
                    job_id=job_id,
                    attempt=1,
                    dataset_id=dataset.id,
                    question=question,
                    outcome=outcome,
                    record_hash=record_hash,
                    created=now,
                    document=document,
                )
            )
            self.hub._event(tx, "job.finished", job=job, outcome=outcome, result_id=result_id)

        self.hub._write(record)
        return result_id

    def copier(self, *, dry_run=False, bus=None) -> Copier:
        """A copier as one just started, on the state the last one left."""
        self.config.state.mkdir(exist_ok=True)
        state = State(":memory:" if dry_run else self.config.state / command.STATE)
        made = Copier(self.config, bus or self.bus, HubReader(self.client), state, dry_run=dry_run)
        self.copiers.append(made)
        return made

    def copied(self) -> list[str]:
        """The ids of the results in users' folders."""
        found = (self.tmp_path / "data").rglob("rapd3.json")
        return sorted(json.loads(p.read_text())["result_id"] for p in found)


@pytest.fixture
def site(tmp_path, config, session, mongo_database, monkeypatch):
    monkeypatch.setattr(follow, "BLOCK_S", 0.0)
    made = Site(tmp_path, config, LocalBus(tmp_path / "bus.db"))
    yield made
    made.down()
    for copier in made.copiers:
        copier.state.close()


def step(copier, times=1):
    for _ in range(times):
        copier.step(threading.Event(), block_s=0)


def test_each_finished_result_is_copied_once(site, session):
    copier = site.copier()
    step(copier)
    a, b = site.result("lyso_1"), site.result("lyso_2", outcome="negative")
    step(copier, 2)
    assert site.copied() == sorted([a, b])
    about = json.loads(next(session.rglob("lyso_1/rapd/*/rapd3.json")).read_text())
    assert (
        about["result_id"] == a and about["record_hash"] == hashlib.sha256(a.encode()).hexdigest()
    )
    assert about["data"] == "some_lab/1234A/data/lysozyme/lyso_1.nxs"
    assert site.bus.pending(site.config.group, "events") == []


def test_the_first_start_copies_nothing_from_before(site):
    site.result()
    copier = site.copier()
    step(copier, 2)
    after = site.result("lyso_2")
    step(copier)
    assert site.copied() == [after]


def test_a_question_not_asked_for_is_not_copied(site):
    copier = site.copier()
    step(copier)
    site.result(question="characterise")
    step(copier)
    assert site.copied() == [] and copier.state.counts() == {}


def test_a_restart_misses_and_repeats_nothing(site):
    step(site.copier())
    ids = [site.result(f"lyso_{i}") for i in range(3)]
    # Stopped after reading the stream, before keeping or acknowledging anything
    delivered = site.bus.read(site.config.group, "gone", ["events"])
    assert delivered
    copier = site.copier()
    step(copier)
    assert site.copied() == sorted(ids)
    assert site.bus.pending(site.config.group, "events") == []
    # Stopped after a folder was put in place, before that was kept
    copier.state.db.execute("UPDATE results SET state = 'waiting'")
    copier = site.copier()
    step(copier)
    assert site.copied() == sorted(ids)
    assert copier.state.counts() == {"copied": 3}


def test_events_the_stream_let_go_are_read_from_the_hub(site, monkeypatch):
    monkeypatch.setattr("rapd3_necat.copier.hub.EVENTS", 2)
    copier = site.copier()
    step(copier)
    ids = [site.result(f"lyso_{i}") for i in range(3)]
    site.bus.trim_older("events", -10)
    assert site.bus.entries("events") == []
    ids.append(site.result("lyso_3"))  # with the copier running: a gap in the numbers
    step(copier)
    assert site.copied() == sorted(ids)
    ids.append(site.result("lyso_4"))
    site.bus.trim_older("events", -10)  # and with it stopped, nothing on the stream
    step(site.copier())
    assert site.copied() == sorted(ids)


def test_a_result_that_cannot_be_copied_holds_up_no_other(site, session):
    copier = site.copier()
    step(copier)
    bad, good = site.result("lyso_1"), site.result("lyso_2")
    (site.results / bad / "merged.mtz").write_bytes(b"damaged")
    other = site.result(key="other_lab/99B/data/x/x_1.nxs")  # its session is not there
    step(copier)
    assert site.copied() == [good]
    waiting = {r["result_id"]: r for r in copier.state.not_copied()}
    assert set(waiting) == {bad, other}
    assert "does not match" in waiting[bad]["reason"]
    step(copier)  # not due yet
    assert waiting[bad]["tries"] == copier.state.not_copied()[0]["tries"] == 1
    # both mended, and due
    (site.results / bad / "merged.mtz").write_bytes(CONTENT["merged.mtz"])
    (site.config.storages["beamline-a-data"].root / "other_lab/99B/process").mkdir(parents=True)
    copier.state.db.execute("UPDATE results SET next_try = 0")
    step(copier)
    assert site.copied() == sorted([bad, good, other])


def test_waits_grow_and_a_result_is_given_up_after_its_time(site, monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(follow.time, "time", lambda: now[0])
    copier = site.copier()
    step(copier)
    result = site.result(key="other_lab/99B/data/x/x_1.nxs")
    waits = []
    while copier.state.counts() != {"given up": 1}:
        step(copier)
        [row] = copier.state.not_copied()
        if row["state"] == "waiting":
            waits.append(row["next_try"] - now[0])
            now[0] = row["next_try"]
    assert waits[:3] == [60, 120, 240] and max(waits) == 3600
    assert sum(waits) == pytest.approx(30 * 86400, abs=3600)
    assert copier.state.retry([result]) == 1
    assert copier.state.counts() == {"waiting": 1}


def test_a_dataset_outside_the_storage_is_refused(site, tmp_path):
    copier = site.copier()
    step(copier)
    site.result(key="some_lab/1234A/data/../../../../outside/x.nxs")
    site.result(storage="another")
    good = site.result()
    step(copier)
    assert copier.state.counts() == {"refused": 2, "copied": 1}
    assert site.copied() == [good]


def test_a_hub_that_goes_away_delays_and_loses_nothing(site):
    copier = site.copier()
    step(copier)
    a = site.result("lyso_1")
    site.down()
    step(copier)
    assert site.copied() == []
    [row] = copier.state.not_copied()
    assert row["tries"] == 0  # not the result's own fault
    b = site.result("lyso_2")
    site.up()
    step(copier)  # it waits before asking again
    assert site.copied() == []
    copier._hub_after = 0
    copier.state.db.execute("UPDATE results SET next_try = 0")
    step(copier)
    assert site.copied() == sorted([a, b])


def test_starting_with_the_hub_away_waits_for_it(site):
    step(site.copier())
    site.down()
    a = site.result()
    copier = site.copier()
    step(copier)
    assert not copier.started
    site.up()
    copier._hub_after = 0
    step(copier)
    assert site.copied() == [a]


def test_a_hub_away_while_events_are_missing_is_asked_only_now_and_then(site, monkeypatch):
    copier = site.copier()
    step(copier)
    a = site.result("lyso_1")
    site.bus.trim_older("events", -10)
    b = site.result("lyso_2")
    asked = []

    def events(after):
        asked.append(after)
        raise HubAway("away")

    monkeypatch.setattr(copier.hub, "events", events)
    step(copier, 3)
    assert len(asked) == 1
    monkeypatch.undo()
    copier._hub_after = 0
    step(copier)
    assert site.copied() == sorted([a, b])


def test_a_message_layer_that_fails_does_not_stop_the_copying(site, monkeypatch):
    copier = site.copier()
    step(copier)
    a = site.result()
    monkeypatch.setattr(copier, "copy_due", lambda stop: None)
    step(copier)  # taken, not copied
    monkeypatch.undo()

    def away(*_, **__):
        raise ConnectionError("no Redis")

    monkeypatch.setattr(copier.bus, "read", away)
    step(copier)
    assert site.copied() == [a]


def test_another_hubs_state_is_not_used(site):
    copier = site.copier()
    step(copier)
    copier.state.take(1000)
    with pytest.raises(OtherLog):
        step(site.copier())


def test_a_dry_run_says_what_it_would_write_and_writes_nothing(site, session, caplog):
    result = site.result()  # from before it started
    before = everything(session)
    copier = site.copier(dry_run=True)
    with caplog.at_level("INFO"):
        step(copier, 2)
    assert everything(session) == before
    assert f"result {result}: would make {session / RUN}/mxi-reduce_" in caplog.text
    assert caplog.text.count("would make") == 1
    assert "lyso_1_merged.mtz" in caplog.text
    # the real copier's place in the stream is untouched
    assert len(site.bus.read(site.config.group, "x", ["events"])) == len(site.bus.entries("events"))


def test_an_unauthorised_copier_waits(site):
    reader = HubReader(site.client)
    reader._get("/health")
    with pytest.raises(NotYet, match="404"):
        reader.result("0" * 24)
    site.down()
    with pytest.raises(HubAway):
        reader.head()
    site.up()


# The command


def site_file(tmp_path, *, enabled, url="redis://127.0.0.1:1/0", hub="http://127.0.0.1:1"):
    text = EXAMPLE.read_text()
    for old, new in (
        ("enabled = false", f"enabled = {str(enabled).lower()}"),
        ("~/rapd3-copier", str(tmp_path / "state")),
        ('root = "/data"', f'root = "{tmp_path / "data"}"'),
        ("rediss://rapd3-redis.example.org:6379/0", url),
        ("https://hub.example.org:8000", hub),
        ("~/.config/rapd3/redis-rapd3-example-copier.password", str(tmp_path / "password")),
    ):
        assert old in text
        text = text.replace(old, new)
    path = tmp_path / "copier.toml"
    path.write_text(text)
    (tmp_path / "password").write_text("s3cret")
    (tmp_path / "password").chmod(0o600)
    return path


def test_switched_off_it_does_nothing(tmp_path, capsys):
    path = site_file(tmp_path, enabled=False)
    assert cli.main(["copier", "follow", "--site", str(path)]) == 0
    assert "switched off" in capsys.readouterr().out
    assert not (tmp_path / "state").exists()


def test_status_and_retry(tmp_path, capsys):
    path = site_file(tmp_path, enabled=True)
    assert cli.main(["copier", "status", "--site", str(path)]) == 2
    (tmp_path / "state").mkdir()
    state = State(tmp_path / "state" / command.STATE)
    state.take(7, [{"result_id": "r1", "seq": 6}, {"result_id": "r2", "seq": 7}])
    state.ended("r1", "copied", folder="/x")
    state.ended("r2", "refused", reason="a link on the way")
    assert cli.main(["copier", "status", "--site", str(path)]) == 1
    out = capsys.readouterr().out
    assert "1 copied, 1 refused" in out and "r2  refused  a link on the way" in out
    assert cli.main(["copier", "retry", "--site", str(path)]) == 0
    assert state.counts() == {"copied": 1, "waiting": 1}
    state.close()


def test_only_one_copier_runs_on_a_state(config):
    with (
        command._state(config, False),
        pytest.raises(ConfigError, match="another copier"),
        command._state(config, False),
    ):
        pass


@pytest.fixture
def redis_port(tmp_path):
    exe = shutil.which("redis-server")
    if exe is None:
        pytest.skip("redis-server is not installed")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    args = [exe, "--port", str(port), "--bind", "127.0.0.1", "--save", "", "--dir", str(tmp_path)]
    server = subprocess.Popen(args, stdout=subprocess.DEVNULL)
    yield port
    server.terminate()
    server.wait(30)


def test_the_command_copies_through_redis_as_the_user_the_readme_gives(
    tmp_path, config, session, mongo_database, redis_port, monkeypatch
):
    """The whole command, with a Redis user made by the README's own line."""
    import redis

    admin = redis.Redis(port=redis_port, decode_responses=True)
    for _ in range(200):
        try:
            admin.ping()
            break
        except redis.ConnectionError:
            time.sleep(0.02)
    [line] = [
        line
        for line in (SITE_PACKAGE / "README.md").read_text().splitlines()
        if line.startswith("ACL SETUSER rapd3-SITE-copier")
    ]
    words = line.replace("SITE", "example").replace("PASSWORD", "s3cret").split()
    if int(admin.info("server")["redis_version"].split(".")[0]) < 8:
        words.remove("+client|setinfo")  # 7.0 refuses it, as the README says
    admin.execute_command(*words)

    # The hub's own connection makes the stream, as the hub does with its first event.
    hub_bus = open_bus(
        local=tmp_path / "x", redis=f"redis://127.0.0.1:{redis_port}/0", site="example"
    )
    site = Site(tmp_path, config, hub_bus)
    path = site_file(
        tmp_path,
        enabled=True,
        url=f"redis://127.0.0.1:{redis_port}/0",
        hub=f"http://127.0.0.1:{site.port}",
    )
    args = cli.build_parser().parse_args(["copier", "follow", "--site", str(path)])
    stop, codes = threading.Event(), []
    umask = os.umask(0o022)
    thread = threading.Thread(target=lambda: codes.append(command.run_follow(args, stop)))
    try:
        thread.start()
        state = tmp_path / "state" / command.STATE
        deadline = time.monotonic() + 20
        while not (state.exists() and State(state).seq is not None):
            assert time.monotonic() < deadline and thread.is_alive()
            time.sleep(0.05)
        result = site.result()
        while site.copied() != [result]:
            assert time.monotonic() < deadline and thread.is_alive()
            time.sleep(0.05)
    finally:
        stop.set()
        thread.join(20)
        os.umask(umask)
        site.down()
    assert codes == [0]
    [group] = admin.xinfo_groups("rapd3:example:events")
    assert (group["name"], group["pending"]) == ("rapd3-copier", 0)
    user = redis.Redis(port=redis_port, username="rapd3-example-copier", password="s3cret")
    for refused in (("XADD", "rapd3:example:events", "*", "a", "b"), ("KEYS", "*")):
        with pytest.raises(redis.exceptions.NoPermissionError):
            user.execute_command(*refused)


def test_folder_module_makes_no_owner_or_mode_changes():
    """A chmod by an account outside the folder's group would drop its set-group-id bit."""
    text = Path(folders.__file__).read_text()
    assert "chmod(" not in text and "chown(" not in text
