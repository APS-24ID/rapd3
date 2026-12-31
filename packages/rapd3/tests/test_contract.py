import copy
import json

import pytest
from pydantic import ValidationError

from rapd3.cli import main
from rapd3.contract import ledger
from rapd3.contract.blocks import validate_blocks
from rapd3.contract.parts import shown_reason
from rapd3.contract.provenance import input_hash
from rapd3.contract.result import check_result, record_hash, seal
from rapd3.contract.roles import (
    check_log,
    check_map_coefficients,
    check_merged,
    check_model,
    check_report,
    check_unmerged,
    missing_roles,
)
from rapd3.contract.summaries import Characterise1, FitLigand1, Reduce1, validate_summary
from rapd3.contract.verify import verify

# Summaries


def test_full_reduce_summary_is_valid_and_stores_unreported_figures_as_null(cd):
    s = validate_summary("reduce/1", cd.REDUCE_SUMMARY)
    stored = s.to_json()
    assert stored["negative"] is None
    assert stored["statistics"]["overall"]["cc_anom"] is None
    assert stored["processing"]["wilson_b"] is None
    assert Reduce1.name() == "reduce/1" and FitLigand1.name() == "fit-ligand/1"


def test_successful_summary_needs_every_part(cd):
    data = copy.deepcopy(cd.REDUCE_SUMMARY)
    del data["statistics"]
    with pytest.raises(ValidationError, match="a successful summary has statistics"):
        validate_summary("reduce/1", data)


def test_partial_summary_is_checked_by_type_only(cd):
    partial = {
        "cell_symmetry": cd.REDUCE_SUMMARY["cell_symmetry"],
        "processing": {"fraction_indexed": 0.9},
    }
    assert validate_summary("reduce/1", partial, partial=True).statistics is None
    with pytest.raises(ValidationError):
        validate_summary("reduce/1", {"processing": {"fraction_indexed": 2}}, partial=True)


def test_negative_summary_is_filled_as_far_as_the_job_got(cd):
    s = validate_summary(
        "reduce/1",
        {
            "negative": {"reason": "could_not_integrate", "message": "Too few strong spots."},
            "cell_symmetry": cd.REDUCE_SUMMARY["cell_symmetry"],
        },
    )
    assert s.cell_symmetry.space_group.number == 19


def test_unknown_negative_reason_is_refused_but_shown_as_other():
    with pytest.raises(ValidationError, match="not one of"):
        validate_summary("reduce/1", {"negative": {"reason": "bad_luck", "message": "No."}})
    assert shown_reason("bad_luck", Reduce1.negative_reasons) == "other"
    assert shown_reason("could_not_index", Reduce1.negative_reasons) == "could_not_index"


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda s: s["statistics"]["shells"].reverse(), "low to high resolution"),
        (lambda s: s["statistics"]["overall"].update(d_res_low=1.0), "d_res_low"),
        (lambda s: s["extras"].update(isa=1), "extras are keyed"),
        (lambda s: s["resolution"]["rule"].pop("threshold"), "gives its threshold"),
        (lambda s: s.update(colour="blue"), "Extra inputs are not permitted"),
    ],
)
def test_bad_reduce_summaries_are_refused(cd, change, message):
    data = copy.deepcopy(cd.REDUCE_SUMMARY)
    change(data)
    with pytest.raises(ValidationError, match=message):
        validate_summary("reduce/1", data)


def test_characterise_summary(cd):
    s = validate_summary("characterise/1", cd.CHARACTERISE_SUMMARY)
    assert Characterise1.name() == "characterise/1"
    assert s.lattice.lattice.lattice == "tP" and s.mosaicity is None
    assert s.to_json()["images"][1]["indexed"] is None
    bad = copy.deepcopy(cd.CHARACTERISE_SUMMARY)
    del bad["lattice"]
    with pytest.raises(ValidationError, match="a successful summary has lattice"):
        validate_summary("characterise/1", bad)
    negative = {
        "images": bad["images"],
        "negative": {"reason": "could_not_index", "message": "no lattice"},
    }
    assert validate_summary("characterise/1", negative).lattice is None
    bad = copy.deepcopy(cd.CHARACTERISE_SUMMARY)
    bad["lattice"]["lattice"]["lattice"] = "tC"
    with pytest.raises(ValidationError):
        validate_summary("characterise/1", bad)
    bad = copy.deepcopy(cd.CHARACTERISE_SUMMARY)
    bad["angles_from"] = "guess"
    with pytest.raises(ValidationError):
        validate_summary("characterise/1", bad)


