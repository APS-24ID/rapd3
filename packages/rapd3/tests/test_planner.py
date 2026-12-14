"""The DIMPLE rule on recorded events and records, without a hub (ADR 0004)."""

from rapd3.planner import JobRequest
from rapd3.planner.dimple import DimpleAfterReduce, Options

PROJECT = "6b1f80000000000000000aaa"
REDUCE = {
    "seq": 7,
    "kind": "job.queued",
    "dataset_id": "d1",
    "job_id": "j1",
    "question": "reduce",
    "pipeline": "mxi-reduce",
    "standard": True,
    "priority": 3,
}


class Records:
    def __init__(self, files=(), jobs=(), project=PROJECT):
        self.files, self.jobs, self.project = list(files), list(jobs), project

    def project_of(self, dataset_id):
        return self.project

    def project_files(self, project_id):
        return self.files

    def jobs_for(self, dataset_id):
        return self.jobs


def _file(name, kind, goes_with=None, added="2026-12-14T00:00"):
    return {"name": name, "kind": kind, "goes_with": goes_with, "added": added}


def propose(event=REDUCE, records=None, **options):
    return DimpleAfterReduce().propose(event, records or Records(), Options(**options))


def test_dimple_is_proposed_on_the_reduction_with_the_newest_model_and_its_free_set():
    records = Records(
        [
            _file("a.cif", "model"),
            _file("a.mtz", "free_set", "a.cif"),
            _file("b.cif", "model"),
            _file("seq.fasta", "sequence"),
        ]
    )
    (request,) = propose(records=records, settings={"jelly_cycles": 0})
    assert request == JobRequest(
        pipeline="dimple-refine",
        settings={"jelly_cycles": 0},
        priority=3,
        inputs=[
            {"as": "merged", "kind": "result", "job_id": "j1", "role": "merged"},
            {"as": "model", "kind": "project_file", "project_id": PROJECT, "name": "b.cif"},
        ],  # a.mtz is a.cif's free set, not b.cif's
    )


def test_nothing_is_proposed_unless_a_standard_reduction_meets_a_model():
    model = Records([_file("a.cif", "model")])
    assert propose(records=Records()) == []
    assert propose(records=Records([_file("a.mtz", "free_set", "a.cif")])) == []
    assert propose(records=Records([_file("a.cif", "model")], project=None)) == []
    assert propose(REDUCE | {"standard": False}, model) == []
    assert propose(REDUCE | {"question": "fit-ligand"}, model) == []
    asked = {"pipeline": "dimple-refine", "inputs": [{"as": "merged", "job_id": "j1"}]}
    assert propose(records=Records([_file("a.cif", "model")], jobs=[asked])) == []
    elsewhere = {"pipeline": "dimple-refine", "inputs": [{"as": "merged", "job_id": "j0"}]}
    assert len(propose(records=Records([_file("a.cif", "model")], jobs=[elsewhere]))) == 1
