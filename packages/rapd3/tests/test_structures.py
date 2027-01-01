"""Finding known structures: the table of cells, the hub's fetching, the rules, and what
a dataset's page says (ADR 0030)."""

import gzip
import json
import shutil
import threading
from types import SimpleNamespace
from typing import ClassVar

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from rapd3.contract.summaries import Assess1, ModelUsed
from rapd3.hub import BadSettings, Hub, open_store
from rapd3.hub.api import processing_dict
from rapd3.hub.cells import Match, Table, choose
from rapd3.hub.models import Session
from rapd3.hub.structures import PDB_PROJECT, Structures, own_models, verdict
from rapd3.ids import new_id
from rapd3.planner import FindStructures, View, start_planner
from rapd3.planner.known import (
    FindKnownStructure,
    FindOptions,
    FitFoundStructure,
    FitOptions,
)
from rapd3.runner.job import run_job
from rapd3.runner.pipeline import Negative, OutFile, Output

PERSON = {"kind": "person", "id": "u1"}
HEAD = "PROTEIN DATA BANK\nFri Dec 25 12:00:00 EST 2026\n\n"
ENTRIES = [  # code, cell, space group
    ("1AAA", (40, 50, 60, 90, 90, 90), "P 21 21 21"),
    ("1AAB", (40.4, 50, 60, 90, 90, 90), "P 21 21 21"),
    ("2BBB", (41, 51, 61, 90, 90, 90), "P 2 2 2"),
    ("3CCC", (60, 40, 50, 90, 90, 90), "P 21 21 21"),  # the same lattice, set otherwise
    ("4DDD", (43, 50, 60, 90, 90, 90), "P 21 21 21"),  # too far
    ("5EEE", (40, 50, 60, 90, 90, 90), "C 2 2 21"),  # another lattice
    ("6FFF", (1, 1, 1, 90, 90, 90), "P 1"),  # no crystal
    ("7GGG", (40, 50, 60, 90, 90, 90), "P 1 21 1"),
]
CLUSTERS = "1AAA_1 1AAB_1 4DDD_1\n2BBB_1 AF_X\n3CCC_1 3CCC_2\n5EEE_1\n7GGG_1\n"


def _index(entries=ENTRIES) -> str:
    lines = [
        f"{code} CRYST1 {a:9.3f}{b:9.3f}{c:9.3f}{al:7.2f}{be:7.2f}{ga:7.2f} {sg:<11}{4:4d}"
        for code, (a, b, c, al, be, ga), sg in entries
    ]
    return HEAD + "\n".join(lines) + "\n"


@pytest.fixture
def table(tmp_path):
    (tmp_path / "i").write_text(_index())
    (tmp_path / "c").write_text(CLUSTERS)
    return Table.make(tmp_path / "i", tmp_path / "c", fewest=1)


def test_a_cell_is_found_in_its_own_setting_and_in_another(table, tmp_path):
    table.save(tmp_path / "t" / "cells.npz")
    table = Table.load(tmp_path / "t" / "cells.npz")
    assert (len(table), table.date) == (7, "2026-12-25")
    found = table.look_up([40, 50, 60, 90, 90, 90], "P 21 21 21")
    assert {m.entry for m in found} == {"1AAA", "1AAB", "2BBB", "3CCC"}
    of = {m.entry: m for m in found}
    assert of["1AAA"].group == of["1AAB"].group != of["2BBB"].group
    assert of["1AAB"].difference == pytest.approx(0.01, abs=1e-4)
    assert table.look_up([40, 50, 60, 90, 90, 90], "P 4 21 2") == []
    with pytest.raises(ValueError):
        Table.make(tmp_path / "i", tmp_path / "c")  # too few to be the PDB
    (tmp_path / "bad.npz").write_bytes(b"no")
    with pytest.raises(ValueError):
        Table.load(tmp_path / "bad.npz")