def test_fit_ligand_summary(cd):
    s = validate_summary("fit-ligand/1", cd.FIT_SUMMARY)
    assert s.blobs[0].nearest[0].number == "42A"
    bad = copy.deepcopy(cd.FIT_SUMMARY)
    bad["blobs"].reverse()
    with pytest.raises(ValidationError, match="largest first"):
        validate_summary("fit-ligand/1", bad)
    bad = copy.deepcopy(cd.FIT_SUMMARY)
    bad["free_set"] = {"kind": "reference"}
    with pytest.raises(ValidationError, match="names its sha256"):
        validate_summary("fit-ligand/1", bad)


def test_unknown_summary_version_is_refused():
    with pytest.raises(ValueError, match="no summary 'reduce/9'"):
        validate_summary("reduce/9", {})


# Display blocks


def test_every_block_type_is_accepted():
    blocks = [
        {"type": "keyvalue", "title": "k", "items": [{"label": "d", "value": 1.8, "unit": "Å"}]},
        {
            "type": "table",
            "title": "t",
            "columns": [{"label": "a"}, {"label": "b"}],
            "rows": [[1, "x"], [2, None]],
        },
        {"type": "plot", "title": "p", "figure": {"data": [{"x": [1], "y": [2]}]}},
        {"type": "image", "title": "i", "role": "other", "label": "spots"},
        {"type": "text", "title": "log", "text": "done"},
        {"type": "viewer3d", "title": "3d"},
    ]
    assert [b.type for b in validate_blocks(blocks)] == [b["type"] for b in blocks]


@pytest.mark.parametrize(
    "block, message",
    [
        ({"type": "movie", "title": "m"}, "does not match any of the expected tags"),
        (
            {"type": "table", "title": "t", "columns": [{"label": "a"}], "rows": [[1, 2]]},
            "do not have 1 cells",
        ),
        (
            {
                "type": "plot",
                "title": "p",
                "figure": {"data": [{"text": "<SCRIPT>alert(1)</script>"}]},
            },
            "no scripts",
        ),
        ({"type": "image", "title": "i", "role": "other"}, "names its label"),
    ],
)
def test_bad_blocks_are_refused(block, message):
    with pytest.raises(ValidationError, match=message):
        validate_blocks([block])


def test_an_image_may_hold_marks_and_rings_and_stays_version_1():
    plain = {"type": "image", "title": "i", "role": "other", "label": "a"}
    (old,) = validate_blocks([plain])
    assert (old.version, old.marks, old.rings) == (1, [], [])
    ring = {"label": "3 Å", "centre": [1.2, -0.1], "radius": 0.4}  # the centre may be outside
    marks = {"label": "Spots", "points": [[0, 1], [0.5, 0.25]]}
    (new,) = validate_blocks([plain | {"marks": [marks], "rings": [ring]}])
    assert new.version == 1 and new.marks[0].points[1] == (0.5, 0.25)
    assert new.rings[0].centre == (1.2, -0.1)


@pytest.mark.parametrize(
    "extra",
    [
        {"marks": [{"label": "s", "points": [[0.5, 1.01]]}]},
        {"marks": [{"label": "s", "points": [[0.5]]}]},
        {"marks": [{"label": "s", "points": [[float("nan"), 0.5]]}]},
        {"marks": [{"label": "", "points": []}]},
        {"marks": [{"label": k, "points": [[0, 0]] * 2501} for k in "ab"]},  # over 5000 in all
        {"rings": [{"label": "r", "centre": [0.5, 0.5], "radius": 0}]},
        {"rings": [{"label": "r", "centre": [float("inf"), 0.5], "radius": 1}]},
    ],
)
def test_bad_marks_and_rings_are_refused(extra):
    with pytest.raises(ValidationError):
        validate_blocks([{"type": "image", "title": "i", "role": "merged"} | extra])


