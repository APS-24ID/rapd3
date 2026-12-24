import json
import sys

import pytest

from rapd3.contract.verify import verify
from rapd3.runner.job import run_job
from rapd3.runner.pipeline import describe
from rapd3.runner.programs import ProgramNotFound, ProgramTimedOut, Runner

PY = sys.executable

# The runner


def test_runner_records_each_call(tmp_path):
    r = Runner(tmp_path)
    call = r.run([PY, "-c", "print('hello')"], log_name="hello.log", version="3.x")
    assert call.ok and call.returncode == 0 and call.version == "3.x"
    assert (tmp_path / "hello.log").read_text() == "hello\n"
    assert r.calls == [call] and call.seconds >= 0 and call.started <= call.ended
    failed = r.run([PY, "-c", "import sys; sys.exit(4)"], log_name="x.log")
    assert failed.returncode == 4 and not failed.ok


def test_programs_read_hdf5_files_unlocked_unless_told_otherwise(tmp_path, monkeypatch):
    # Network storage often cannot lock a file, and HDF5 then refuses to open it.
    show = [PY, "-c", "import os; print(os.environ['HDF5_USE_FILE_LOCKING'])"]
    monkeypatch.delenv("HDF5_USE_FILE_LOCKING", raising=False)
    Runner(tmp_path).run(show, log_name="a.log")
    assert (tmp_path / "a.log").read_text() == "FALSE\n"
    monkeypatch.setenv("HDF5_USE_FILE_LOCKING", "TRUE")
    Runner(tmp_path).run(show, log_name="b.log")
    assert (tmp_path / "b.log").read_text() == "TRUE\n"


def test_runner_names_a_missing_program_and_a_time_out(tmp_path):
    r = Runner(tmp_path, timeout_s=0.3)
    with pytest.raises(ProgramNotFound, match="no-such-program not found on PATH"):
        r.run(["no-such-program"], log_name="x.log")
    with pytest.raises(ProgramTimedOut, match="ran past 0 s"):
        r.run([PY, "-c", "import time; time.sleep(10)"], log_name="slow.log")
    assert r.calls[-1].timed_out


def test_runner_keeps_secrets_out_of_commands_and_logs(tmp_path):
    r = Runner(tmp_path, secrets=["hunter2"])
    call = r.run(
        [PY, "-c", "import sys; print('password', sys.argv[1])", "hunter2"], log_name="s.log"
    )
    assert "hunter2" not in " ".join(call.command)
    assert (tmp_path / "s.log").read_text() == "password [secret]\n"


def test_a_program_is_given_its_keywords_and_they_are_kept(tmp_path):
    r = Runner(tmp_path, secrets=["hunter2"])
    read = [PY, "-c", "import os,sys; print(sys.stdin.read().upper() + os.environ['LIB'])"]
    r.run(read, log_name="k.log", stdin="cycles 0\n", env={"LIB": "here"})
    assert (tmp_path / "k.log").read_text() == "CYCLES 0\nhere\n"
    assert (tmp_path / "k.log.in").read_text() == "cycles 0\n"
    r.run([PY, "-c", "import sys; print(repr(sys.stdin.read()))"], log_name="n.log")
    assert (tmp_path / "n.log").read_text() == "''\n"  # nothing to wait for


def test_a_long_program_is_followed_while_it_runs(tmp_path):
    seen = []

    def watch():
        seen.append(1)
        raise ValueError("a bad line")  # stops nothing

    r = Runner(tmp_path, timeout_s=20)
    call = r.run(
        [PY, "-c", "import time; time.sleep(0.5)"], log_name="w.log", watch=watch, watch_s=0.1
    )
    assert call.ok and len(seen) >= 2
    with pytest.raises(ProgramTimedOut):
        r.run(
            [PY, "-c", "import time; time.sleep(10)"],
            log_name="x.log",
            timeout_s=0.3,
            watch=watch,
            watch_s=0.1,
        )


def test_version_is_asked_once(tmp_path):
    asked = []
    r = Runner(tmp_path)
    for _ in range(3):
        r.version("prog", lambda p: asked.append(p) or "1.0")
    assert asked == ["prog"]


# Running a job


def _job(nxmx, **settings):
    return {
        "job_id": "j1",
        "requester": {"kind": "person", "id": "u1"},
        "settings": settings,
        "dataset": {"dataset_id": "d1", "master": str(nxmx), "first": 1, "last": 5},
    }


