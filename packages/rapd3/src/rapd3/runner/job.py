"""Running one job with a pipeline: the same code whether a worker or a person starts it.

It completes the settings, creates the work directory, hashes the dataset's files
alongside the job (decision 33), calls the pipeline, and turns what comes back
into a sealed result, checked as the hub will check it. An exception or a
time-out becomes a `failed` job naming the step and the reason; the crystal
saying no becomes a `negative` result.

The job file is a stand-in until the hub defines the job record (M1):

    {"job_id": "...", "requester": {"kind": "person", "id": "..."},
     "settings": {...}, "dataset": {"dataset_id": "...", "master": "...",
     "first": 1, "last": 3600},
     "inputs": [{"as": "merged", "kind": "result", "job_id": "...", "role": "merged",
                 "sha256": "...", "record_hash": "...", "path": "..."},
                {"as": "model", "kind": "project_file", "project_id": "...",
                 "name": "model.cif", "sha256": "...", "path": "..."}]}

`dataset` is left out for a pipeline that reads no images. Each of `inputs` is
named (`as`) for what the pipeline needs, checked against its sha256 before the
pipeline starts, and recorded in provenance by job and role, or by project and
name; never by path.
"""

import json
import socket
import threading
import traceback
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from rapd3 import __version__
from rapd3.benchmark.dataset import WAIT_S, wait_for_dataset
from rapd3.benchmark.hashing import hash_files
from rapd3.contract.result import check_result, file_sha256, first_error, seal
from rapd3.contract.summaries import validate_summary
from rapd3.hub.files import hub_url
from rapd3.ids import new_id
from rapd3.runner.pipeline import (
    Context,
    DatasetRequest,
    Failed,
    InputFile,
    Negative,
    needs,
    reads_images,
    required,
    secret_names,
    secret_values,
)
from rapd3.runner.programs import DEFAULT_TIMEOUT_S, REDACTED, ProgramError, Runner


@dataclass
class JobOutcome:
    outcome: str  # succeeded, negative or failed
    path: Path  # result.json, or failure.json
    document: dict
    problems: list[str]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def new_job(
    master: Path,
    *,
    first: int | None = None,
    last: int | None = None,
    settings: dict | None = None,
    requester_id: str = "cli",
) -> dict:
    """A job for one dataset, as `rapd3 run --master` makes it."""
    master = master.resolve()
    return {
        "job_id": new_id(),
        "requester": {"kind": "person", "id": requester_id},
        "settings": settings or {},
        "dataset": {"dataset_id": master.stem, "master": str(master), "first": first, "last": last},
    }