def test_the_nearest_of_every_group_comes_before_the_second_of_any():
    matches = [Match(f"1AA{i}", i / 100, "a") for i in range(6)] + [Match("2BBB", 0.09, "b")]
    assert [m.entry for m in choose(matches, each=3, most=3)] == ["1AA0", "2BBB", "1AA1"]
    assert len(choose(matches, each=4, most=40)) == 5


# The hub's part


class Outside:
    """The PDB, as far as the hub asks it."""

    def __init__(self):
        self.asked, self.down, self.search = [], set(), ["1AAA", "2BBB"]

    def __call__(self, request):
        path = request.url.path
        self.asked.append(path.rsplit("/", 1)[-1])
        if any(d in path for d in self.down):
            return httpx.Response(503)
        if path.endswith("crystal.idx"):
            return httpx.Response(200, text=_index())
        if path.endswith("95.txt"):
            return httpx.Response(200, text=CLUSTERS)
        if path.endswith("/query"):
            self.query = json.loads(request.content)
            found = [{"identifier": e} for e in self.search]
            return httpx.Response(200, json={"result_set": found})
        code = path.rsplit("/", 1)[-1].split(".")[0]
        return httpx.Response(200, content=gzip.compress(f"data_{code}\n#\n".encode()))


class FindSettings(BaseModel):
    model_config = ConfigDict(extra="allow")
    looked_in: str = "table"


class StubFind:
    """Chooses its first candidate, unless told that none fits."""

    name: ClassVar[str] = "find-structure"
    version: ClassVar[str] = "0.1"
    question: ClassVar[str] = "assess"
    summary_version: ClassVar[str] = "assess/1"
    Settings: ClassVar[type] = FindSettings
    wrappers: ClassVar[tuple] = ()
    uses_gpu: ClassVar[bool] = False
    reads_images: ClassVar[bool] = False
    needs: ClassVar[dict] = {
        "merged": "result:merged",
        "candidate": "project_file|result:model*",
    }
    none_fits = False
    data = None

    def run(self, ctx):
        given = (ctx.settings.model_extra or {})["candidates"]
        source = "own" if ctx.settings.looked_in == "own" else "pdb"
        keys = ("entry", "job_id", "origin", "protein")
        candidates = [{"source": source} | {k: g[k] for k in keys if k in g} for g in given]
        assert len(candidates) == len(ctx.inputs) - 1
        known = {"looked_in": ctx.settings.looked_in, "candidates": candidates}
        log = ctx.workdir / "find.log"
        log.write_text("looked\n")
        files = [OutFile("log", log, "text")]
        if self.none_fits:
            raise Negative("no_known_structure", "None.", {"known_structure": known}, files=files)
        model = OutFile("model", self.data.write_model(ctx.workdir / "found.cif"), "mmcif")
        chosen = {"chosen": 0, "clear": True}
        return Output(summary={"known_structure": known | chosen}, files=[model, *files])


@pytest.fixture
def site(tmp_path, stubs, cd, monkeypatch):
    """A hub that looks for structures, its rules, and one session of one group."""
    monkeypatch.setattr("rapd3.hub.cells.FEWEST", 1)
    monkeypatch.setattr(StubFind, "none_fits", False)
    StubFind.data = cd
    known = {**stubs, "find-structure": StubFind}
    hub = Hub(open_store(), pipelines=lambda name: known[name], project_id=new_id())
    outside = Outside()
    client = httpx.Client(transport=httpx.MockTransport(outside))
    hub.structures = Structures(
        hub, folder=tmp_path / "pdb", projects=tmp_path / "projects", client=client
    )
    monkeypatch.setattr(View, "taken", lambda self: set(known))
    options = {
        "find-known-structure": {"judge": "stub-fit"},
        "fit-found-structure": {"pipelines": ["stub-fit"]},
    }
    start_planner(hub, options=options)
    group = hub.records.create("group", {"group_name": "g"}, by=PERSON).id
    session = hub.records.create("session", {"group_id": group, "beamline": "X"}, by=PERSON)
    return SimpleNamespace(
        hub=hub, outside=outside, session=session.id, group=group, tmp=tmp_path, runs=0, files={}
    )