def test_a_job_ends_in_a_sealed_result_that_verifies(stub, nxmx, tmp_path):
    work = tmp_path / "work"
    done = run_job(stub, _job(nxmx), work)
    assert done.outcome == "succeeded", done.problems
    doc = json.loads((work / "result.json").read_text())
    assert doc == done.document
    assert [f["role"] for f in doc["files"]] == ["merged", "unmerged", "log"]
    ex = doc["provenance"]["execution"]
    assert ex["outcome"] == "succeeded" and ex["programs"][0]["version"] == "1"
    data = doc["provenance"]["inputs"][0]
    assert [f["name"] for f in data["files"]] == ["x_master.h5", "x_000001.h5", "x_meta.h5"]
    v = verify(doc, storages={"work": work})
    assert v.verdict == "partly verified"  # no ledger yet
    assert not v.failed


def test_a_dataset_that_never_appears_fails_its_job_at_inputs(stub, nxmx, tmp_path):
    nxmx.unlink()
    done = run_job(stub, _job(nxmx), tmp_path / "w", wait_for_files_s=0)
    assert done.outcome == "failed"
    assert done.document["step"] == "inputs"
    assert "cannot read the dataset" in done.document["reason"]
    assert "waited 0 s" in done.document["reason"]


def test_progress_is_written_with_any_problem(stub, nxmx, tmp_path):
    run_job(stub, _job(nxmx), tmp_path / "w")
    lines = [json.loads(x) for x in (tmp_path / "w" / "progress.jsonl").read_text().splitlines()]
    assert [line["after"] for line in lines] == ["index", "scale"]
    assert lines[0]["problem"] is None
    assert "fraction_indexed" in lines[1]["problem"]


def test_a_negative_answer_is_a_result(stub, nxmx, tmp_path):
    done = run_job(stub, _job(nxmx, mode="negative"), tmp_path / "w")
    assert done.outcome == "negative", done.problems
    assert done.document["summary"]["negative"]["reason"] == "could_not_index"


@pytest.mark.parametrize(
    "mode, step, reason",
    [
        ("failed", "index", "the index step crashed"),
        ("bug", "pipeline", "ZeroDivisionError: division by zero"),
        ("slow", "program", "ran past 0 s"),
    ],
)
def test_failures_name_the_step_and_reason(stub, nxmx, tmp_path, mode, step, reason):
    work = tmp_path / "w"
    done = run_job(stub, _job(nxmx, mode=mode), work, timeout_s=0.5)
    assert done.outcome == "failed"
    failure = json.loads((work / "failure.json").read_text())
    assert failure["step"] == step and reason in failure["reason"]
    assert failure["programs"][0]["log"].endswith("stub.log")
    assert not (work / "result.json").exists()
    if mode == "bug":
        assert "ZeroDivisionError" in (work / "traceback.txt").read_text()


def test_a_result_the_hub_would_refuse_fails_the_job(stub, nxmx, tmp_path):
    done = run_job(stub, _job(nxmx, mode="invalid"), tmp_path / "a")
    assert done.outcome == "failed" and done.problems[0].startswith("summary invalid")
    assert (tmp_path / "a" / "result.refused.json").exists()
    done = run_job(stub, _job(nxmx, mode="no-log"), tmp_path / "b")
    assert done.problems == ["missing required file role log"]


def test_bad_settings_fail_before_anything_runs(stub, nxmx, tmp_path):
    done = run_job(stub, _job(nxmx, colour="blue"), tmp_path / "w")
    assert done.outcome == "failed" and done.document["step"] == "settings"


def test_secret_settings_stay_out_of_the_result(stub, nxmx, tmp_path):
    work = tmp_path / "w"
    done = run_job(stub, _job(nxmx, token="hunter2"), work)
    assert done.outcome == "succeeded", done.problems
    text = (work / "result.json").read_text() + (work / "stub.log").read_text()
    assert "hunter2" not in text
    assert done.document["provenance"]["request"]["settings"]["token"] == "[secret]"


def test_describe_gives_the_declaration(stub):
    d = describe(stub)
    assert d["question"] == "reduce" and d["settings"]["properties"]["mode"]["default"] == "good"