def test_blocks_over_the_limit_are_refused():
    with pytest.raises(ValueError, match="over the limit of 100"):
        validate_blocks([{"type": "text", "title": "t", "text": "x" * 200}], limit=100)


# File roles


def test_role_checks_accept_good_files(cd, tmp_path):
    assert check_merged(cd.write_merged(tmp_path / "m.mtz")) is None
    assert check_unmerged(cd.write_unmerged(tmp_path / "u.mtz")) is None
    assert check_map_coefficients(cd.write_map_coefficients(tmp_path / "c.mtz")) is None
    assert check_model(cd.write_model(tmp_path / "x.cif")) is None
    (tmp_path / "r.html").write_text("<html><img src='data:image/png;base64,AAAA'></html>")
    assert check_report(tmp_path / "r.html") is None


def test_role_checks_say_what_is_wrong(cd, tmp_path):
    assert "lacks column FreeR_flag" in check_merged(
        cd.write_merged(tmp_path / "m.mtz", free_r=False)
    )
    assert "is unmerged" in check_merged(cd.write_unmerged(tmp_path / "u.mtz"))
    assert "no batch headers" in check_unmerged(cd.write_unmerged(tmp_path / "n.mtz", batches=0))
    assert "lacks column FWT" in check_map_coefficients(cd.write_merged(tmp_path / "m2.mtz"))
    assert check_merged(tmp_path / "nothing.mtz").startswith("not an MTZ file")
    (tmp_path / "x.pdb").write_text("ATOM      1  CA  GLY A   1       1.000   2.000   3.000\n")
    assert check_model(tmp_path / "x.pdb").startswith("not mmCIF")
    (tmp_path / "bad.log").write_bytes(b"ok\xff\xfe")
    assert check_log(tmp_path / "bad.log").startswith("not UTF-8 text")
    (tmp_path / "r.html").write_text('<html><script src="https://cdn.example/x.js"></script>')
    assert "not self-contained" in check_report(tmp_path / "r.html")


def test_required_roles_depend_on_the_outcome():
    assert missing_roles("reduce", "succeeded", {"log"}) == ["merged", "unmerged"]
    assert missing_roles("reduce", "negative", {"log"}) == []
    assert missing_roles("fit-ligand", "negative", set()) == ["log"]


# Results and their hashes


def test_a_sealed_result_passes_the_hubs_check(cd, tmp_path):
    doc, paths = cd.make_reduce(tmp_path / "results", tmp_path / "data")
    assert check_result(doc, paths) == []
    fit, fit_paths = cd.make_fit(tmp_path / "results", doc)
    assert check_result(fit, fit_paths) == []
    assert doc["record_hash"] == record_hash(json.loads(json.dumps(doc)))


@pytest.mark.parametrize(
    "where",
    [
        lambda d: d["summary"]["statistics"]["overall"].update(cc_half=0.5),
        lambda d: d["blocks"][0]["items"][0].update(value=1.2),
        lambda d: d["files"][0].update(name="other.mtz"),
        lambda d: d["provenance"]["execution"].update(rapd3_version="9"),
        lambda d: d.update(summary_version="reduce/2"),
        lambda d: d.update(supersedes="r0"),
    ],
)
def test_any_change_to_hashed_content_changes_the_record_hash(cd, tmp_path, where):
    doc, _ = cd.make_reduce(tmp_path / "results", tmp_path / "data")
    changed = copy.deepcopy(doc)
    where(changed)
    assert record_hash(changed) != doc["record_hash"]


def test_annotations_are_outside_the_hash(cd, tmp_path):
    doc, _ = cd.make_reduce(tmp_path / "results", tmp_path / "data")
    doc["annotations"] = [{"by": "u1", "note": "beautiful crystal"}]
    assert record_hash(doc) == doc["record_hash"]


