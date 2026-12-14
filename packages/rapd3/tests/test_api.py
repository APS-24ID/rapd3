import hashlib
import io
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from rapd3.bus import LocalBus
from rapd3.contract import ledger
from rapd3.hub import FINAL, Hub, open_store
from rapd3.hub.api import make_app
from rapd3.hub.client import HubClient, HubError
from rapd3.hub.command import follow
from rapd3.hub.dispatch import Dispatcher
from rapd3.worker import Worker

STUB_RUN = [sys.executable, str(Path(__file__).with_name("stub_run.py"))]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _finder(stub):
    def find(name):
        if name != "stub-reduce":
            raise LookupError(f"no pipeline {name!r}")
        return stub

    return find


class Place:
    """A whole single-machine rapd3, in threads: hub, dispatch, HTTP, and workers."""

    def __init__(self, tmp_path, stub):
        self.stub = stub
        self.hub = Hub(open_store(tmp_path / "store.db"), pipelines=_finder(stub))
        self.bus = LocalBus(tmp_path / "bus.db")
        self.results, self.files = tmp_path / "results", tmp_path / "files"
        storages = {"results": self.results}
        self.dispatcher = Dispatcher(
            self.hub, self.bus, storages=storages, files_root=self.files, expiry_s=2
        )
        self.stop = threading.Event()
        self.threads = [
            threading.Thread(
                target=self.dispatcher.serve,
                args=(self.stop,),
                kwargs={"block_s": 0.05},
                daemon=True,
            )
        ]
        port = _free_port()
        self.server = uvicorn.Server(
            uvicorn.Config(
                make_app(self.hub, storages=storages, files_root=self.files),
                host="127.0.0.1",
                port=port,
                log_level="warning",
            )
        )
        self.url = f"http://127.0.0.1:{port}"
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.02)
        self.threads[0].start()
        self.client = HubClient(self.url)

    def worker(self, name="w1", *, upload=False):
        token = self.client.add_worker(name)["token"]
        worker = Worker(
            name,
            LocalBus(self.bus.path),
            results_root=self.results,
            command=STUB_RUN,
            heartbeat_s=0.2,
            expiry_s=2,
            resend_s=1,
            available=lambda: ["stub-reduce"],
            find=_finder(self.stub),
            upload_to=HubClient(self.url, token=token) if upload else None,
        )
        thread = threading.Thread(target=worker.serve, args=(self.stop,), daemon=True)
        thread.start()
        self.threads.append(thread)
        return token

    def queue(self, nxmx, **settings):
        dataset = self.client.add_dataset(storage="local", key=str(nxmx), first=1, last=5)
        return self.client.queue_job(
            pipeline="stub-reduce", dataset_id=dataset["dataset_id"], settings=settings
        )

    def wait(self, job_id, test=lambda j: j["state"] in FINAL, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.client.job(job_id)
            if test(job):
                return job
            time.sleep(0.05)
        raise AssertionError(f"timed out: {self.client.job(job_id)}")

    def close(self):
        self.stop.set()
        for t in self.threads:
            t.join(20)
        self.server.should_exit = True
        self.client.close()


@pytest.fixture
def place(tmp_path, stub):
    p = Place(tmp_path, stub)
    yield p
    p.close()


def test_health_and_the_openapi_description(place):
    assert place.client.health()["ok"] is True
    paths = httpx.get(f"{place.url}/openapi.json").json()["paths"]
    assert {
        "/jobs",
        "/jobs/{job_id}",
        "/results/{result_id}",
        "/events/stream",
        "/jobs/{job_id}/{attempt}/files/{name}",
    } <= set(paths)


def test_jobs_are_queued_read_and_refused_with_reasons(place, nxmx):
    job = place.queue(nxmx)
    assert job["state"] == "queued" and job["question"] == "reduce"
    assert place.client.job(job["job_id"])["job_id"] == job["job_id"]
    with pytest.raises(HubError, match="^422: stub-reduce: nope"):
        place.client.queue_job(pipeline="stub-reduce", settings={"nope": 1})
    with pytest.raises(HubError, match="^422: no pipeline"):
        place.client.queue_job(pipeline="no-such")
    with pytest.raises(HubError, match="^404: no job"):
        place.client.job("0" * 24)
    assert place.client.cancel(job["job_id"], "not needed")["state"] == "cancelled"
    with pytest.raises(HubError, match="^409:"):
        place.client.cancel(job["job_id"], "again")
    listed = httpx.get(f"{place.url}/jobs", params={"state": "cancelled"}).json()
    assert [j["job_id"] for j in listed] == [job["job_id"]]


def test_process_follows_a_job_live_to_its_result(place, nxmx):
    place.worker()
    job = place.queue(nxmx)
    out = io.StringIO()
    assert follow(place.client, job["job_id"], out=out) == 0
    lines = [line for line in out.getvalue().splitlines() if "waiting:" not in line]
    assert lines[0].endswith("queued") and "started on w1 (attempt 1)" in lines[1]
    assert "index done: 90% indexed" in lines[2]
    assert "succeeded: P 21 21 21" in lines[-2] and lines[-1].strip().startswith("result ")
    result_id = place.client.job(job["job_id"])["result_id"]
    document = place.client.result(result_id)
    head = httpx.get(f"{place.url}/ledger/head").json()
    entries = ledger.read(Path(place.hub.sessions.kw["bind"].url.database))
    assert head == {"seq": 1, "entry_hash": entries[0].entry_hash}
    assert entries[0].record_hash == document["record_hash"]


def test_the_event_stream_resumes_from_the_last_event_seen(place, nxmx):
    for _ in range(3):
        place.queue(nxmx)
    events = place.client.events(after=0)
    assert [next(events)["seq"] for _ in range(4)] == [1, 2, 3, 4]
    with httpx.stream("GET", f"{place.url}/events/stream", headers={"Last-Event-ID": "2"}) as r:
        lines = r.iter_lines()
        first = next(line for line in lines if line.startswith("id:"))
    assert first == "id: 3"
    paged = httpx.get(f"{place.url}/events", params={"after": 2, "limit": 2}).json()
    assert [e["seq"] for e in paged] == [3, 4]


def test_a_worker_that_cannot_reach_the_results_location_uploads_its_files(place, nxmx):
    place.worker(upload=True)
    job = place.queue(nxmx)
    done = place.wait(job["job_id"])
    assert done["state"] == "succeeded", done["reason"]
    document = place.client.result(done["result_id"])
    assert {f["where"]["kind"] for f in document["files"]} == {"hub"}
    merged = next(f for f in document["files"] if f["role"] == "merged")
    assert merged["where"]["url"] == f"jobs/{job['job_id']}/1/files/merged.mtz"
    assert (place.files / f"{job['job_id']}.1" / "merged.mtz").is_file()
    got = httpx.get(f"{place.url}/results/{done['result_id']}/files/merged.mtz")
    assert got.status_code == 200 and hashlib.sha256(got.content).hexdigest() == merged["sha256"]


def test_uploads_need_the_token_of_the_worker_holding_the_job(place, nxmx):
    job = place.queue(nxmx)
    token = place.client.add_worker("w9")["token"]
    url = f"{place.url}/jobs/{job['job_id']}/1/files/merged.mtz"
    assert httpx.put(url, content=b"x").status_code == 401
    bad = httpx.put(url, content=b"x", headers={"Authorization": "Bearer nonsense"})
    assert bad.status_code == 401
    held_by_none = httpx.put(url, content=b"x", headers={"Authorization": f"Bearer {token}"})
    assert held_by_none.status_code == 403
    place.hub.start_job(job["job_id"], "w9")
    ok = httpx.put(url, content=b"x", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 201 and ok.json()["size"] == 1
    sneaky = httpx.put(
        f"{place.url}/jobs/{job['job_id']}/1/files/..%2Fstore.db",
        content=b"x",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert sneaky.status_code in (404, 422)
    place.client.add_worker("w9")  # a new token replaces the old one
    again = httpx.put(url, content=b"x", headers={"Authorization": f"Bearer {token}"})
    assert again.status_code == 401


def test_files_sent_to_the_hub_are_verified_from_its_folder(place, nxmx):
    from rapd3.contract.verify import OK, verify

    place.worker(upload=True)
    done = place.wait(place.queue(nxmx)["job_id"])
    document = place.client.result(done["result_id"])
    without = verify(document)
    assert any("on the hub (--hub-files)" in c.what for c in without.checks)
    checked = verify(document, hub_files=place.files)
    assert sum(c.what.endswith("sha256") and c.status == OK for c in checked.checks) >= 3
    assert checked.failed is False


def test_worker_start_hands_the_upload_setting_to_the_worker(tmp_path):
    from rapd3.cli import build_parser
    from rapd3.hub.command import Place, _make_worker

    args = build_parser().parse_args(
        ["worker", "start", "up", "--upload", "--rank", "1", "--data", str(tmp_path)]
    )
    place = Place(args.data)
    client = HubClient("http://127.0.0.1:9")
    worker = _make_worker("up", place, LocalBus(tmp_path / "bus.db"), args, upload_to=client)
    assert worker.upload_to is client and worker.rank == 1


def test_process_shows_why_a_job_waits(place, nxmx):
    from rapd3.hub.command import describe_event

    job = place.queue(nxmx)
    events = place.client.events(job_id=job["job_id"])
    next(events)  # queued
    line = describe_event(next(events))
    assert line.endswith("waiting: the pool has no workers")


def test_verify_names_a_result_by_its_id_in_a_single_machine_folder(place, nxmx, capsys):
    from rapd3.cli import build_parser

    place.worker()
    job = place.wait(place.queue(nxmx)["job_id"])
    folder = place.results.parent

    def verify(*argv):
        args = build_parser().parse_args(["verify", *argv])
        return args.func(args)

    assert verify("--local", str(folder), job["result_id"]) == 0
    assert "verified" in capsys.readouterr().out
    assert verify("--local", str(folder), job["job_id"]) == 0  # a job id names its result
    assert verify(job["result_id"]) == 2
    assert "give --local DATA" in capsys.readouterr().err


def test_each_step_shows_what_it_found():
    from rapd3.hub.command import _figures

    index = {"extras": {"mxi.spots": 164173}, "processing": {"fraction_indexed": 0.977}}
    assert _figures(index, "index") == "164,173 spots, 98% indexed"
    integrate = {**index, "processing": {**index["processing"], "mosaicity": {"value": 0.0802}}}
    assert _figures(integrate, "integrate") == "mosaicity 0.080°"
    assert _figures(index) == "98% indexed"