def run_job(
    pipeline: type,
    job: dict,
    workdir: Path,
    *,
    threads: int = 0,
    gpu: bool = False,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    storage: str = "work",
    storage_root: Path | None = None,
    on_hub: bool = False,
    worker_id: str | None = None,
    wait_for_files_s: float = WAIT_S,
) -> JobOutcome:
    """Run `job` in `workdir`, a new folder.

    Files are referenced in the storage location `storage`, by their path from
    `storage_root`, the folder that location names (by default `workdir`). With
    `on_hub`, files are referenced as held by the hub instead, for a worker that
    uploads them (`rapd3.hub.files`). A dataset's files are waited for up to
    `wait_for_files_s`, as a beamline may report a run before they are written.
    """
    workdir = workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=False)
    root = (storage_root or workdir).resolve()
    started = _now()
    host = socket.gethostname()
    given = dict(job.get("settings") or {})

    def fail(step: str, reason: str, runner: Runner | None = None) -> JobOutcome:
        doc = {
            "job_id": job.get("job_id"),
            "pipeline": pipeline.name,
            "outcome": "failed",
            "step": step,
            "reason": reason,
            "started": started,
            "ended": _now(),
            "programs": [
                _program(c) | {"log": c.log, "returncode": c.returncode}
                for c in (runner.calls if runner else [])
            ],
        }
        path = workdir / "failure.json"
        path.write_text(json.dumps(doc, indent=2) + "\n")
        return JobOutcome("failed", path, doc, [f"{step}: {reason}"])

    try:
        settings = pipeline.Settings.model_validate(given)
    except ValidationError as error:
        return fail("settings", first_error(error))
    try:
        inputs = take_inputs(pipeline, job.get("inputs") or [])
    except ValueError as error:
        return fail("inputs", str(error))
    dataset = request = hasher = None
    hashed: dict = {}
    if reads_images(pipeline):
        d = job.get("dataset")
        if not d:
            return fail("inputs", f"{pipeline.name} reads images, and the job names no dataset")
        try:
            dataset = wait_for_dataset(Path(d["master"]), wait_s=wait_for_files_s)
        except (OSError, FileNotFoundError) as error:
            return fail("inputs", f"cannot read the dataset: {error}")
        request = DatasetRequest(
            dataset_id=d["dataset_id"],
            master=dataset.master,
            first=d.get("first") or 1,
            last=d.get("last") or dataset.images,
        )
        if request.last is None:
            return fail("inputs", "the image range is not given and the master file does not say")
        files_to_hash = dataset.files
        hasher = threading.Thread(
            target=lambda: hashed.update(r=hash_files(files_to_hash)), daemon=True
        )
        hasher.start()

    secrets = secret_names(settings)
    runner = Runner(workdir, secrets=secret_values(settings), timeout_s=timeout_s)
    progress_log = workdir / "progress.jsonl"

    def progress(step: str, partial: dict) -> None:
        try:
            validate_summary(pipeline.summary_version, partial, partial=True)
            problem = None
        except (ValidationError, ValueError) as error:
            problem = first_error(error)
        with progress_log.open("a") as f:
            f.write(
                json.dumps(
                    {"at": _now(), "after": step, "summary_partial": partial, "problem": problem}
                )
                + "\n"
            )

    ctx = Context(
        workdir=workdir,
        dataset=request,
        settings=settings,
        runner=runner,
        threads=threads,
        gpu=gpu,
        progress=progress,
        inputs=inputs,
    )
    try:
        output = pipeline().run(ctx)
        outcome = "succeeded"
        summary, files, blocks = output.summary, output.files, output.blocks
    except Negative as no:
        outcome = "negative"
        summary = {**no.summary, "negative": {"reason": no.reason, "message": no.message}}
        files, blocks = no.files, no.blocks
    except Failed as error:
        return fail(error.step, error.reason, runner)
    except ProgramError as error:
        return fail("program", str(error), runner)
    except Exception as error:  # a pipeline's bug is a failed job, not a crashed worker
        (workdir / "traceback.txt").write_text(traceback.format_exc())
        return fail("pipeline", f"{type(error).__name__}: {error}", runner)

    recorded = [i.ref for i in inputs.values()]
    if dataset is not None:
        hasher.join()
        data = hashed["r"]
        folder = dataset.master.parent
        recorded.insert(
            0,
            {
                "kind": "dataset",
                "dataset_id": request.dataset_id,
                "master": str(request.master),
                "first": request.first,
                "last": request.last,
                "files": [
                    {
                        "name": str(p.relative_to(folder)) if p.is_relative_to(folder) else str(p),
                        "sha256": data.digests[p.name],
                        "size": p.stat().st_size,
                    }
                    for p in dataset.files
                ],
            },
        )

    refs, held = [], {}
    for f in files:
        sha, size = file_sha256(f.path)
        ref = {
            "role": f.role,
            "name": f.path.name,
            "sha256": sha,
            "size": size,
            "format": f.format,
            "where": (
                {"kind": "hub", "url": hub_url(job["job_id"], job.get("attempt", 1), f.path.name)}
                if on_hub
                else {
                    "kind": "storage",
                    "storage": storage,
                    "path": str(f.path.resolve().relative_to(root)),
                }
            ),
        }
        if f.label:
            ref["label"] = f.label
        refs.append(ref)
        held[f.path.name] = f.path

    document = {
        "result_id": new_id(),
        "job_id": job["job_id"],
        "question": pipeline.question,
        "summary_version": pipeline.summary_version,
        "summary": summary,
        "blocks": blocks,
        "files": refs,
        "provenance": {
            "request": {
                "requester": job["requester"],
                "at": job.get("at") or started,
                "question": pipeline.question,
                "pipeline": pipeline.name,
                "settings_given": _hide(given, secrets),
                "settings": _hide(settings.model_dump(mode="json"), secrets),
            },
            "execution": {
                "pipeline": pipeline.name,
                "pipeline_version": pipeline.version,
                "rapd3_version": __version__,
                "worker": {"id": worker_id or host, "host": host},
                "started": started,
                "ended": _now(),
                "outcome": outcome,
                "programs": [_program(c) for c in runner.calls],
            },
            "lineage": sorted({i["job_id"] for i in recorded if i["kind"] == "result"}),
            "inputs": recorded,
            "input_hash": "0" * 64,
        },
        "supersedes": job.get("supersedes"),
    }
    document = seal(_normalise(document))
    problems = check_result(document, held, all_files=True)
    if problems:
        path = workdir / "result.refused.json"
        path.write_text(json.dumps(document, indent=2) + "\n")
        out = fail("result", "; ".join(problems), runner)
        return JobOutcome("failed", out.path, out.document, problems)
    path = workdir / "result.json"
    path.write_text(json.dumps(document, indent=2) + "\n")
    return JobOutcome(outcome, path, document, [])


