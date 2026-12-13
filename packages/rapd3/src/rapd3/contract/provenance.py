"""How a result was made (rapd3-result-summary.md section 8; D 5.1).

Four parts: the request, the execution, the lineage and the inputs. A result
without all four is refused. Who asked is named by record id only: names, emails
and free text are kept outside anything hashed (ADR 0007, amended 2026-12-05).
"""

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from rapd3.contract.base import Model, Sha256, canonical_json, sha256_of


class Requester(Model):
    kind: Literal["person", "rule", "agent", "system"]
    id: str = Field(min_length=1, description="a record id, never a name or email")


class Request(Model):
    requester: Requester
    at: str = Field(min_length=1, description="ISO 8601, UTC")
    question: str = Field(min_length=1)
    pipeline: str = Field(min_length=1)
    settings_given: dict[str, Any] = Field(default_factory=dict)
    settings: dict[str, Any] = Field(
        default_factory=dict, description="complete, after site and pipeline defaults"
    )


class Worker(Model):
    id: str = Field(min_length=1)
    host: str | None = None


class ProgramRun(Model):
    """An external program actually run, with its version as it reports it."""

    name: str = Field(min_length=1)
    version: str | None
    command: list[str] = Field(min_length=1)


class Native(Model):
    name: str = Field(min_length=1)
    sha256: Sha256
    format: str = Field(min_length=1)


class ByProgram(Model):
    kind: Literal["program"] = "program"
    program: str = Field(min_length=1)
    command: list[str] = Field(min_length=1)


class ByRapd3(Model):
    kind: Literal["internal"] = "internal"
    function: str = Field(min_length=1, description="rapd3's function, dotted")


class Conversion(Model):
    """A hand-over file made from a program's own file."""

    role: str = Field(min_length=1)
    name: str = Field(min_length=1)
    native: Native
    by: Annotated[ByProgram | ByRapd3, Field(discriminator="kind")]


class Kept(Model):
    """A file the program left, kept on the results location for a while."""

    name: str = Field(min_length=1)
    size: int = Field(ge=0)
    sha256: Sha256
    storage: str = Field(min_length=1)
    key: str = Field(min_length=1)


class Execution(Model):
    pipeline: str = Field(min_length=1)
    pipeline_version: str = Field(min_length=1)
    rapd3_version: str = Field(min_length=1)
    worker: Worker
    started: str = Field(min_length=1)
    ended: str = Field(min_length=1)
    outcome: Literal["succeeded", "negative"]
    programs: list[ProgramRun] = Field(default_factory=list)
    conversions: list[Conversion] = Field(default_factory=list)
    natives: list[Kept] = Field(default_factory=list)


class DataFile(Model):
    name: str = Field(min_length=1)
    sha256: Sha256
    size: int = Field(ge=0)


class DatasetInput(Model):
    """Diffraction images: the master file and image range, and every file's sha256."""

    kind: Literal["dataset"] = "dataset"
    dataset_id: str = Field(min_length=1)
    master: str = Field(min_length=1)
    first: int = Field(ge=1)
    last: int = Field(ge=1)
    files: list[DataFile] = Field(min_length=1)


class ResultInput(Model):
    """A file of another job's result, by role; never a path."""

    kind: Literal["result"] = "result"
    job_id: str = Field(min_length=1)
    role: str = Field(min_length=1)
    sha256: Sha256
    record_hash: Sha256


class ProjectFileInput(Model):
    kind: Literal["project_file"] = "project_file"
    project_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    sha256: Sha256


Input = Annotated[DatasetInput | ResultInput | ProjectFileInput, Field(discriminator="kind")]


class Provenance(Model):
    request: Request
    execution: Execution
    lineage: list[str] = Field(description="job ids of the results this one was built on")
    inputs: list[Input] = Field(min_length=1)
    input_hash: Sha256

    @model_validator(mode="after")
    def _lineage(self):
        jobs = sorted({i.job_id for i in self.inputs if isinstance(i, ResultInput)})
        if sorted(set(self.lineage)) != jobs or len(self.lineage) != len(jobs):
            raise ValueError("lineage is the job ids of the result inputs, each once")
        return self


def input_hash(provenance: dict) -> str:
    """sha256 over what the job was asked to do, leaving out where, when and for whom.

    The pipeline and its version, the complete settings, each input result's
    record hash and file, the checksums of the data and project files, and the
    program versions. Order does not count. Two jobs with the same input hash
    were asked the same thing: a cache key, and a way to see non-determinism.
    """
    execution = provenance["execution"]
    inputs = []
    for i in provenance["inputs"]:
        if i["kind"] == "dataset":
            inputs.append(
                {
                    "kind": "dataset",
                    "first": i["first"],
                    "last": i["last"],
                    "files": sorted(f["sha256"] for f in i["files"]),
                }
            )
        elif i["kind"] == "result":
            inputs.append(
                {
                    "kind": "result",
                    "role": i["role"],
                    "sha256": i["sha256"],
                    "record_hash": i["record_hash"],
                }
            )
        else:
            inputs.append({"kind": "project_file", "sha256": i["sha256"]})
    programs = {(p["name"], p["version"]) for p in execution.get("programs", [])}
    asked = {
        "pipeline": execution["pipeline"],
        "pipeline_version": execution["pipeline_version"],
        "settings": provenance["request"]["settings"],
        "inputs": sorted(inputs, key=canonical_json),
        "programs": [{"name": n, "version": v} for n, v in sorted(programs, key=str)],
    }
    return sha256_of(asked)
