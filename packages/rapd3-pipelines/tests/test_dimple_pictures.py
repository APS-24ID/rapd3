import hashlib
import os
import stat
import sys
from pathlib import Path

import gemmi
import pytest

from rapd3.contract.summaries import validate_summary
from rapd3.runner.job import run_job
from rapd3_pipelines.dimple_pictures import DimplePictures
from rapd3_pipelines.wrappers import dimple as dimple_wrapper
from rapd3_pipelines.wrappers.coot import RADII, Coot, looking, script, turned

DATA = Path(__file__).with_name("data")
sys.path.insert(0, str(DATA))
from fake_dimple import write_map, write_model  # noqa: E402

FIT = "6b1f80000000000000000001"
SITES = [[12.0, 15.0, 14.0], [5.0, 5.0, 5.0]]

# Coot writes a scene for each view it is told of, naming the radius. Raster3D draws one
# unless there is too much in it, when it says so and writes nothing.
COOT = """#!{python}
import re, sys
if "--version" in sys.argv:
    print("0.9.8.96 (revision-count 10988)")
    sys.exit(0)
assert "--no-graphics" in sys.argv
text = open(sys.argv[-1]).read()
radius = re.search(r"set_map_radius\\((.+)\\)", text).group(1)
for name in re.findall(r'raster3d\\("(.+)"\\)', text):
    open(name, "w").write(radius)
"""
RENDER = """#!{python}
import os, sys
radius = float(sys.stdin.read())
name = sys.argv[-1]
if radius > float(os.environ.get("FAKE_LIMIT_" + name[:5].upper(), "99")):
    print("ERROR >>>>>> too many object details - increase MAXDET", file=sys.stderr)
    sys.exit(0)
open(name, "wb").write(b"\\x89PNG " + str(radius).encode())
"""


@pytest.fixture
def programs(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("coot", COOT), ("render", RENDER)):
        path = bin_dir / name
        path.write_text(text.format(python=sys.executable))
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.delenv("CCP4", raising=False)
    dimple_wrapper._ccp4_environment.cache_clear()
    return bin_dir


def _run(tmp_path, sites=SITES):
    model, maps = tmp_path / "final.mmcif", tmp_path / "final.mtz"
    write_model(model)
    write_map(maps)
    inputs = [
        {
            "as": name,
            "kind": "result",
            "job_id": FIT,
            "role": role,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "record_hash": "ab" * 32,
            "path": str(path),
        }
        for name, role, path in (("model", "model", model), ("maps", "map_coefficients", maps))
    ]
    job = {
        "job_id": "6b1f80000000000000000003",
        "requester": {"kind": "rule", "id": "draw-dimple-pictures@1.0"},
        "settings": {"sites": sites},
        "inputs": inputs,
    }
    return run_job(DimplePictures, job, tmp_path / "work")


def test_three_views_of_each_site_are_drawn(tmp_path, programs):
    done = _run(tmp_path)
    assert done.outcome == "succeeded", done.problems
    summary = done.document["summary"]
    validate_summary("picture-fit/1", summary)
    assert summary["not_drawn"] == 0 and len(summary["pictures"]) == 6
    assert summary["pictures"][3] == {"label": "Site 2, view 1", "site": 2, "view": 1}
    files = {f.get("label"): f["name"] for f in done.document["files"] if f["role"] == "other"}
    blocks = done.document["blocks"]
    assert [b["label"] for b in blocks] == list(files) and len(set(files.values())) == 6
    assert done.document["provenance"]["lineage"] == [FIT]
    assert not list((tmp_path / "work").rglob("*.r3d"))  # tens of megabytes each


def test_a_view_with_too_much_in_it_is_drawn_again_with_less(tmp_path, programs, monkeypatch):
    monkeypatch.setenv("FAKE_LIMIT_SITE2", "9")
    assert _run(tmp_path).document["summary"]["not_drawn"] == 0
    drawn = {p.name: p.read_bytes() for p in (tmp_path / "work").rglob("site*.png")}
    assert drawn["site1-view1.png"].endswith(b" 12.0")
    assert drawn["site2-view1.png"].endswith(b" 9.0")
    assert (tmp_path / "work" / "pictures" / "draw-9.py").read_text().count("read_pdb") == 1


def test_what_cannot_be_drawn_is_counted_and_nothing_drawn_is_a_failure(
    tmp_path, programs, monkeypatch
):
    monkeypatch.setenv("FAKE_LIMIT_SITE2", "1")
    done = _run(tmp_path)
    assert (done.outcome, done.document["summary"]["not_drawn"]) == ("succeeded", 3)
    monkeypatch.setenv("FAKE_LIMIT_SITE1", "1")
    (tmp_path / "again").mkdir()
    assert _run(tmp_path / "again").outcome == "failed"


def test_the_maps_are_read_again_at_each_site():
    lines = script([(1, (1, 2, 3)), (2, (4, 5, 6))], (0, 0, 0), RADII[0]).splitlines()
    at = [i for i, line in enumerate(lines) if line.startswith("set_rotation_centre")]
    maps = [i for i, line in enumerate(lines) if "make_and_draw_map" in line]
    assert at[0] < maps[0] < maps[1] < at[1] < maps[2]


def test_the_first_view_looks_at_the_middle_and_the_others_are_turned():
    q = looking((0, 0, 10), (0, 0, 0))
    assert q == pytest.approx((0, 0, 0, 1))  # along -z, as Coot looks by itself
    assert looking((0, 0, 0), (0, 0, 0)) == (0, 0, 0, 1)
    half = 0.5**0.5
    assert turned(q, (0, half, 0, half)) == pytest.approx((0, half, 0, half))


def test_a_machine_without_raster3d_says_so(programs):
    assert Coot.probe() == "0.9.8.96" and Coot.problem() is None
    (programs / "render").unlink()
    assert "no Raster3D" in Coot.problem()


def test_the_model_s_middle_is_found(tmp_path):
    write_model(tmp_path / "m.cif")
    middle = gemmi.read_structure(str(tmp_path / "m.cif"))[0].calculate_center_of_mass()
    assert len(middle.tolist()) == 3
