"""`compare-integrations`: the other integrations of each run, for comparison.

When the standard reduction of a collected run has ended, the rule proposes the other
pipelines that answer `reduce` on the same images, so their results can be set side by
side (`/datasets/<id>/compare`). They never delay an answer:

- they are queued only once the standard job has ended, below every other priority;
- none is the standard job, so nothing follows them, as DIMPLE follows the reduction;
- each is proposed only if some worker of the pool has said it takes it, so a site
  without the programs has no jobs waiting for ever.

A standard job that failed, was lost, or was negative is no reason not to try the
others: what one program cannot index another may. They are left out when the crystal
did not diffract, when someone cancelled the standard job, and when a person, not a
rule, asked for it, as `rapd3 process` does.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.planner import JobRequest, View

PIPELINES = ["rapd-integrate", "dials", "xia2", "autoproc"]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipelines: list[str] = Field(PIPELINES, description="the pipelines to propose, in order")
    kinds: list[str] = Field(["run"], description="the dataset kinds they are proposed for")
    settings: dict[str, dict] = Field(
        default_factory=dict, description="settings for each pipeline, by its name"
    )
    priority: int = Field(-10, description="below 0, the priority of the work people wait for")


class CompareIntegrations:
    name: ClassVar[str] = "compare-integrations"
    version: ClassVar[str] = "1.0"
    listens: ClassVar[tuple[str, ...]] = ("job.finished", "job.lost")
    Options: ClassVar[type[BaseModel]] = Options

    def propose(self, event: dict, view: View, options: Options) -> list[JobRequest]:
        if event.get("question") != "reduce" or not event.get("standard"):
            return []
        if event.get("requeued") or event.get("outcome") == "cancelled":
            return []
        negative = (event.get("summary") or {}).get("negative") or {}
        if negative.get("reason") == "no_diffraction":
            return []
        dataset_id = event["dataset_id"]
        dataset = view.dataset(dataset_id)
        if dataset is None or dataset.get("kind") not in options.kinds:
            return []
        jobs = view.jobs_for(dataset_id)
        ended = next((j for j in jobs if j["job_id"] == event["job_id"]), None)
        if ended is None or (ended.get("requester") or {}).get("kind") != "rule":
            return []
        have, taken = {j["pipeline"] for j in jobs}, view.taken()
        return [
            JobRequest(
                pipeline=name,
                settings=dict(options.settings.get(name, {})),
                priority=options.priority,
                dataset_id=dataset_id,
            )
            for name in options.pipelines
            if name in taken and name not in have
        ]
