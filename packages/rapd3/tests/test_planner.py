"""The rules on recorded events and records, without a hub (ADR 0004)."""

import pytest

from rapd3.planner import JobRequest, RuleOptionsError, read_options
from rapd3.planner.characterise import CharacteriseWhenComplete
from rapd3.planner.characterise import Options as CharacteriseOptions
from rapd3.planner.compare import CompareIntegrations
from rapd3.planner.compare import Options as CompareOptions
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

    def dataset(self, dataset_id):
        return {"dataset_id": dataset_id, "meta": getattr(self, "meta", {})}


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


SNAPSHOT = {
    "seq": 9,
    "kind": "dataset.complete",
    "dataset_id": "d2",
    "dataset_kind": "snapshot",
    "via": "signal",
}
WEDGES = [{"start": 290.0, "width": 1.0, "images": 1}, {"start": 380.0, "width": 1.0, "images": 1}]


def characterise(event=SNAPSHOT, records=None, **options):
    return CharacteriseWhenComplete().propose(
        event, records or Records(), CharacteriseOptions(**options)
    )


def test_a_signalled_snapshot_is_characterised_with_its_wedges():
    records = Records()
    records.meta = {"wedges": WEDGES, "exposure": 0.05, "transmission": 25.0, "beamline": "C"}
    (request,) = characterise(records=records, settings={"gpu": False})
    assert request == JobRequest(
        pipeline="mxi-characterise",
        settings={"wedges": WEDGES, "exposure": 0.05, "transmission": 25.0, "gpu": False},
        dataset_id="d2",
        standard=True,
    )
    (bare,) = characterise()  # no wedges: the pipeline reads the master's angles
    assert bare.settings == {}


def test_nothing_is_characterised_but_a_signalled_snapshot_without_a_standard_job():
    assert characterise(SNAPSHOT | {"dataset_kind": "run"}) == []
    assert characterise(SNAPSHOT | {"via": "added"}) == []
    assert characterise(records=Records(jobs=[{"standard": True}])) == []
    assert len(characterise(records=Records(jobs=[{"standard": False}]))) == 1


ENDED = {
    "seq": 12,
    "kind": "job.finished",
    "dataset_id": "d1",
    "job_id": "j1",
    "question": "reduce",
    "pipeline": "mxi-reduce",
    "standard": True,
    "outcome": "succeeded",
    "summary": {},
}
BY_RULE = {"job_id": "j1", "pipeline": "mxi-reduce", "requester": {"kind": "rule", "id": "r@1"}}


def compare(event=ENDED, jobs=(BY_RULE,), kind="run", taken=("rapd-integrate", "xia2"), **options):
    records = Records(jobs=jobs)
    records.dataset = lambda dataset_id: {"dataset_id": dataset_id, "kind": kind}
    records.taken = lambda: {"mxi-reduce", *taken}
    return CompareIntegrations().propose(event, records, CompareOptions(**options))


def test_the_other_integrations_follow_the_standard_one_below_every_other_job():
    requests = compare(settings={"xia2": {"pipeline": "3dii"}})
    assert requests == [
        JobRequest(pipeline="rapd-integrate", priority=-10, dataset_id="d1"),
        JobRequest(pipeline="xia2", settings={"pipeline": "3dii"}, priority=-10, dataset_id="d1"),
    ]  # autoproc: no worker has said it takes it
    assert not any(r.standard for r in requests)
    assert [r.pipeline for r in compare(jobs=[BY_RULE, {"job_id": "j2", "pipeline": "xia2"}])] == [
        "rapd-integrate"
    ]


def test_the_others_are_tried_where_the_standard_one_gave_no_result():
    lost = {k: v for k, v in ENDED.items() if k != "outcome"} | {"kind": "job.lost"}
    unindexed = {"negative": {"reason": "could_not_index", "message": "m"}}
    assert len(compare(ENDED | {"outcome": "failed"})) == 2
    assert len(compare(ENDED | {"outcome": "negative", "summary": unindexed})) == 2
    assert len(compare(lost | {"requeued": False})) == 2
    assert compare(lost | {"requeued": True}) == []


def test_no_comparison_where_none_was_wanted():
    dark = {"negative": {"reason": "no_diffraction", "message": "m"}}
    person = BY_RULE | {"requester": {"kind": "person", "id": "local"}}
    assert compare(ENDED | {"standard": False}) == []
    assert compare(ENDED | {"question": "fit-ligand"}) == []
    assert compare(ENDED | {"outcome": "cancelled"}) == []
    assert compare(ENDED | {"outcome": "negative", "summary": dark}) == []
    assert compare(kind="snapshot") == []
    assert compare(jobs=[person]) == []
    assert compare(taken=()) == []


# A site's options


def test_a_site_s_options_are_read_by_rule_and_checked(tmp_path):
    path = tmp_path / "rules.toml"
    path.write_text("[characterise-when-complete.settings]\nbeam_centre = [157.0, 168.0]\n")
    options = read_options(path)
    given = CharacteriseOptions(**options["characterise-when-complete"])
    assert given.settings == {"beam_centre": [157.0, 168.0]}
    for text, said in (
        ("[no-such-rule]\n", "no rule 'no-such-rule'"),
        ("[characterise-when-complete]\nseting = 1\n", "characterise-when-complete.seting"),
        ("[oops\n", "rules.toml"),
    ):
        path.write_text(text)
        with pytest.raises(RuleOptionsError, match=said):
            read_options(path)
    with pytest.raises(RuleOptionsError, match="absent.toml"):
        read_options(tmp_path / "absent.toml")
