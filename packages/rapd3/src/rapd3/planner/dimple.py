"""`dimple-after-reduce`: DIMPLE on every standard reduction of a project with a model.

When a dataset's standard `reduce` job is queued and its project holds a model,
the rule proposes a `dimple-refine` job on that job's merged file, and beside it one
for each other pipeline that places a model and that some worker takes (ADR 0027). They
wait for the reduction, so a worker can take one, and fetch the model, the moment the
merged file exists. The model is the project's newest; its reference free set is
the newest free set kept for it (`goes_with`), if any. Nothing is proposed for a
project without a model, or when the reduction already has such a job.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.planner import JobRequest, View
from rapd3.planner.fit import fits, newest_model, project_file


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipeline: str = Field("dimple-refine", description="the pipeline to propose")
    settings: dict = Field(default_factory=dict, description="its settings")
    beside: list[str] = Field(
        ["sherd-place"], description="others to propose too, each if some worker takes it"
    )
    beside_settings: dict[str, dict] = Field(
        default_factory=dict, description="settings for each of those, by its name"
    )


class DimpleAfterReduce:
    name: ClassVar[str] = "dimple-after-reduce"
    version: ClassVar[str] = "1.1"
    listens: ClassVar[tuple[str, ...]] = ("job.queued",)
    Options: ClassVar[type[BaseModel]] = Options

    def propose(self, event: dict, view: View, options: Options) -> list[JobRequest]:
        if event.get("question") != "reduce" or not event.get("standard"):
            return []
        project = view.project_of(event["dataset_id"])
        if project is None:
            return []
        model, free_set = newest_model(view.project_files(project))
        if model is None:
            return []
        taken = view.taken() if options.beside else set()
        return fits(
            view,
            event["dataset_id"],
            event["job_id"],
            pipelines=[options.pipeline, *(p for p in options.beside if p in taken)],
            model=project_file(project, model),
            free_set=free_set,
            settings={**options.beside_settings, options.pipeline: options.settings},
            priority=event.get("priority", 0),
        )