def test_input_hash_ignores_order_and_who_asked_but_not_settings(cd, tmp_path):
    doc, _ = cd.make_reduce(tmp_path / "results", tmp_path / "data")
    p = copy.deepcopy(doc["provenance"])
    base = input_hash(p)
    p["inputs"][0]["files"].reverse()
    p["request"]["requester"] = {"kind": "person", "id": "u2"}
    p["execution"]["worker"] = {"id": "w9"}
    p["execution"]["programs"] *= 2
    assert input_hash(p) == base
    p["request"]["settings"]["gpu"] = False
    assert input_hash(p) != base


def test_hub_refuses_bad_results(cd, tmp_path):
    doc, paths = cd.make_reduce(tmp_path / "results", tmp_path / "data")

    def problems(change, files=paths):
        d = copy.deepcopy(doc)
        change(d)
        return check_result(d, files)

    assert problems(lambda d: d["files"].pop(0)) == [
        "missing required file role merged",
        "record_hash does not match the document",
    ]
    assert "summary and outcome disagree: outcome is negative" in problems(
        lambda d: d["provenance"]["execution"].update(outcome="negative")
    )
    assert any(
        p.startswith("summary invalid") for p in problems(lambda d: d["summary"].pop("statistics"))
    )
    assert "input_hash does not match the provenance" in problems(
        lambda d: d["provenance"]["request"]["settings"].update(gpu=False)
    )
    assert "image block 'Spots' shows absent role" in problems(
        lambda d: d["blocks"].append({"type": "image", "title": "Spots", "role": "integrated"})
    )
    assert problems(lambda d: d["provenance"].update(lineage=["j0"])) == [
        "result invalid: provenance: Value error, lineage is the job ids of the result "
        "inputs, each once"
    ]
    assert problems(lambda d: d.update(question="fit-ligand"))[0].startswith("result invalid")

    paths["merged.mtz"].write_bytes(b"changed")
    assert "merged.mtz: sha256 or size does not match the file" in check_result(doc, paths)


def test_hub_checks_file_formats(cd, tmp_path):
    doc, paths = cd.make_reduce(tmp_path / "results", tmp_path / "data")
    cd.write_merged(paths["merged.mtz"], free_r=False)
    d = copy.deepcopy(doc)
    d["files"][0] = cd.file_ref(paths["merged.mtz"], "merged", "mtz")
    d = seal(d)
    assert check_result(d, paths) == ["merged.mtz (merged): lacks column FreeR_flag (I)"]


# The ledger


def test_ledger_chains_entries_and_finds_breaks(tmp_path):
    path = tmp_path / "ledger.jsonl"
    first = ledger.append(path, "a" * 64, time="2026-12-13T00:00:00+00:00")
    second = ledger.append(path, "b" * 64, time="2026-12-13T00:01:00+00:00")
    entries = ledger.read(path)
    assert ledger.check(entries) == []
    assert (first.seq, second.seq, second.prev_entry_hash) == (1, 2, first.entry_hash)
    assert ledger.head(entries) == (2, second.entry_hash)
    assert ledger.find(entries, "b" * 64) == second

    lines = path.read_text().splitlines()
    tampered = json.loads(lines[0])
    tampered["record_hash"] = "c" * 64
    path.write_text(json.dumps(tampered) + "\n" + lines[1] + "\n")
    assert ledger.check(ledger.read(path)) == ["entry 2 does not follow the entry before it"]
    path.write_text(lines[1] + "\n")
    assert ledger.check(ledger.read(path)) == [
        "entry 1 has seq 2",
        "entry 2 does not follow the entry before it",
    ]


# rapd3 verify


