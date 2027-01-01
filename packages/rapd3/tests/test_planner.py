"""The rules on recorded events and records, without a hub (ADR 0004)."""

import pytest

from rapd3.planner import JobRequest, RuleOptionsError, read_options
from rapd3.planner.characterise import CharacteriseWhenComplete
from rapd3.planner.characterise import Options as CharacteriseOptions
from rapd3.planner.compare import CompareIntegrations
from rapd3.planner.compare import Options as CompareOptions
from rapd3.planner.dimple import DimpleAfterReduce, Options
from rapd3.planner.pictures import DrawDimplePictures
from rapd3.planner.pictures import Options as PictureOptions
from rapd3.planner.targets import FitKnownTarget
from rapd3.planner.targets import Options as TargetOptions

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

    def job(self, job_id):
        return next((j for j in self.jobs if j.get("job_id") == job_id), None)

    def taken(self):
        return getattr(self, "takes", set())

    def summary(self, job_id):
        return getattr(self, "summaries", {}).get(job_id, {})

    def can_find(self):
        return getattr(self, "finds", True)

    def own_models(self, dataset_id, summary, *, within, within_degrees):
        return getattr(self, "own", [])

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


def test_sherd_goes_beside_dimple_where_a_worker_takes_it():
    records = Records([_file("a.cif", "model"), _file("a.mtz", "free_set", "a.cif")])
    records.takes = {"dimple-refine", "sherd-place"}
    dimple, sherd = propose(records=records, beside_settings={"sherd-place": {"blob_z": 4}})
    assert (dimple.pipeline, dimple.priority) == ("dimple-refine", 3)
    assert (sherd.pipeline, sherd.priority) == ("sherd-place", 2)  # after DIMPLE
    assert sherd.inputs == dimple.inputs and len(sherd.inputs) == 3
    assert (dimple.settings, sherd.settings) == ({}, {"blob_z": 4})
    assert [r.pipeline for r in propose(records=records, beside=[])] == ["dimple-refine"]
    records.jobs = [{"pipeline": "dimple-refine", "inputs": [{"as": "merged", "job_id": "j1"}]}]
    assert [r.pipeline for r in propose(records=records)] == ["sherd-place"]


# Crystals the site knows

SITE = "6b1f80000000000000000bbb"
THAUMATIN = {
    "name": "thaumatin",
    "cell": [57.8, 57.8, 150.0, 90, 90, 90],
    "space_group": "P 41 21 2",
    "project_id": SITE,
    "model": "thaumatin.cif",
}


def _reduced(symbol="P 41 21 2", a=57.7, c=149.7, gamma=90.0):
    cell = {"a": a, "b": a, "c": c, "alpha": 90.0, "beta": 90.0, "gamma": gamma}
    return {
        "cell_symmetry": {
            "space_group": {"number": 92, "symbol": symbol},
            "cell": {k: {"value": v} for k, v in cell.items()},
        }
    }


def known(summary=None, records=None, targets=(THAUMATIN,), event=None, **options):
    records = records or Records(project=None)
    if not hasattr(records, "takes"):
        records.takes = {"mxi-reduce", "dimple-refine", "sherd-place"}
    said = {"kind": "job.finished", "outcome": "succeeded", "summary": summary or _reduced()}
    return FitKnownTarget().propose(
        REDUCE | said | (event or {}), records, TargetOptions(targets=list(targets), **options)
    )


def test_a_known_crystal_gets_dimple_and_sherd_with_the_site_s_model():
    inputs = [
        {"as": "merged", "kind": "result", "job_id": "j1", "role": "merged"},
        {"as": "model", "kind": "project_file", "project_id": SITE, "name": "thaumatin.cif"},
    ]
    assert known() == [
        JobRequest(pipeline="dimple-refine", priority=0, inputs=inputs),
        JobRequest(pipeline="sherd-place", priority=-1, inputs=inputs),
    ]
    free = known(targets=[THAUMATIN | {"free_set": "thaumatin.mtz"}])
    assert free[0].inputs[2]["name"] == free[1].inputs[2]["name"] == "thaumatin.mtz"
    asked = Records(jobs=[{"job_id": "j1", "pipeline": "mxi-reduce", "priority": 5}], project=None)
    assert [r.priority for r in known(records=asked)] == [5, 4]