def _dataset(site, nxmx, *, session="mine", n=1):
    meta = {"session_id": site.session if session == "mine" else session}
    key = nxmx.with_name(f"{n}_master.h5")  # another file, another dataset
    shutil.copy(nxmx, key)
    return site.hub.add_dataset(storage="local", key=str(key), first=1, last=5, meta=meta)[0]


def _run(site, job, nxmx=None):
    """What a worker does with a job it was given."""
    hub = site.hub
    site.runs += 1
    workdir = site.tmp / f"run-{site.runs}"
    hub.start_job(job.id, "w1")
    offer = {"job_id": job.id, "requester": job.requester, "settings": job.settings}
    if nxmx:
        offer["dataset"] = {
            "dataset_id": job.dataset_id,
            "master": str(nxmx),
            "first": 1,
            "last": 5,
        }
    inputs = []
    for item in hub.resolved_inputs(hub.job(job.id)):
        if item["kind"] == "project_file":
            path = site.tmp / "projects" / item["project_id"] / item["name"]
        else:
            path = site.files[item["sha256"]]
        inputs.append(item | {"path": str(path)})
    offer["inputs"] = inputs
    done = run_job(hub.find_pipeline(job.pipeline), offer, workdir, storage="l", worker_id="w1")
    assert done.outcome != "failed", done.document
    files = {p.name: p for p in workdir.iterdir()}
    site.files |= {f["sha256"]: files[f["name"]] for f in done.document["files"]}
    return hub.finish_job(
        job.id, job.attempt, "w1", done.outcome, document=done.document, files=files
    )


def _reduce(site, dataset, nxmx):
    job = site.hub.queue_job(
        pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON, standard=True
    )
    return _run(site, job, nxmx)


def _jobs(site, dataset, pipeline):
    jobs = site.hub.jobs(dataset_id=dataset.id)
    return [j for j in reversed(jobs) if j.pipeline == pipeline]


def _answer(site):
    while not site.hub.structures.asked.empty():
        site.hub.structures.answer(site.hub.structures.asked.get())


def _found(site):
    return [e for e in site.hub.events_after(0) if e["kind"] == "structures.found"]


def _page(site, dataset):
    return processing_dict(site.hub.dataset_processing(dataset.id))["known_structure"]


def test_a_crystal_nobody_named_is_found_fetched_compared_and_fitted(site, nxmx):
    site.hub.structures.renew()
    dataset = _dataset(site, nxmx)
    _reduce(site, dataset, nxmx)
    assert _jobs(site, dataset, "find-structure") == []  # the hub is to look first
    _answer(site)
    (found,) = _found(site)
    assert (found["looked_in"], found["table_date"], found["missing"]) == (
        "table",
        "2026-12-25",
        [],
    )
    (find,) = _jobs(site, dataset, "find-structure")
    assert find.requester["id"].startswith("find-known-structure@")
    assert [i["as"] for i in find.inputs] == ["merged", *(f"candidate.{n}" for n in range(1, 5))]
    assert {i["project_id"] for i in find.inputs[1:]} == {PDB_PROJECT}
    kept = site.tmp / "projects" / PDB_PROJECT / "1aaa.cif.gz"
    assert kept.is_file()
    assert _page(site, dataset) is None
    _run(site, find)
    (fit,) = _jobs(site, dataset, "stub-fit")
    assert fit.inputs[1] == {
        "as": "model",
        "kind": "result",
        "job_id": find.id,
        "role": "model",
    }
    assert _page(site, dataset) is None  # not until its fit has ended
    _run(site, fit)
    said = _page(site, dataset)
    assert (said["confirmed"], said["source"], said["entry"]) == (True, "pdb", "1AAA")
    assert not [e for e in site.hub.events_after(0) if e["kind"] == "rule.failed"]
    # The entries are kept: the next crystal of this cell fetches none
    before = len(site.outside.asked)
    site.hub.structures.answer({"dataset_id": dataset.id, **_question()})
    assert len(site.outside.asked) == before


