import json

import pytest

from rapd3.benchmark.chain import parse_mxi_build, parse_mxi_timing, run_chain
from rapd3.benchmark.dataset import read_dataset
from rapd3.benchmark.hashing import hash_files
from rapd3.cli import main


def test_dataset_lists_master_and_linked_files(nxmx):
    dataset = read_dataset(nxmx)
    assert [p.name for p in dataset.files] == ["x_master.h5", "x_000001.h5", "x_meta.h5"]
    assert dataset.images == 5
    assert dataset.bytes == sum(p.stat().st_size for p in dataset.files)


def test_dataset_with_a_missing_file_is_refused(nxmx):
    (nxmx.parent / "x_meta.h5").unlink()
    with pytest.raises(FileNotFoundError, match="x_meta.h5"):
        read_dataset(nxmx)


def test_hashing_covers_every_byte(nxmx):
    dataset = read_dataset(nxmx)
    result = hash_files(dataset.files)
    assert result.bytes == dataset.bytes
    assert set(result.digests) == {p.name for p in dataset.files}
    assert all(len(d) == 64 for d in result.digests.values())


def test_mxi_timing_table_is_parsed():
    text = """mxi 1.3.5 (Metal, AppleClang 17.0) on host: macOS arm64

Timing
  mxi import       0.023 s   0.0%  peak     21 MB
  mxi find        32.265 s  57.8%  peak   1192 MB
  total           55.822 s
"""
    assert parse_mxi_timing(text) == {
        "import": {"seconds": 0.023, "peak_mb": 21.0},
        "find": {"seconds": 32.265, "peak_mb": 1192.0},
    }
    assert parse_mxi_build(text) == "Metal, AppleClang 17.0"


def test_chain_runs_every_step(nxmx, fake_programs, tmp_path):
    fake_programs()
    model = tmp_path / "model.pdb"
    model.write_text("CRYST1\n")
    run = run_chain(read_dataset(nxmx), tmp_path / "run", mode="gpu", repeat=1, model=model)
    assert [s.name for s in run.steps] == ["mxi process", "mxi merge", "dimple"]
    assert all(s.ok for s in run.steps)
    assert "--gpu" in run.step("mxi process").command
    assert run.mxi_steps["find"]["seconds"] == 1.5
    assert run.mxi_build == "Fake, cc 1"
    assert run.chain_s == pytest.approx(sum(s.seconds for s in run.steps), abs=0.01)
    assert run.dimple["r_free_lines"][-1] == "final R/Rfree 0.1802/0.2104"
    assert run.free_r == {
        "checked": True,
        "present": True,
        "label": "FreeR_flag",
        "reflections": 100,
        "test_fraction": 0.25,
    }


def test_chain_without_model_skips_dimple(nxmx, fake_programs, tmp_path):
    fake_programs()
    run = run_chain(read_dataset(nxmx), tmp_path / "run", mode="cpu", repeat=1)
    assert "--gpu" not in run.step("mxi process").command
    assert run.step("dimple").skipped == "no model given (--model)"
    assert run.mxi_result_s is not None
    assert run.chain_s is None


def test_chain_without_dimple_installed_skips_it(nxmx, fake_programs, tmp_path):
    fake_programs(dimple=False)
    model = tmp_path / "model.pdb"
    model.write_text("CRYST1\n")
    run = run_chain(read_dataset(nxmx), tmp_path / "run", mode="cpu", repeat=1, model=model)
    assert run.step("dimple").skipped == "dimple not found on PATH"


def test_chain_stops_when_mxi_fails(nxmx, fake_programs, tmp_path):
    fake_programs(fail="process")
    run = run_chain(read_dataset(nxmx), tmp_path / "run", mode="cpu", repeat=1)
    assert [s.name for s in run.steps] == ["mxi process"]
    assert run.step("mxi process").returncode == 3
    assert run.step("mxi process").error == "mxi index: no lattice found in 12 spots"
    assert run.mxi_result_s is None


def test_hashing_alongside_is_recorded(nxmx, fake_programs, tmp_path):
    fake_programs()
    run = run_chain(read_dataset(nxmx), tmp_path / "run", mode="cpu", repeat=1, hash_alongside=True)
    assert run.hash_alongside["seconds"] >= 0


def test_command_writes_report_and_table(nxmx, fake_programs, tmp_path, capsys):
    fake_programs()
    model = tmp_path / "model.pdb"
    model.write_text("CRYST1\n")
    out = tmp_path / "report.json"
    code = main(
        [
            "worker",
            "benchmark",
            str(nxmx),
            "--model",
            str(model),
            "--repeat",
            "2",
            "--scratch",
            str(tmp_path / "scratch"),
            "-o",
            str(out),
        ]
    )
    assert code == 0
    report = json.loads(out.read_text())
    assert report["kind"] == "benchmark" and report["version"] == 1
    assert [(r["mode"], r["repeat"]) for r in report["runs"]] == [
        ("cpu", 1),
        ("gpu", 1),
        ("cpu", 2),
        ("gpu", 2),
    ]
    assert report["programs"] == {"mxi": "mxi 9.9.9", "dimple": "dimple 2.6.2"}
    assert report["dataset"]["files"] == 3
    assert len(report["hashing"]["sha256"]) == 3
    table = capsys.readouterr().out
    assert "to merged MTZ (target 30 s)" in table
    assert "met" in table


def test_command_returns_failure_when_mxi_fails(nxmx, fake_programs, tmp_path, capsys):
    fake_programs(fail="process")
    code = main(
        ["worker", "benchmark", str(nxmx), "--modes", "cpu", "--scratch", str(tmp_path / "s")]
    )
    assert code == 1
    assert "failed   cpu #1, mxi process: mxi index: no lattice found" in capsys.readouterr().out


def test_failure_reason_falls_back_to_last_line():
    from rapd3.benchmark.chain import failure_reason

    assert failure_reason("starting\nSegmentation fault\n\n") == "Segmentation fault"
    assert failure_reason("mxi process: stopped at step 2") == "mxi process: stopped at step 2"
    assert failure_reason("") is None


def test_command_refuses_unknown_mode(nxmx, tmp_path):
    code = main(["worker", "benchmark", str(nxmx), "--modes", "tpu"])
    assert code == 2


def test_unreadable_mtz_is_reported_not_raised(tmp_path):
    from rapd3.benchmark.chain import check_free_r

    bad = tmp_path / "merged.mtz"
    bad.write_text("not an mtz")
    result = check_free_r(bad)
    assert result["checked"] is False
    assert "could not read merged.mtz" in result["reason"]