_RESULT_KEYS = ("job_id", "role", "sha256", "record_hash")
_PROJECT_KEYS = ("project_id", "name", "sha256")


def take_inputs(pipeline: type, given: list[dict]) -> dict[str, InputFile]:
    """The job's files besides images, by the names the pipeline needs, each checked.

    Raises ValueError naming the first input that is missing, of the wrong kind,
    unreadable, or not the file its sha256 says.
    """
    wanted, must = needs(pipeline), required(pipeline)
    by_name: dict[str, dict] = {}
    for item in given:
        name = item.get("as")
        if name not in wanted:
            raise ValueError(f"{pipeline.name} takes no input {name!r}")
        if name in by_name:
            raise ValueError(f"input {name!r} is given twice")
        by_name[name] = item
    out = {}
    for name, kind in wanted.items():
        item = by_name.get(name)
        if item is None:
            if name in must:
                raise ValueError(f"no input {name!r} ({kind})")
            continue
        if kind.startswith("result:"):
            if item.get("kind") != "result" or item.get("role") != kind.removeprefix("result:"):
                raise ValueError(f"input {name!r} is not a result's {kind.removeprefix('result:')}")
            keys = _RESULT_KEYS
        elif kind == "project_file":
            if item.get("kind") != "project_file":
                raise ValueError(f"input {name!r} is not a project file")
            keys = _PROJECT_KEYS
        else:
            raise ValueError(f"{pipeline.name} declares input {name!r} of unknown kind {kind!r}")
        missing = [k for k in (*keys, "path") if not item.get(k)]
        if missing:
            raise ValueError(f"input {name!r} lacks {', '.join(missing)}")
        path = Path(item["path"])
        try:
            sha, _size = file_sha256(path)
        except OSError as error:
            raise ValueError(f"input {name!r}: cannot read {path}: {error}") from None
        if sha != item["sha256"]:
            raise ValueError(f"input {name!r}: {path.name} is not the file its sha256 names")
        ref = {"kind": item["kind"], **{k: item[k] for k in keys}}
        out[name] = InputFile(path=path, kind=item["kind"], ref=ref)
    return out


def _hide(settings: dict, secrets: set[str]) -> dict:
    """Settings as provenance keeps them: a secret's value never enters a record."""
    return {k: (REDACTED if k in secrets and v else v) for k, v in settings.items()}


def _program(call) -> dict:
    return {"name": call.name, "version": call.version, "command": call.command}


def _normalise(document: dict) -> dict:
    """The document as it will read back from JSON, so its hash is the stored one's.

    Tuples become lists here; a pipeline must hand back plain Python values.
    """
    return json.loads(json.dumps(document))
