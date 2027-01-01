"""`fit-known-target`: a model placed in the data of a crystal the site knows.

A site lists its known targets, such as the thaumatin it tests its beamlines with: each
a cell, a space group and a model. When a dataset's standard reduction succeeds and its
cell and symmetry are a target's, the rule proposes DIMPLE and sherd on its merged file
with that model (ADR 0027). Nobody has to name the crystal, and a misnamed file is
recognised all the same.

It is for crystals nobody has said anything about. Where the dataset's project holds a
model, someone has said what the crystal is, and `dimple-after-reduce` places theirs.
Where the group has a model of its own from an earlier dataset of such a crystal,
`find-known-structure` tries that first, and this rule waits for its answer (ADR 0030).
"""

import math
from typing import Annotated, ClassVar

import gemmi
from pydantic import BaseModel, ConfigDict, Field, field_validator

from rapd3.planner import JobRequest, View
from rapd3.planner.fit import fits, newest_model, project_file

EDGES, ANGLES = ("a", "b", "c"), ("alpha", "beta", "gamma")


class Target(BaseModel):
    """A crystal the site knows, and the model for it."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    cell: tuple[float, float, float, float, float, float] = Field(
        description="a, b, c in Å, then alpha, beta, gamma in degrees"
    )
    space_group: str
    project_id: str = Field(
        pattern="^[0-9a-f]{24}$", description="the project whose files hold the model"
    )
    model: str = Field(min_length=1, description="the project file's name")
    free_set: str | None = Field(None, description="a reference free set, by its file's name")

    @field_validator("space_group")
    @classmethod
    def _known(cls, name: str) -> str:
        if gemmi.find_spacegroup_by_name(name) is None:
            raise ValueError(f"{name!r} is not a space group")
        return name


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")

    targets: list[Target] = Field([], description="the crystals the site knows")
    pipelines: list[str] = Field(
        ["dimple-refine", "sherd-place"],
        description="what to propose, first first, each if some worker takes it",
    )
    settings: dict[str, dict] = Field(
        default_factory=dict, description="settings for each pipeline, by its name"
    )
    within: Annotated[float, Field(gt=0, le=0.1)] = Field(
        0.02, description="how far each edge may be from the target's, as a fraction"
    )
    within_degrees: float = Field(2.0, gt=0, le=10, description="and each angle")


def same_symmetry(found: str, target: str) -> bool:
    """The same lattice and point group. Screw axes may differ: a reduction can take one
    enantiomorph for the other, and both programs settle that with the model."""
    a, b = gemmi.find_spacegroup_by_name(found), gemmi.find_spacegroup_by_name(target)
    if a is None or b is None:
        return False
    return a.point_group_hm() == b.point_group_hm() and a.centring_type() == b.centring_type()


def recognise(summary: dict, options: Options) -> Target | None:
    """The known target with the nearest cell to this `reduce/1` summary's, if one fits."""
    symmetry = summary.get("cell_symmetry") or {}
    symbol = (symmetry.get("space_group") or {}).get("symbol")
    cell = symmetry.get("cell") or {}
    found = [(cell.get(k) or {}).get("value") for k in EDGES + ANGLES]
    if symbol is None or None in found:
        return None

    def distance(target: Target) -> float | None:
        edges = [abs(f / t - 1) for f, t in zip(found[:3], target.cell[:3], strict=True)]
        angles = [abs(f - t) for f, t in zip(found[3:], target.cell[3:], strict=True)]
        if max(edges) > options.within or max(angles) > options.within_degrees:
            return None
        return math.hypot(*edges)

    fitting = [
        (d, i)
        for i, t in enumerate(options.targets)
        if same_symmetry(symbol, t.space_group) and (d := distance(t)) is not None
    ]
    return options.targets[min(fitting)[1]] if fitting else None


class FitKnownTarget:
    name: ClassVar[str] = "fit-known-target"
    version: ClassVar[str] = "1.1"
    listens: ClassVar[tuple[str, ...]] = ("job.finished",)
    Options: ClassVar[type[BaseModel]] = Options

    def propose(self, event: dict, view: View, options: Options) -> list[JobRequest]:
        dataset_id, job_id = event["dataset_id"], event["job_id"]
        summary = event.get("summary") or {}
        own_failed = event.get("question") == "assess" and event.get("outcome") == "negative"
        if own_failed and (summary.get("known_structure") or {}).get("looked_in") == "own":
            asked = (view.job(job_id) or {}).get("inputs") or []
            job_id = next(i["job_id"] for i in asked if i["as"] == "merged")
            summary = view.summary(job_id)
        elif not (
            event.get("question") == "reduce"
            and event.get("standard")
            and event.get("outcome") == "succeeded"
        ):
            return []
        target = recognise(summary, options)
        if target is None:
            return []
        near = {"within": options.within, "within_degrees": options.within_degrees}
        if not own_failed and view.own_models(dataset_id, summary, **near):
            return []
        project = view.project_of(dataset_id)
        if project is not None and newest_model(view.project_files(project))[0]:
            return []
        taken = view.taken()
        job = view.job(job_id) or {}
        return fits(
            view,
            dataset_id,
            job_id,
            pipelines=[p for p in options.pipelines if p in taken],
            model=project_file(target.project_id, target.model),
            free_set=target.free_set,
            settings=options.settings,
            priority=job.get("priority") or 0,
        )
