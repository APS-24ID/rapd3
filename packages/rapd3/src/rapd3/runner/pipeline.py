"""What a pipeline is (rapd3-rebuild.md section 5.2).

A pipeline answers one question by calling wrappers. It declares the question
and its summary version, its settings as a Pydantic model, and the wrappers it
uses, and provides `run`, which is given a context and returns its summary,
display blocks and files. It knows nothing of the hub, the queue, the database,
the site or any cluster software, and starts no program except through a
wrapper, which starts it through the runner.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, ClassVar, Protocol

from pydantic import BaseModel

from rapd3.runner.programs import Runner

ENTRY_POINTS = "rapd3.pipelines"
DEFAULT_TIME_LIMIT_S = 3600.0


class Wrapper(Protocol):
    """One program: its name, the oldest version it works with, and how to ask the version.

    `minimum` is optional (None: any version); a site may set a higher one. So is
    `problem(path)`: why the program found there cannot be used here, such as a plug-in
    or a licence it lacks, or None if it can.
    """

    program: ClassVar[str]
    minimum: ClassVar[str | None]

    @staticmethod
    def probe(program: str) -> str | None: ...


@dataclass
class DatasetRequest:
    """The images a job is given: a master file and an image range."""

    dataset_id: str
    master: Path
    first: int | None = None
    last: int | None = None


@dataclass
class InputFile:
    """A file a job is given besides its images: from another job's result, or a project.

    `ref` is the input as provenance records it: for a result, its job id, role,
    sha256 and record hash; for a project file, its project id, name and sha256.
    """

    path: Path
    kind: str  # result or project_file
    ref: dict

    @property
    def name(self) -> str:
        """What the file is called: provenance names a result's file by its role."""
        return self.ref.get("name") or self.path.name

    @property
    def source(self) -> dict:
        """Whose file it is, as a summary says: a project's, or a job's."""
        return {k: self.ref[k] for k in ("project_id", "job_id") if k in self.ref}


class Negative(Exception):
    """The crystal said no: the job ends `negative` with what it got so far."""

    def __init__(
        self,
        reason: str,
        message: str,
        summary: dict | None = None,
        files: list["OutFile"] | None = None,
        blocks: list[dict] | None = None,
    ):
        super().__init__(f"{reason}: {message}")
        self.reason = reason
        self.message = message
        self.summary = summary or {}
        self.files = files or []
        self.blocks = blocks or []


class Failed(Exception):
    """Software trouble: the job ends `failed`, naming the step and the reason."""

    def __init__(self, step: str, reason: str):
        super().__init__(f"{step}: {reason}")
        self.step = step
        self.reason = reason


@dataclass
class Context:
    """What a pipeline is given. `dataset` is None for a pipeline that reads no images;
    `inputs` holds its other files by the names it declares in `needs`."""

    workdir: Path
    dataset: DatasetRequest | None
    settings: Any
    runner: Runner
    threads: int = 0
    gpu: bool = False
    progress: Callable[[str, dict], None] = lambda step, partial: None
    inputs: dict[str, InputFile] = field(default_factory=dict)


@dataclass
class OutFile:
    role: str
    path: Path
    format: str
    label: str | None = None


@dataclass
class Output:
    summary: dict
    files: list[OutFile]
    blocks: list[dict] = field(default_factory=list)


class Pipeline(Protocol):
    """A pipeline. Two declarations are optional: `reads_images` (default True), and
    `needs`, the files it takes besides images, by name: each `result:<role>` for a
    file of another job's result, or `project_file` for a file of a project; with a
    trailing `?` (`project_file?`) the file may be left out, and with `*` there may be
    any number, given as `<name>.1`, `<name>.2` and so on. `a|b` takes either kind.

    Two more are for pipelines that hold a machine for long. `time_limit_s` is how long
    a job of it may take when its requester does not say (default: an hour). With
    `named_only`, a worker takes it only when told to by name (`--takes`), so a worker
    that takes everything installed is not given it unasked.
    """

    name: ClassVar[str]
    version: ClassVar[str]
    question: ClassVar[str]
    summary_version: ClassVar[str]
    Settings: ClassVar[type[BaseModel]]
    wrappers: ClassVar[tuple[type, ...]]
    uses_gpu: ClassVar[bool]

    def run(self, ctx: Context) -> Output: ...


def reads_images(pipeline: type) -> bool:
    return getattr(pipeline, "reads_images", True)


def time_limit_s(pipeline: type) -> float:
    return getattr(pipeline, "time_limit_s", DEFAULT_TIME_LIMIT_S)


# What a worker says of such a pipeline that it was not told to take: a choice, not a fault.
NOT_NAMED = "taken only when named with --takes"


def named_only(pipeline: type) -> bool:
    return getattr(pipeline, "named_only", False)


def kinds_of(pipeline: type, name: str) -> list[str] | None:
    """The kinds an input given as `name` may be, or None if the pipeline takes none
    by that name: one of a needed name with `*`, such as `candidate.3`, is of its kind."""
    declared = getattr(pipeline, "needs", {})
    said = declared.get(name)
    if said is None or said.endswith("*"):
        stem, dot, number = name.rpartition(".")
        said = declared.get(stem) if dot and number.isdecimal() else None
        if said is None or not said.endswith("*"):
            return None
    return said.rstrip("?*").split("|")


def wrong_kind(item: dict, kinds: list[str]) -> str | None:
    """What an input should have been, if it is of none of these kinds."""
    said = "project_file" if item.get("kind") == "project_file" else None
    if item.get("kind") == "result":
        said = f"result:{item.get('role')}"
    return None if said in kinds else in_words(kinds)


def in_words(kinds: list[str]) -> str:
    return " or ".join(
        "a project file" if k == "project_file" else f"a result's {k.removeprefix('result:')}"
        for k in kinds
    )


def required(pipeline: type) -> list[str]:
    """The names of the files it cannot run without."""
    return [k for k, v in getattr(pipeline, "needs", {}).items() if not v.endswith(("?", "*"))]


def find_pipeline(name: str) -> type:
    """An installed pipeline by name, from the `rapd3.pipelines` entry points."""
    found = {ep.name: ep for ep in entry_points(group=ENTRY_POINTS)}
    if name not in found:
        known = ", ".join(sorted(found)) or "none installed"
        raise LookupError(f"no pipeline {name!r}; installed: {known}")
    return found[name].load()


def installed() -> list[str]:
    return sorted(ep.name for ep in entry_points(group=ENTRY_POINTS))


def describe(pipeline: type) -> dict:
    """The declaration `rapd3 describe` prints."""
    return {
        "name": pipeline.name,
        "version": pipeline.version,
        "question": pipeline.question,
        "summary_version": pipeline.summary_version,
        "programs": [w.program for w in pipeline.wrappers],
        "uses_gpu": pipeline.uses_gpu,
        "reads_images": reads_images(pipeline),
        "needs": dict(getattr(pipeline, "needs", {})),
        "time_limit_s": time_limit_s(pipeline),
        "named_only": named_only(pipeline),
        "settings": pipeline.Settings.model_json_schema(),
    }


def secret_names(settings: BaseModel) -> set[str]:
    """Settings marked secret, as `Field(json_schema_extra={"secret": True})`."""
    return {
        name
        for name, info in type(settings).model_fields.items()
        if isinstance(info.json_schema_extra, dict) and info.json_schema_extra.get("secret")
    }


def secret_values(settings: BaseModel) -> list[str]:
    """Their values, which the runner keeps out of every record."""
    values = (getattr(settings, name) for name in sorted(secret_names(settings)))
    return [str(v) for v in values if v]
