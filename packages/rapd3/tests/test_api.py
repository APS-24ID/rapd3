import hashlib
import io
import json
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from rapd3.bus import LocalBus
from rapd3.hub import FINAL, Hub, open_store
from rapd3.hub.api import make_app
from rapd3.hub.client import HubClient, HubError
from rapd3.hub.command import follow, storage_for
from rapd3.hub.dispatch import Dispatcher
from rapd3.hub.store import remember, stored_ledger
from rapd3.planner import Planner
from rapd3.planner.dimple import DimpleAfterReduce
from rapd3.worker import Worker

STUB_RUN = [sys.executable, str(Path(__file__).with_name("stub_run.py"))]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _finder(stubs):
    def find(name):
        if name not in stubs:
            raise LookupError(f"no pipeline {name!r}")
        return stubs[name]

    return find


PROJECT = "6b1f80000000000000000aaa"


class Place:
    """A whole single-machine rapd3, in threads: hub, dispatch, HTTP, and workers."""

    def __init__(self, tmp_path, stubs):
        self.stubs = stubs
        self.hub = Hub(
            # a folder's database, as `rapd3 start` names it in store.json
            open_store(*remember(tmp_path, None, None)),
            pipelines=_finder(stubs),
            project_id=PROJECT,
        )
        self.planner = Planner(
            self.hub,
            {"dimple-after-reduce": DimpleAfterReduce},
            {"dimple-after-reduce": {"pipeline": "stub-fit"}},
        )
        self.bus = LocalBus(tmp_path / "bus.db")
        self.results, self.files = tmp_path / "results", tmp_path / "files"
        self.projects = tmp_path / "projects"
        self.site = tmp_path / "site"
        storages = {"results": self.results, "projects": self.projects}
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
                make_app(self.hub, storages=storages, files_root=self.files, site=self.site),
                host="127.0.0.1",
                port=port,
                log_level="warning",
            )
        )
        self.url = f"http://127.0.0.1:{port}"
        self.api = f"{self.url}/api/v1"
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.02)
        self.threads[0].start()
        self.client = HubClient(self.url)

    def worker(self, name="w1", *, upload=False, results=None, storage=None):
        token = self.client.add_worker(name)["token"]
        own = HubClient(self.url, token=token)
        worker = Worker(
            name,
            LocalBus(self.bus.path),
            results_root=results or self.results,
            storage=storage,
            command=STUB_RUN,
            heartbeat_s=0.2,
            expiry_s=2,
            resend_s=1,
            available=lambda: sorted(self.stubs),
            find=_finder(self.stubs),
            upload_to=own if upload else None,
            fetch_from=own,
        )
        thread = threading.Thread(target=worker.serve, args=(self.stop,), daemon=True)
        thread.start()
        self.threads.append(thread)
        return token

    def queue(self, nxmx, standard=False, **settings):
        dataset = self.client.add_dataset(storage="local", key=str(nxmx), first=1, last=5)
        return self.client.queue_job(
            pipeline="stub-reduce",
            dataset_id=dataset["dataset_id"],
            settings=settings,
            standard=standard,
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
def place(tmp_path, stubs):
    p = Place(tmp_path, stubs)
    yield p
    p.close()


def test_health_and_the_openapi_description(place):
    assert place.client.health()["ok"] is True
    paths = httpx.get(f"{place.api}/openapi.json").json()["paths"]
    assert {
        "/api/v1/datasets",
        "/api/v1/datasets/{dataset_id}/processing",
        "/api/v1/jobs",
        "/api/v1/jobs/{job_id}",
        "/api/v1/results/{result_id}",
        "/api/v1/events/stream",
        "/api/v1/jobs/{job_id}/{attempt}/files/{name}",
    } <= set(paths)
    # nothing outside /api/v1/: those addresses are the website's
    assert all(p.startswith("/api/v1/") for p in paths)
    assert httpx.get(f"{place.url}/health").headers["content-type"].startswith("text/html")
    assert httpx.get(f"{place.url}/api/health").status_code == 404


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
    listed = httpx.get(f"{place.api}/jobs", params={"state": "cancelled"}).json()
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
    head = httpx.get(f"{place.api}/ledger/head").json()
    entries = stored_ledger(place.hub.store)
    assert head == {"seq": 1, "entry_hash": entries[0].entry_hash}
    assert entries[0].record_hash == document["record_hash"]


def test_process_records_a_master_under_the_storage_whose_mount_holds_it(tmp_path):
    mount = tmp_path / "beamline"
    (mount / "group" / "x").mkdir(parents=True)
    master = mount / "group" / "x" / "x.nxs"
    master.touch()
    link = tmp_path / "data"
    link.symlink_to(mount)  # the path a user types may go through a link
    workers = [
        {"name": "w1", "ready": {"storage": {"local": "/", "beamline-data": str(link)}}},
        {"name": "w2", "ready": None},  # never said ready
    ]
    assert storage_for(link / "group" / "x" / "x.nxs", workers) == (
        "beamline-data",
        "group/x/x.nxs",
    )
    other = tmp_path / "elsewhere.h5"
    assert storage_for(other, workers) == ("local", str(other.resolve()))
    assert storage_for(other, []) == ("local", str(other.resolve()))


def test_the_event_stream_resumes_from_the_last_event_seen(place, nxmx):
    for _ in range(3):
        place.queue(nxmx)
    events = place.client.events(after=0)
    assert [next(events)["seq"] for _ in range(4)] == [1, 2, 3, 4]
    with httpx.stream("GET", f"{place.api}/events/stream", headers={"Last-Event-ID": "2"}) as r:
        lines = r.iter_lines()
        first = next(line for line in lines if line.startswith("id:"))
    assert first == "id: 3"
    paged = httpx.get(f"{place.api}/events", params={"after": 2, "limit": 2}).json()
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
    got = httpx.get(f"{place.api}/results/{done['result_id']}/files/merged.mtz")
    assert got.status_code == 200 and hashlib.sha256(got.content).hexdigest() == merged["sha256"]


def test_uploads_need_the_token_of_the_worker_holding_the_job(place, nxmx):
    job = place.queue(nxmx)
    token = place.client.add_worker("w9")["token"]
    url = f"{place.api}/jobs/{job['job_id']}/1/files/merged.mtz"
    assert httpx.put(url, content=b"x").status_code == 401
    bad = httpx.put(url, content=b"x", headers={"Authorization": "Bearer nonsense"})
    assert bad.status_code == 401
    held_by_none = httpx.put(url, content=b"x", headers={"Authorization": f"Bearer {token}"})
    assert held_by_none.status_code == 403
    place.hub.start_job(job["job_id"], "w9")
    ok = httpx.put(url, content=b"x", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 201 and ok.json()["size"] == 1
    sneaky = httpx.put(
        f"{place.api}/jobs/{job['job_id']}/1/files/..%2Fstore.db",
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
    free = {
        "free_set": {"kind": "reference", "file_name": "apo.mtz", "copied": 5467, "extended": 15955}
    }
    assert _figures(free, "free set") == (
        "apo.mtz: flags copied for 5,467 reflections, extended to 15,955"
    )
    free["free_set"] |= {"indexing": "reindexed", "reindexed": "-h,-l,-k"}
    assert _figures(free, "free set").endswith(", reindexed -h,-l,-k")


# Jobs given files besides images: a model, and another job's merged file


def _model(place, tmp_path, name="apo.cif", text="data_apo\n"):
    path = tmp_path / name
    path.write_text(text)
    return place.client.add_project_file(PROJECT, path, kind="model")


def _fit_inputs(job_id, name="apo.cif"):
    return [
        {"as": "merged", "kind": "result", "job_id": job_id, "role": "merged"},
        {"as": "model", "kind": "project_file", "project_id": PROJECT, "name": name},
    ]


def test_project_files_are_kept_and_never_changed(place, tmp_path):
    kept = _model(place, tmp_path)
    assert kept["new"] is True and kept["kind"] == "model" and kept["size"] == 9
    assert (place.projects / PROJECT / "apo.cif").read_text() == "data_apo\n"
    assert _model(place, tmp_path)["new"] is False  # the same file again: no change
    with pytest.raises(HubError, match="409: .*already has a different apo.cif"):
        _model(place, tmp_path, text="data_other\n")
    assert (place.projects / PROJECT / "apo.cif").read_text() == "data_apo\n"
    assert sorted(p.name for p in (place.projects / PROJECT).iterdir()) == ["apo.cif"]
    listed = httpx.get(f"{place.api}/projects/{PROJECT}/files").json()
    assert [f["name"] for f in listed] == ["apo.cif"]
    got = httpx.get(f"{place.api}/projects/{PROJECT}/files/apo.cif")
    assert got.text == "data_apo\n"
    bad = httpx.put(f"{place.api}/projects/not-an-id/files/apo.cif", content=b"x")
    assert bad.status_code == 422
    bad = httpx.put(f"{place.api}/projects/{PROJECT}/files/..%2Fx", content=b"x")
    assert bad.status_code in (404, 422)


def test_a_job_waits_for_the_job_whose_file_it_needs_and_then_runs_on_it(place, nxmx, tmp_path):
    from rapd3.contract.verify import verify

    _model(place, tmp_path)
    reduce = place.queue(nxmx)  # no worker yet: the fit job is queued before it ends
    fit = place.client.queue_job(pipeline="stub-fit", inputs=_fit_inputs(reduce["job_id"]))
    assert fit["waits_for"] == reduce["job_id"]
    assert fit["dataset_id"] == reduce["dataset_id"]
    assert fit["inputs"] == _fit_inputs(reduce["job_id"])
    place.worker(storage={"local": "/", "projects": str(place.projects)})
    done = place.wait(fit["job_id"], timeout=60)
    assert done["state"] == "succeeded", done
    reduced = place.client.job(reduce["job_id"])
    document = place.client.result(done["result_id"])
    p = document["provenance"]
    assert p["lineage"] == [reduce["job_id"]]
    merged = next(
        f for f in place.client.result(reduced["result_id"])["files"] if f["role"] == "merged"
    )
    assert p["inputs"][0]["sha256"] == merged["sha256"]
    assert p["inputs"][1] == {
        "kind": "project_file",
        "project_id": PROJECT,
        "name": "apo.cif",
        "sha256": hashlib.sha256(b"data_apo\n").hexdigest(),
    }
    given = _inputs_given(place, done)
    assert (place.results / reduce["dataset_id"] / f"{done['job_id']}.1").is_dir()  # its dataset's
    assert given["model"]["path"] == str(place.projects / PROJECT / "apo.cif")  # read in place
    v = verify(
        document,
        results={reduced["job_id"]: place.client.result(reduced["result_id"])},
        storages={"results": place.results},
        projects=place.projects,
        data=False,
    )
    assert not v.failed, v


def _inputs_given(place, job):
    found = list(place.results.rglob(f"{job['job_id']}.{job['attempt']}/inputs.json"))
    return json.loads(found[0].read_text())


def test_a_worker_that_cannot_read_an_input_fetches_it_from_the_hub(place, nxmx, tmp_path):
    _model(place, tmp_path)
    place.worker("near")
    reduce = place.wait(place.queue(nxmx)["job_id"])
    away = tmp_path / "away"
    place.worker("far", upload=True, results=away)
    place.hub.remove_worker("near")  # so the far worker gets the job
    fit = place.client.queue_job(pipeline="stub-fit", inputs=_fit_inputs(reduce["job_id"]))
    done = place.wait(fit["job_id"])
    assert done["state"] == "succeeded" and done["worker"] == "far", done
    given = json.loads(next(away.rglob("inputs.json")).read_text())
    for name in ("merged", "model"):
        assert ".inputs" in given[name]["path"]  # fetched, not read from the hub's folders
    assert given["model"]["size"] == 9


def test_only_the_worker_holding_a_job_fetches_its_inputs(place, nxmx, tmp_path):
    _model(place, tmp_path)
    token = place.client.add_worker("other")["token"]
    place.worker()
    reduce = place.wait(place.queue(nxmx)["job_id"])
    fit = place.client.queue_job(
        pipeline="stub-fit", inputs=_fit_inputs(reduce["job_id"]), settings={"mode": "good"}
    )
    url = f"{place.api}/jobs/{fit['job_id']}/inputs/model"
    assert httpx.get(url).status_code == 401
    assert httpx.get(url, headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert place.wait(fit["job_id"])["state"] == "succeeded"


def test_a_jobs_inputs_are_checked_when_it_is_queued(place, nxmx, tmp_path):
    _model(place, tmp_path)
    reduce = place.queue(nxmx)

    def refused(inputs, status, text):
        with pytest.raises(HubError, match=f"{status}: .*{text}"):
            place.client.queue_job(pipeline="stub-fit", inputs=inputs)

    good = _fit_inputs(reduce["job_id"])
    refused(good[:1], 422, "stub-fit needs model")
    refused([*good, {**good[0], "as": "extra"}], 422, "takes no input 'extra'")
    refused([{**good[0], "role": "unmerged"}, good[1]], 422, "is a result's merged")
    refused([good[0], {**good[1], "name": "missing.cif"}], 404, "no file 'missing.cif'")
    free = {"as": "free_set", "kind": "project_file", "project_id": PROJECT, "name": "x.mtz"}
    refused([*good, free], 404, "no file 'x.mtz'")  # optional, but if given it must exist
    _model(place, tmp_path, name="x.mtz")
    given = place.client.queue_job(pipeline="stub-fit", inputs=[*good, free])
    assert [i["as"] for i in given["inputs"]] == ["merged", "model", "free_set"]
    refused([{**good[0], "job_id": "6b1f80000000000000000bbb"}, good[1]], 404, "no job")
    place.client.cancel(reduce["job_id"], "not wanted")
    refused(good, 409, "has ended cancelled")


def test_a_job_waiting_on_one_that_fails_is_cancelled(place, nxmx, tmp_path):
    _model(place, tmp_path)
    reduce = place.queue(nxmx, mode="failed")
    fit = place.client.queue_job(pipeline="stub-fit", inputs=_fit_inputs(reduce["job_id"]))
    place.worker()
    done = place.wait(fit["job_id"])
    assert done["state"] == "cancelled"
    assert done["reason"] == f"the job it waits for, {reduce['job_id']}, ended failed"


# The planner: DIMPLE after every standard reduction of a project with a model


def _free_set(place, tmp_path, name="apo.mtz", goes_with="apo.cif"):
    path = tmp_path / name
    path.write_text("flags\n")
    return place.client.add_project_file(PROJECT, path, kind="free_set", goes_with=goes_with)


def test_a_standard_reduction_in_a_project_with_a_model_is_followed_by_dimple(
    place, nxmx, tmp_path
):
    _model(place, tmp_path, name="old.cif", text="data_old\n")
    _model(place, tmp_path)
    _free_set(place, tmp_path, "old.mtz", goes_with="old.cif")
    _free_set(place, tmp_path)
    reduce = place.queue(nxmx, standard=True)
    after = place.client.jobs(waits_for=reduce["job_id"])
    assert len(after) == 1
    fit = after[0]
    assert fit["pipeline"] == "stub-fit" and fit["dataset_id"] == reduce["dataset_id"]
    assert fit["requester"] == {"kind": "rule", "id": "dimple-after-reduce@1.1"}
    assert [(i["as"], i.get("name")) for i in fit["inputs"]] == [
        ("merged", None),
        ("model", "apo.cif"),  # the newest model, with the free set kept for it
        ("free_set", "apo.mtz"),
    ]
    place.worker(storage={"local": "/", "projects": str(place.projects)})
    done = place.wait(fit["job_id"])
    assert done["state"] == "succeeded", done
    request = place.client.result(done["result_id"])["provenance"]["request"]
    assert request["requester"] == {"kind": "rule", "id": "dimple-after-reduce@1.1"}
    # The dataset's processing, in one read: the reduction, marked as the one DIMPLE used
    seen = place.client.dataset_processing(reduce["dataset_id"])
    assert seen["dataset"]["dataset_id"] == reduce["dataset_id"]
    assert [j["job_id"] for j in seen["jobs"]] == [reduce["job_id"], fit["job_id"]]
    first, second = seen["jobs"]
    assert first["used_by"] == [fit["job_id"]] and second["used_by"] == []
    assert first["settings"] == {} and first["state"] == "succeeded"
    assert first["result"]["result_id"] == first["result_id"]
    assert first["result"]["question"] == "reduce" and first["result"]["outcome"] == "succeeded"
    assert first["result"]["space_group"] and first["waiting"] is None
    assert second["result"]["result_id"] == done["result_id"]
    assert first["result"]["r_free"] is None and 0 < second["result"]["r_free"] < 1
    # and as a row of a list, the same
    (row,) = httpx.get(f"{place.api}/processing").json()["datasets"]
    assert row == seen
    # and its events, oldest first, to show the steps that came before the page opened
    events = httpx.get(f"{place.api}/events", params={"dataset_id": reduce["dataset_id"]}).json()
    assert events and all(e["dataset_id"] == reduce["dataset_id"] for e in events)
    assert [e["seq"] for e in events] == sorted(e["seq"] for e in events)
    kinds = [e["kind"] for e in events if e["job_id"] == reduce["job_id"]]
    assert kinds[0] == "job.queued" and "job.step" in kinds and "job.finished" in kinds
    only_fit = httpx.get(f"{place.api}/events", params={"job_id": fit["job_id"]}).json()
    assert {e["job_id"] for e in only_fit} == {fit["job_id"]}
    after = httpx.get(
        f"{place.api}/events",
        params={"dataset_id": reduce["dataset_id"], "after": events[2]["seq"]},
    ).json()
    assert after == events[3:]


def test_dimple_is_not_proposed_without_a_model_or_for_another_reduction(place, nxmx, tmp_path):
    no_model = place.queue(nxmx, standard=True)
    assert place.client.jobs(waits_for=no_model["job_id"]) == []
    _model(place, tmp_path)
    extra = place.queue(nxmx)  # not the standard reduction
    assert place.client.jobs(waits_for=extra["job_id"]) == []
    events = [e["kind"] for e in httpx.get(f"{place.api}/events").json()]
    assert "rule.failed" not in events


def test_a_rule_that_fails_is_recorded_and_changes_nothing_else(place, nxmx, tmp_path):
    class Broken:
        name, version, listens = "broken", "0.1", ("job.queued",)
        Options = DimpleAfterReduce.Options

        def propose(self, event, view, options):
            raise RuntimeError("no idea")

    place.planner.rules.insert(0, (Broken(), Broken.Options()))
    _model(place, tmp_path)
    reduce = place.queue(nxmx, standard=True)
    assert len(place.client.jobs(waits_for=reduce["job_id"])) == 1  # the other rule ran
    failed = [e for e in httpx.get(f"{place.api}/events").json() if e["kind"] == "rule.failed"]
    assert len(failed) == 2  # on the reduction, and on the DIMPLE job the other proposed
    assert {e["rule"] for e in failed} == {"broken"}
    assert failed[0]["error"] == "RuntimeError: no idea"
    assert failed[0]["dataset_id"] == reduce["dataset_id"]


def test_a_free_set_names_the_model_it_is_kept_for(place, tmp_path):
    with pytest.raises(HubError, match="404: .*no file 'apo.cif'"):
        _free_set(place, tmp_path)
    _model(place, tmp_path)
    assert _free_set(place, tmp_path)["goes_with"] == "apo.cif"
    assert _free_set(place, tmp_path)["new"] is False
    _model(place, tmp_path, name="other.cif")
    with pytest.raises(HubError, match="409: .*kept in project .* for apo.cif"):
        _free_set(place, tmp_path, goes_with="other.cif")


def test_process_with_a_model_keeps_it_and_shows_the_job_the_rule_adds(
    place, nxmx, tmp_path, capsys
):
    from rapd3.cli import main

    data = tmp_path / "rapd3-data"
    data.mkdir()
    (data / "project.id").write_text(PROJECT + "\n")
    model = tmp_path / "apo.cif"
    model.write_text("data_apo\n")
    free = tmp_path / "apo-refined.mtz"
    free.write_text("flags\n")
    common = ["--data", str(data), "--hub", place.url]
    code = main(
        [
            "process",
            str(nxmx),
            "--pipeline",
            "stub-reduce",
            "--model",
            str(model),
            "--free-set",
            str(free),
            "--no-follow",
            *common,
        ]
    )
    out = capsys.readouterr().out.splitlines()
    assert code == 0, out
    assert out[0] == f"apo.cif with the free set of apo-refined.mtz: kept in project {PROJECT}"
    assert "queued: stub-reduce on x_master.h5" in out[1]
    assert out[2].endswith(
        "queued by dimple-after-reduce@1.1: stub-fit with apo.cif and apo-refined.mtz, "
        "once it succeeds"
    )
    assert main(["project", "files", *common]) == 0
    listed = capsys.readouterr().out.splitlines()
    assert listed[0] == f"project {PROJECT}"
    assert "model     apo.cif" in listed[1]
    assert "free_set  apo-refined.mtz" in listed[2] and listed[2].endswith("for apo.cif")


# What the website reads (web design, section 11)


def test_a_sample_s_snapshots_and_runs_are_found_by_its_id(place, tmp_path):
    wedges = [
        {"start": 290.0, "width": 1.0, "images": 1},
        {"start": 380.0, "width": 1.0, "images": 1},
    ]
    made = {}
    for name, kind, sample in [
        ("sn1", "snapshot", "s-1"),
        ("rn1", "run", "s-1"),
        ("sn2", "snapshot", "s-2"),
    ]:
        meta = {"sample_id": sample} | ({"wedges": wedges} if kind == "snapshot" else {})
        dataset, _ = place.hub.add_dataset(
            storage="local", key=str(tmp_path / f"{name}.nxs"), kind=kind, meta=meta
        )
        made[name] = dataset.id
    snapshots = place.client.datasets(sample_id="s-1", kind="snapshot")["datasets"]
    assert [d["dataset_id"] for d in snapshots] == [made["sn1"]]
    assert snapshots[0]["sample_id"] == "s-1" and snapshots[0]["wedges"] == wedges
    runs = place.client.datasets(sample_id="s-1", kind="run")["datasets"]
    assert [d["dataset_id"] for d in runs] == [made["rn1"]] and runs[0]["wedges"] is None


def test_datasets_are_listed_newest_first_filtered_and_in_pages(place, tmp_path):
    made = []
    for i, (beamline, session) in enumerate(
        [("A", "s1"), ("B", "s1"), ("A", "s2"), ("A", "s2"), ("B", "s2")]
    ):
        dataset, _ = place.hub.add_dataset(
            storage="local",
            key=str(tmp_path / f"run{i}_master.h5"),
            meta={"beamline": beamline, "session_id": session},
        )
        made.append(dataset.id)
    newest_first = made[::-1]
    page = place.client.datasets()
    assert [d["dataset_id"] for d in page["datasets"]] == newest_first and page["next"] is None
    on_a = place.client.datasets(beamline="A")["datasets"]
    assert [d["dataset_id"] for d in on_a] == [made[3], made[2], made[0]]
    in_s2_on_a = place.client.datasets(beamline="A", session_id="s2")["datasets"]
    assert [d["dataset_id"] for d in in_s2_on_a] == [made[3], made[2]]
    # Pages: each `next` is the `before` of the page after it
    seen, before = [], None
    while True:
        page = place.client.datasets(limit=2, before=before)
        seen += [d["dataset_id"] for d in page["datasets"]]
        if page["next"] is None:
            break
        before = page["next"]
    assert seen == newest_first
    assert place.client.datasets(state="collecting")["datasets"] == []
    assert page["datasets"][0]["sample_id"] is None and page["datasets"][0]["wedges"] is None
    with pytest.raises(HubError, match="^404: no dataset"):
        place.client.datasets(before="0" * 24)


def test_a_pages_first_read_carries_the_event_logs_head(place, nxmx):
    assert httpx.get(f"{place.api}/datasets").headers["Rapd3-Event-Seq"] == "0"
    job = place.queue(nxmx)

    def head():
        return httpx.get(f"{place.api}/events").json()[-1]["seq"]

    for path in ("/datasets", f"/jobs/{job['job_id']}", f"/datasets/{job['dataset_id']}"):
        # the dispatcher may add events meanwhile: the head is read just before the read
        before = head()
        given = int(httpx.get(f"{place.api}{path}").headers["Rapd3-Event-Seq"])
        assert before <= given <= head()
    # not on the live stream or a file, nor on what a page does not start from
    assert "Rapd3-Event-Seq" not in httpx.post(f"{place.api}/jobs", json={}).headers


def test_the_event_stream_keeps_only_the_kinds_asked_for(place, nxmx):
    place.queue(nxmx)
    place.queue(nxmx)
    kinds = [e["kind"] for e in httpx.get(f"{place.api}/events").json()]
    assert "job.queued" in kinds and any(not k.startswith("job.") for k in kinds)

    def first_kinds(params, n):
        got = []
        with httpx.stream("GET", f"{place.api}/events/stream", params=params) as r:
            for line in r.iter_lines():
                if line.startswith("event:"):
                    got.append(line.split(":", 1)[1].strip())
                    if len(got) == n:
                        return got
        return got

    assert first_kinds({"kind": "job.queued"}, 2) == ["job.queued", "job.queued"]
    family = first_kinds({"kind": "job."}, 2)
    assert all(k.startswith("job.") for k in family)


def test_the_website_is_served_outside_the_api(place):
    # without its files, a plain message
    missing = httpx.get(f"{place.url}/")
    assert missing.status_code == 503 and "no website" in missing.text
    place.site.mkdir()
    (place.site / "index.html").write_text("<!doctype html><title>rapd3</title>")
    (place.site / "main-ABC123.js").write_text("console.log(1)")
    for address in ("/", "/datasets/6b1f79d65d2ca3a965ae8167", "/results/x"):
        page = httpx.get(f"{place.url}{address}")
        assert page.status_code == 200 and "<title>rapd3</title>" in page.text, address
        assert page.headers["cache-control"] == "no-cache"
    assert httpx.get(f"{place.url}/main-ABC123.js").text == "console.log(1)"
    # a missing file is not a page; nor is the API's ground, nor outside the folder
    assert httpx.get(f"{place.url}/main-gone.js").status_code == 404
    assert httpx.get(f"{place.url}/api/v1/nothing").status_code == 404
    assert httpx.get(f"{place.url}/api/v1/nothing").headers["content-type"] == "application/json"
    outside = httpx.get(f"{place.url}/..%2f..%2fetc%2fpasswd")
    assert "root:" not in outside.text


def test_a_results_page_reads_its_document_and_what_surrounds_it(place, nxmx):
    place.worker()
    job = place.wait(place.queue(nxmx)["job_id"])
    rid = job["result_id"]
    document = httpx.get(f"{place.api}/results/{rid}")
    # the stored document as it is: its record hash is taken over these bytes
    assert document.json() == place.hub.result(rid)
    assert "Rapd3-Event-Seq" in document.headers

    got = httpx.get(f"{place.api}/results/{rid}/context")
    assert got.status_code == 200 and "Rapd3-Event-Seq" in got.headers
    context = got.json()
    assert context["result"]["result_id"] == rid
    assert context["result"]["space_group"] == "P 21 21 21"
    assert context["job"]["job_id"] == job["job_id"] and context["job"]["worker"] == "w1"
    assert context["dataset"]["dataset_id"] == job["dataset_id"]
    entries = stored_ledger(place.hub.store)
    assert context["ledger"] == {
        "seq": 1,
        "entry_hash": entries[0].entry_hash,
        "time": entries[0].time,
    }
    assert httpx.get(f"{place.api}/results/{'0' * 24}/context").status_code == 404

    short = httpx.get(f"{place.api}/results/{rid}/summary").json()  # what a card reads
    assert short["summary"] == document.json()["summary"]
    assert (short["summary_version"], short["outcome"]) == ("reduce/1", "succeeded")
    assert "blocks" not in short and isinstance(short["programs"], list)
    assert httpx.get(f"{place.api}/results/{'0' * 24}/summary").status_code == 404

    paths = httpx.get(f"{place.api}/openapi.json").json()["paths"]
    shown = paths["/api/v1/results/{result_id}"]["get"]["responses"]["200"]["content"]
    assert shown["application/json"]["schema"] == {"$ref": "#/components/schemas/ResultDocument"}
