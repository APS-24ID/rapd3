"""Two rules for a crystal nobody has named (ADR 0028).

`find-known-structure` has the structures it may be compared with the data. When a
standard reduction succeeds and no model is to be placed in it, it proposes a
`find-structure` job: first with the group's own earlier models of such a crystal, and
where there are none, or none fits, with the PDB entries of its cell and symmetry, which
the hub looks up. It does the same when a model someone gave, or the site's own for a
known target, turns out not to fit.

`fit-found-structure` has the model such a job found placed in the data by
sherd. Its R-free, not the match, says whether it is right.
"""

from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.hub.structures import FOUND, cell_of, merged_from
from rapd3.planner import FIND_PIPELINE, FINDS, FindStructures, JobRequest, View
from rapd3.planner.fit import fits, newest_model

FITS_FOUND = "fit-found-structure"


class FindOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    within: Annotated[float, Field(gt=0, le=0.05)] = Field(
        0.05, description="how far each edge may be from an entry's, as a fraction"
    )
    within_degrees: float = Field(2.0, gt=0, le=4, description="and each angle")
    each: int = Field(4, ge=1, le=40, description="entries of the same molecules compared")
    most: int = Field(40, ge=1, le=60, description="and entries in all")
    bad_r_free: float = Field(
        0.4, gt=0, le=1, description="a model placed first has not fitted above this"
    )
    judge: str = Field("sherd-place", description="the pipeline whose fit says so")
    settings: dict = Field(default_factory=dict, description="settings for find-structure")


class FindKnownStructure:
    name: ClassVar[str] = FINDS
    version: ClassVar[str] = "1.0"
    listens: ClassVar[tuple[str, ...]] = ("job.finished", FOUND)
    last: ClassVar[bool] = True  # after those that place a model somebody named
    Options: ClassVar[type[BaseModel]] = FindOptions

    def propose(
        self, event: dict, view: View, options: FindOptions
    ) -> list[JobRequest | FindStructures]:
        if FIND_PIPELINE not in view.taken():
            return []
        if event["kind"] == FOUND:
            return self._compare(event, view, options)
        question, summary = event.get("question"), event.get("summary") or {}
        if question == "reduce":
            if not event.get("standard") or event.get("outcome") != "succeeded":
                return []
            return self._start(event["dataset_id"], event["job_id"], summary, view, options)
        if question == "fit-ligand" and event.get("pipeline") == options.judge:
            return self._after_fit(event, summary, view, options)
        known = summary.get("known_structure") or {}
        if question == "assess" and known.get("looked_in") == "own":
            if event.get("outcome") != "negative":
                return []
            reduction = merged_from(view.job(event["job_id"]) or {})
            if reduction is None or _being_fitted(view, event["dataset_id"], reduction):
                return []
            return self._look(event["dataset_id"], reduction, view, options)
        return []

    def _start(self, dataset_id, reduction, summary, view, options):
        project = view.project_of(dataset_id)
        if project is not None and newest_model(view.project_files(project))[0]:
            return []  # someone said what it is
        if _being_fitted(view, dataset_id, reduction):
            return []  # a crystal the site knows
        near = {"within": options.within, "within_degrees": options.within_degrees}
        own = view.own_models(dataset_id, summary, **near)
        if not own:
            return self._look(dataset_id, reduction, view, options, summary)
        candidates = [({"kind": "result", "job_id": m["job_id"], "role": "model"}, m) for m in own]
        return [self._job(reduction, candidates, view, options, looked_in="own")]

    def _after_fit(self, event, summary, view, options):
        """A model placed first, by a person or for a known target, that did not fit."""
        r_free = ((summary.get("refinement") or {}).get("r_free") or {}).get("after")
        reason = (summary.get("negative") or {}).get("reason")
        if event.get("outcome") == "succeeded":
            if r_free is None or r_free <= options.bad_r_free:
                return []
        elif reason not in ("model_did_not_fit", "cell_mismatch"):
            return []
        job = view.job(event["job_id"]) or {}
        if str((job.get("requester") or {}).get("id")).startswith(f"{FITS_FOUND}@"):
            return []  # it was found, and is not right: there is nothing further to try
        reduction = merged_from(job)
        return self._look(event["dataset_id"], reduction, view, options) if reduction else []

    def _look(self, dataset_id, reduction, view, options, summary=None):
        """Ask the hub for the PDB's entries, unless that has been done."""
        crystal = cell_of(summary or view.summary(reduction))
        if crystal is None or not view.can_find() or _looked(view, dataset_id, reduction):
            return []
        cell, space_group = crystal
        return [
            FindStructures(
                dataset_id=dataset_id,
                reduction=reduction,
                cell=cell,
                space_group=space_group,
                within=options.within,
                within_degrees=options.within_degrees,
                each=options.each,
                most=options.most,
            )
        ]

    def _compare(self, event, view, options):
        """The entries are here: have them compared with the data."""
        reduction = event["reduction"]
        if not event["candidates"] or _looked(view, event["dataset_id"], reduction):
            return []
        candidates = [
            ({"kind": "project_file", "project_id": c["project_id"], "name": c["name"]}, c)
            for c in event["candidates"]
        ]
        said = {k: event.get(k) for k in ("looked_in", "table_date", "missing")}
        return [self._job(reduction, candidates, view, options, **said)]

    def _job(self, reduction, candidates, view, options, **said) -> JobRequest:
        about = ("entry", "job_id", "origin", "protein", "group", "cell_difference")
        files = [{"as": f"candidate.{n}", **f} for n, (f, _) in enumerate(candidates, 1)]
        return JobRequest(
            pipeline=FIND_PIPELINE,
            settings={
                **options.settings,
                **said,
                "within": options.within,
                "candidates": [
                    {k: c[k] for k in about if c.get(k) is not None} for _, c in candidates
                ],
            },
            priority=(view.job(reduction) or {}).get("priority") or 0,
            inputs=[
                {"as": "merged", "kind": "result", "job_id": reduction, "role": "merged"},
                *files,
            ],
        )


