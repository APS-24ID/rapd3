import json
import sys
from typing import ClassVar

import pytest
from pydantic import BaseModel, ConfigDict, Field

from rapd3.contract.verify import verify
from rapd3.runner.job import run_job
from rapd3.runner.pipeline import Failed, Negative, OutFile, Output, describe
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


def test_version_is_asked_once(tmp_path):
    asked = []
    r = Runner(tmp_path)
    for _ in range(3):
        r.version("prog", lambda p: asked.append(p) or "1.0")
    assert asked == ["prog"]


# Running a job


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str = "good"
    token: str | None = Field(None, json_schema_extra={"secret": True})


class Stub:
    """A pipeline whose behaviour a setting chooses."""

    name: ClassVar[str] = "stub-reduce"
    version: ClassVar[str] = "0.1"
    question: ClassVar[str] = "reduce"
    summary_version: ClassVar[str] = "reduce/1"
    Settings: ClassVar[type] = Settings
    wrappers: ClassVar[tuple] = ()
    uses_gpu: ClassVar[bool] = False
    data = None  # the contract_data module, set by the fixture

    def run(self, ctx):
        cd, mode, w = self.data, ctx.settings.mode, ctx.workdir
        log = w / "stub.log"
        call = ctx.runner.run(
            [PY, "-c", f"print('token {ctx.settings.token}')"], log_name="stub.log", version="1"
        )
        assert call.ok
        if mode == "negative":
            raise Negative(
                "could_not_index",
                "No lattice.",
                {"processing": {"timing": {}}},
                files=[OutFile("log", log, "text")],
            )
        if mode == "failed":
            raise Failed("index", "the index step crashed")
        if mode == "bug":
            return 1 / 0
        if mode == "slow":
            ctx.runner.run([PY, "-c", "import time; time.sleep(10)"], log_name="slow.log")
        ctx.progress("index", {"processing": {"fraction_indexed": 0.9}})
        ctx.progress("scale", {"processing": {"fraction_indexed": 7}})
        summary = json.loads(json.dumps(cd.REDUCE_SUMMARY))
        if mode == "invalid":
            del summary["statistics"]
        files = [
            OutFile("merged", cd.write_merged(w / "merged.mtz"), "mtz"),
            OutFile("unmerged", cd.write_unmerged(w / "scaled.mtz"), "mtz"),
        ]
        if mode != "no-log":
            files.append(OutFile("log", log, "text"))
        return Output(
            summary=summary, files=files, blocks=[{"type": "text", "title": "Log", "text": "done"}]
        )


@pytest.fixture
def stub(cd):
    Stub.data = cd
    return Stub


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
