"""`dimple-after-reduce`: DIMPLE on every standard reduction of a project with a model.

When a dataset's standard `reduce` job is queued and its project holds a model,
the rule proposes a `dimple-refine` job on that job's merged file. The job waits
for the reduction, so a worker can take it, and fetch the model, the moment the
merged file exists. The model is the project's newest; its reference free set is
the newest free set kept for it (`goes_with`), if any. Nothing is proposed for a
project without a model, or when the reduction already has a DIMPLE job.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.planner import JobRequest, View


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipeline: str = Field("dimple-refine", description="the pipeline to propose")
    settings: dict = Field(default_factory=dict, description="its settings")


class DimpleAfterReduce:
    name: ClassVar[str] = "dimple-after-reduce"
    version: ClassVar[str] = "1.0"
    listens: ClassVar[tuple[str, ...]] = ("job.queued",)
    Options: ClassVar[type[BaseModel]] = Options

    def propose(self, event: dict, view: View, options: Options) -> list[JobRequest]:
        if event.get("question") != "reduce" or not event.get("standard"):
            return []
        project = view.project_of(event["dataset_id"])
        if project is None:
            return []
        files = view.project_files(project)
        models = [f for f in files if f["kind"] == "model"]
        if not models:
            return []
        model = models[-1]
        job_id = event["job_id"]
        for job in view.jobs_for(event["dataset_id"]):
            if job["pipeline"] == options.pipeline and any(
                i.get("job_id") == job_id for i in job.get("inputs") or []
            ):
                return []
        inputs = [
            {"as": "merged", "kind": "result", "job_id": job_id, "role": "merged"},
            {"as": "model", "kind": "project_file", "project_id": project, "name": model["name"]},
        ]
        free = [f for f in files if f["kind"] == "free_set" and f["goes_with"] == model["name"]]
        if free:
            inputs.append(
                {
                    "as": "free_set",
                    "kind": "project_file",
                    "project_id": project,
                    "name": free[-1]["name"],
                }
            )
        return [
            JobRequest(
                pipeline=options.pipeline,
                settings=dict(options.settings),
                priority=event.get("priority", 0),
                inputs=inputs,
            )
        ]