def _question(**over):
    wanted = FindStructures("d", new_id(), [40, 50, 60, 90, 90, 90], "P 21 21 21")
    return {k: v for k, v in vars(wanted).items() if k != "dataset_id"} | over


def test_the_group_s_own_earlier_model_is_tried_first_and_the_pdb_after(site, nxmx):
    site.hub.structures.renew()
    first = _dataset(site, nxmx)
    _reduce(site, first, nxmx)
    _answer(site)
    _run(site, _jobs(site, first, "find-structure")[0])
    fit = _run(site, _jobs(site, first, "stub-fit")[0])

    second = _dataset(site, nxmx, n=4)
    _reduce(site, second, nxmx)
    assert site.hub.structures.asked.empty()
    (own,) = _jobs(site, second, "find-structure")
    assert own.settings["looked_in"] == "own"
    assert own.inputs[1]["job_id"] == fit.id
    assert own.settings["candidates"][0]["origin"] == "1AAA"
    StubFind.none_fits = True
    _run(site, own)
    _answer(site)
    assert len(_jobs(site, second, "find-structure")) == 2
    assert _page(site, second) is None

    # Another group's crystal of the same cell learns nothing of it
    other = site.hub.records.create("group", {"group_name": "h"}, by=PERSON).id
    away = site.hub.records.create("session", {"group_id": other, "beamline": "X"}, by=PERSON)
    crystal = ([40, 50, 60, 90, 90, 90], "P 21 21 21")
    near = {"within": 0.05, "degrees": 2.0}
    theirs = _dataset(site, nxmx, session=away.id, n=3)
    nobody_s = _dataset(site, nxmx, session=None, n=2)
    look = lambda d: site.hub._read(lambda tx: own_models(tx, d.id, crystal, **near))  # noqa: E731
    assert [m["job_id"] for m in look(second)] == [fit.id]
    assert look(theirs) == look(nobody_s) == []
    assert site.hub._read(lambda tx: len(tx.find(Session, {}))) == 2


def test_the_search_service_answers_where_the_table_cannot(site, nxmx):
    site.outside.down = {"crystal.idx", "2bbb"}
    s = site.hub.structures
    s.renew()
    assert s.table is None
    dataset = _dataset(site, nxmx)
    s.answer({"dataset_id": dataset.id, **_question()})
    (found,) = _found(site)
    assert found["looked_in"] == "search" and found["missing"] == ["2BBB"]
    assert [c["entry"] for c in found["candidates"]] == ["1AAA"]
    assert found["candidates"][0]["cell_difference"] is None  # the search does not say
    names = site.outside.query["query"]["nodes"][-1]["parameters"]["value"]
    assert "P 21 21 21" in names and "P 2 2 2" in names and "C 2 2 21" not in names


def test_the_thread_answers_what_was_left_and_survives_a_failure(site, nxmx):
    site.outside.down = {"crystal.idx", "query"}  # no table, and no search either
    dataset = _dataset(site, nxmx)
    s = site.hub.structures
    s.ask(FindStructures(dataset.id, new_id(), [40, 50, 60, 90, 90, 90], "P 21 21 21"))
    s.asked.get()  # the hub stopped before it was answered
    assert len(s.unanswered()) == 1
    stop = threading.Event()
    thread = threading.Thread(target=s.serve, args=(stop,))
    thread.start()
    for _ in range(100):
        if _found(site):
            break
        stop.wait(0.1)
    stop.set()
    thread.join(10)
    (found,) = _found(site)
    assert found["candidates"] == [] and "HTTPStatusError" in found["problem"]
    assert s.unanswered() == []


def test_what_is_not_an_entry_is_not_kept(site):
    real = site.outside
    s = site.hub.structures
    s.client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>"))
    )
    assert s.keep("9ZZZ") is None
    s.client = httpx.Client(transport=httpx.MockTransport(real))
    assert s.keep("9ZZZ") == "9zzz.cif.gz"