@pytest.fixture
def chain(cd, tmp_path):
    """A reduce result and a fit-ligand result built on it, kept and in a ledger."""
    store = tmp_path / "store"
    reduced, _ = cd.make_reduce(store, tmp_path / "data")
    projects = tmp_path / "projects"
    (projects / "p1").mkdir(parents=True)
    model = cd.write_model(projects / "p1" / "apo.cif")
    fitted, _ = cd.make_fit(store, reduced, project_file=model)
    docs = tmp_path / "docs"
    docs.mkdir()
    for d in (reduced, fitted):
        (docs / f"{d['result_id']}.json").write_text(json.dumps(d))
        ledger.append(tmp_path / "ledger.jsonl", d["record_hash"])
    return {
        "reduced": reduced,
        "fitted": fitted,
        "store": store,
        "docs": docs,
        "ledger": tmp_path / "ledger.jsonl",
        "data": tmp_path / "data",
        "projects": projects,
    }


def _verify(chain, **kw):
    from rapd3.contract.verify import load_results

    options = {
        "results": load_results(chain["docs"]),
        "storages": {"results": chain["store"]},
        "ledger_path": chain["ledger"],
        "projects": chain["projects"],
    }
    options.update(kw)
    return verify(chain["fitted"], **options)


def test_verify_follows_the_lineage_to_the_data(chain):
    v = _verify(chain)
    assert v.verdict == "verified", [c.what for c in v.checks if c.status != "ok"]
    whats = [c.what for c in v.checks]
    assert "result r1 (job j1): record hash" in whats
    assert "dataset d1: 2 files, sha256" in whats
    assert "ledger: entry 2 of 2, chain whole" in whats
    assert "project file p1/apo.cif: sha256" in whats


def test_verify_reports_what_it_cannot_reach(chain):
    v = _verify(chain, storages={}, ledger_path=None, data=False, projects=None)
    assert v.verdict == "partly verified" and not v.failed


def test_verify_finds_changed_data_files_and_results(chain):
    (chain["data"] / "x_000001.h5").write_bytes(b"other")
    v = _verify(chain)
    assert v.verdict == "failed"
    assert "dataset d1: x_000001.h5 differs" in [c.what for c in v.checks]

    (chain["data"] / "x_000001.h5").write_bytes(b"frames" * 100)
    reduced = json.loads((chain["docs"] / "r1.json").read_text())
    reduced["summary"]["statistics"]["overall"]["cc_half"] = 0.1
    (chain["docs"] / "r1.json").write_text(json.dumps(reduced))
    whats = [c.what for c in _verify(chain).checks if c.status == "failed"]
    assert whats == ["result r1 (job j1): record hash does not match the document"]

    reduced["record_hash"] = record_hash(reduced)  # re-sealed: the fit no longer matches
    (chain["docs"] / "r1.json").write_text(json.dumps(reduced))
    whats = [c.what for c in _verify(chain).checks if c.status == "failed"]
    assert "input job j1: its record hash is not the one this result used" in whats


def test_verify_finds_a_missing_file_and_a_result_not_in_the_ledger(chain, tmp_path):
    (chain["store"] / "final.cif").unlink()
    ledger_path = tmp_path / "other.jsonl"
    ledger.append(ledger_path, "f" * 64)
    whats = [c.what for c in _verify(chain, ledger_path=ledger_path).checks if c.status == "failed"]
    assert any(w.startswith("file final.cif (model): missing from") for w in whats)
    assert "ledger: the record hash is not in it" in whats


def test_verify_command_exit_codes(chain, capsys):
    result = str(chain["docs"] / "r2.json")
    args = [
        "verify",
        result,
        "--results",
        str(chain["docs"]),
        "--ledger",
        str(chain["ledger"]),
        "--projects",
        str(chain["projects"]),
    ]
    assert main([*args, "--storage", f"results={chain['store']}"]) == 0
    assert capsys.readouterr().out.rstrip().endswith("verified")
    assert main(args) == 3
    assert "storage 'results' not given (--storage)" in capsys.readouterr().out
    (chain["store"] / "dimple.log").write_text("changed")
    assert main([*args, "--storage", f"results={chain['store']}"]) == 1
    assert main(["verify", str(chain["store"] / "nothing.json")]) == 2