def _on(view: View, dataset_id: str, reduction: str, question: str) -> list[dict]:
    jobs = view.jobs_for(dataset_id)
    return [j for j in jobs if j.get("question") == question and merged_from(j) == reduction]


def _being_fitted(view: View, dataset_id: str, reduction: str) -> bool:
    return bool(_on(view, dataset_id, reduction, "fit-ligand"))


def _looked(view: View, dataset_id: str, reduction: str) -> bool:
    """Whether the PDB's entries have been compared with this reduction's data."""
    return any(
        (j.get("settings") or {}).get("looked_in") != "own"
        for j in _on(view, dataset_id, reduction, "assess")
    )


class FitOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipelines: list[str] = Field(
        ["sherd-place"],
        description="what to propose, first first, each if some worker takes it",
    )
    settings: dict[str, dict] = Field(
        default_factory=dict, description="settings for each pipeline, by its name"
    )


class FitFoundStructure:
    name: ClassVar[str] = FITS_FOUND
    version: ClassVar[str] = "1.0"
    listens: ClassVar[tuple[str, ...]] = ("job.finished",)
    Options: ClassVar[type[BaseModel]] = FitOptions

    def propose(self, event: dict, view: View, options: FitOptions) -> list[JobRequest]:
        if event.get("question") != "assess" or event.get("outcome") != "succeeded":
            return []
        if not any(f["role"] == "model" for f in event.get("files") or []):
            return []
        job = view.job(event["job_id"]) or {}
        reduction, taken = merged_from(job), view.taken()
        if reduction is None:
            return []
        return fits(
            view,
            event["dataset_id"],
            reduction,
            pipelines=[p for p in options.pipelines if p in taken],
            model={"kind": "result", "job_id": event["job_id"], "role": "model"},
            settings=options.settings,
            priority=job.get("priority") or 0,
        )