def test_an_input_of_another_kind_is_refused(site, nxmx):
    dataset = _dataset(site, nxmx)
    job = _reduce(site, dataset, nxmx)
    merged = {"as": "merged", "kind": "result", "job_id": job.id, "role": "merged"}
    for wrong in (
        {"as": "candidate", "kind": "result", "job_id": job.id, "role": "model"},
        {"as": "candidate.x", "kind": "result", "job_id": job.id, "role": "model"},
        {"as": "candidate.1", "kind": "result", "job_id": job.id, "role": "unmerged"},
    ):
        with pytest.raises(BadSettings):
            site.hub.queue_job(pipeline="find-structure", requester=PERSON, inputs=[merged, wrong])


# The rules, without a hub

REDUCED = {
    "cell_symmetry": {
        "space_group": {"symbol": "P 21 21 21"},
        "cell": {
            k: {"value": v}
            for k, v in zip(
                ("a", "b", "c", "alpha", "beta", "gamma"), (40, 50, 60, 90, 90, 90), strict=True
            )
        },
    }
}
MERGED = {"as": "merged", "kind": "result", "job_id": "j1", "role": "merged"}


class Seen:
    """The records a rule sees."""

    def __init__(self, jobs=(), files=(), own=(), finds=True):
        self.jobs, self.files, self.own, self.finds = list(jobs), list(files), list(own), finds

    def taken(self):
        return {"find-structure", "dimple-refine", "sherd-place"}

    def project_of(self, dataset_id):
        return "p"

    def project_files(self, project_id):
        return self.files

    def jobs_for(self, dataset_id):
        return self.jobs

    def job(self, job_id):
        return next((j for j in self.jobs if j["job_id"] == job_id), None)

    def summary(self, job_id):
        return REDUCED

    def can_find(self):
        return self.finds

    def own_models(self, *_, **__):
        return self.own


def _event(question="reduce", outcome="succeeded", **body):
    base = {"kind": "job.finished", "dataset_id": "d", "job_id": "j1", "standard": True}
    return base | {"question": question, "outcome": outcome, "summary": REDUCED} | body


def _find(event, **seen):
    return FindKnownStructure().propose(event, Seen(**seen), FindOptions())


def _fit(job_id="f1", by="dimple-after-reduce@1.1", pipeline="sherd-place"):
    return {
        "job_id": job_id,
        "question": "fit-ligand",
        "pipeline": pipeline,
        "requester": {"kind": "rule", "id": by},
        "inputs": [MERGED],
    }


def test_the_pdb_is_asked_only_where_nobody_said_what_the_crystal_is():
    (asked,) = _find(_event())
    assert (asked.reduction, asked.space_group, asked.within) == ("j1", "P 21 21 21", 0.05)
    assert _find(_event(standard=False)) == _find(_event(outcome="negative")) == []
    model = {"name": "m.cif", "kind": "model", "goes_with": None, "added": "1"}
    assert _find(_event(), files=[model]) == []
    assert _find(_event(), jobs=[_fit()]) == []
    assert _find(_event(), finds=False) == []
    (own,) = _find(_event(), own=[{"job_id": "f0", "cell_difference": 0.01}], finds=False)
    assert own.inputs[1] == {
        "as": "candidate.1",
        "kind": "result",
        "job_id": "f0",
        "role": "model",
    }


def test_the_pdb_is_asked_when_a_model_somebody_gave_does_not_fit():
    def after(r_free=None, reason=None, jobs=None, pipeline="sherd-place"):
        summary = {"refinement": {"r_free": {"after": r_free}}} if r_free else {}
        if reason:
            summary["negative"] = {"reason": reason}
        event = _event(
            "fit-ligand",
            "negative" if reason else "succeeded",
            job_id="f1",
            pipeline=pipeline,
            summary=summary,
        )
        return _find(event, jobs=jobs or [_fit()])

    assert after(0.52) and after(reason="model_did_not_fit")
    assert not after(0.25)
    assert not after(0.52, pipeline="dimple-refine")
    assert not after(0.52, jobs=[_fit(by="fit-found-structure@1.0")])
    looked = {
        "job_id": "a1",
        "question": "assess",
        "inputs": [MERGED],
        "settings": {"looked_in": "table"},
    }
    assert not after(0.52, jobs=[_fit(), looked])