def test_a_crystal_is_known_by_its_cell_and_symmetry():
    assert known(_reduced("P 43 21 2"))  # the other enantiomorph: the data cannot tell
    assert known(_reduced("P 4 21 2"))
    assert known(_reduced(a=58.6, c=152.0))
    assert not known(_reduced(a=59.2))
    assert not known(_reduced(c=155.0))
    assert not known(_reduced(gamma=93.0))
    assert not known(_reduced("P 41"))
    assert not known(_reduced("I 41 2 2"))
    assert not known({"statistics": {}})
    near = THAUMATIN | {"name": "nearer", "cell": [57.7, 57.7, 149.7, 90, 90, 90], "model": "b.cif"}
    assert known(targets=[THAUMATIN, near])[0].inputs[1]["name"] == "b.cif"


def test_cubic_insulin_is_known_beside_thaumatin_though_called_i23():
    insulin = {"name": "insulin", "cell": [78.0, 78.0, 78.0, 90, 90, 90], "space_group": "I 21 3"}
    insulin |= {"project_id": SITE, "model": "insulin.cif"}
    found = known(_reduced("I 2 3", a=77.6, c=77.6), targets=[THAUMATIN, insulin])
    assert [r.inputs[1]["name"] for r in found] == ["insulin.cif", "insulin.cif"]
    assert known(targets=[THAUMATIN, insulin])[0].inputs[1]["name"] == "thaumatin.cif"
    assert not known(_reduced("I 4 3 2", a=78.0, c=78.0), targets=[insulin])


def test_no_known_target_is_fitted_where_none_is_wanted():
    assert known(targets=()) == []
    assert known(event={"standard": False}) == []
    assert known(event={"outcome": "failed"}) == []
    assert known(event={"question": "fit-ligand"}) == []
    # Someone has given the project its own model: that is what the crystal is.
    assert known(records=Records([_file("mine.cif", "model")])) == []
    assert known(records=Records([_file("seq.fasta", "sequence")]))
    nobody = Records(project=None)
    nobody.takes = {"mxi-reduce", "dimple-refine"}
    assert [r.pipeline for r in known(records=nobody)] == ["dimple-refine"]
    done = [{"pipeline": "dimple-refine", "inputs": [{"job_id": "j1"}]}]
    assert [r.pipeline for r in known(records=Records(jobs=done, project=None))] == ["sherd-place"]


def test_a_known_target_s_options_are_checked():
    for wrong in ({"space_group": "P 99"}, {"cell": [1, 2, 3]}, {"project_id": "site"}):
        with pytest.raises(ValueError):
            TargetOptions(targets=[THAUMATIN | wrong])


# Pictures of what DIMPLE found

FITTED = {
    "kind": "job.finished",
    "dataset_id": "d1",
    "job_id": "f1",
    "question": "fit-ligand",
    "pipeline": "dimple-refine",
    "outcome": "succeeded",
    "summary": {"blobs": [{"position": [float(n), 0.0, 1.0]} for n in range(3)]},
}


def draw(event=FITTED, jobs=(), takes=("dimple-refine", "dimple-pictures"), **options):
    records = Records(jobs=[{"job_id": "f1", "pipeline": "dimple-refine", "priority": 3}, *jobs])
    records.takes = set(takes)
    return DrawDimplePictures().propose(FITTED | event, records, PictureOptions(**options))


def test_dimple_s_two_largest_sites_are_drawn_from_its_model_and_maps():
    (request,) = draw()
    assert request == JobRequest(
        pipeline="dimple-pictures",
        settings={"sites": [[0.0, 0.0, 1.0], [1.0, 0.0, 1.0]]},
        priority=1,
        inputs=[
            {"as": "model", "kind": "result", "job_id": "f1", "role": "model"},
            {"as": "maps", "kind": "result", "job_id": "f1", "role": "map_coefficients"},
        ],
    )
    assert len(draw(sites=3)[0].settings["sites"]) == 3


def test_nothing_is_drawn_where_there_is_nothing_to_draw_or_nobody_to_draw_it():
    assert draw({"summary": {"blobs": []}}) == []
    assert draw({"outcome": "failed"}) == []
    assert draw({"pipeline": "sherd-place"}) == []  # sherd's page has its own
    assert draw(takes=("dimple-refine",)) == []
    assert draw(jobs=[{"pipeline": "dimple-pictures", "inputs": [{"job_id": "f1"}]}]) == []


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