def test_a_found_model_is_fitted_though_another_was():
    event = _event("assess", job_id="a1", files=[{"role": "model"}], summary={})
    assess = {"job_id": "a1", "question": "assess", "priority": 2, "inputs": [MERGED]}
    rule = FitFoundStructure()
    seen = Seen(jobs=[_fit(), assess])
    asked = rule.propose(event, seen, FitOptions())
    assert [r.pipeline for r in asked] == ["sherd-place"]  # not DIMPLE
    model = {"as": "model", "kind": "result", "job_id": "a1", "role": "model"}
    assert asked[0].inputs == [MERGED, model]
    done = _fit("f2") | {"inputs": [MERGED, model]}
    seen = Seen(jobs=[done, assess])
    assert rule.propose(event, seen, FitOptions()) == []


# What the page says


def _said(fits, clear=True):
    chosen = {"source": "pdb", "entry": "1AAA", "protein": "P"}
    known = {"candidates": [chosen], "chosen": 0, "clear": clear}
    job = lambda i, q, s, inputs: SimpleNamespace(  # noqa: E731
        id=i, question=q, state=s, inputs=inputs, result_id=f"r-{i}"
    )
    jobs, results = [job("a", "assess", "succeeded", [])], {}
    results["r-a"] = SimpleNamespace(document={"summary": {"known_structure": known}})
    for n, (state, r_free, placement, sherd) in enumerate(fits):
        jobs.append(job(f"f{n}", "fit-ligand", state, [{"as": "model", "job_id": "a"}]))
        summary = {
            "refinement": {"r_free": {"after": r_free}},
            "model": {"placement": placement},
            "extras": {"sherd.status": sherd} if sherd else {},
        }
        results[f"r-f{n}"] = SimpleNamespace(document={"summary": summary})
    return verdict(jobs, results)


def test_a_structure_is_confirmed_only_by_a_fit_none_doubts():
    rigid, mr = "rigid_body", "molecular_replacement"
    assert _said([("succeeded", 0.22, rigid, None)])["confirmed"]
    assert _said([]) is None
    assert _said([("succeeded", 0.22, rigid, None), ("running", None, rigid, None)]) is None
    assert not _said([("succeeded", 0.41, rigid, None)])["confirmed"]
    doubted = [("succeeded", 0.22, rigid, None), ("succeeded", 0.3, rigid, "suspect")]
    assert not _said(doubted)["confirmed"]
    assert _said([("succeeded", 0.3, mr, None)])["confirmed"]
    assert not _said([("succeeded", 0.3, mr, None)], clear=False)["confirmed"]
    assert not _said([("failed", None, rigid, None)])["confirmed"]


def test_the_contract_says_whose_a_model_and_a_candidate_is():
    used = {"sha256": "a" * 64, "file_name": "m", "placement": "rigid_body", "program": "p"}
    assert ModelUsed(**used, job_id="j").project_id is None
    for wrong in ({}, {"job_id": "j", "project_id": "p"}):
        with pytest.raises(ValueError):
            ModelUsed(**used, **wrong)
    known = {"looked_in": "table", "candidates": [{"source": "pdb", "entry": "1AAA"}]}
    assert Assess1(known_structure=known | {"chosen": 0})
    for wrong in (
        {"chosen": 1},
        {"candidates": [{"source": "own", "entry": "1AAA"}]},
        {"candidates": [{"source": "pdb"}]},
    ):
        with pytest.raises(ValueError):
            Assess1(known_structure=known | wrong)
