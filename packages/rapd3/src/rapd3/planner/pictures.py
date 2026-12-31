"""`draw-dimple-pictures`: pictures of the largest sites, once DIMPLE has its answer.

When a `dimple-refine` job has succeeded and found density the model does not explain,
the rule proposes a `dimple-pictures` job on its model and maps, for its two largest
sites, as DIMPLE itself draws two. It is queued below the fits, and only if some worker
takes it: drawing needs Coot, which not every machine has (ADR 0028).
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.planner import JobRequest, View

BELOW = 2  # below DIMPLE, and below the program that runs beside it


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipeline: str = Field("dimple-pictures", description="the pipeline to propose")
    after: str = Field("dimple-refine", description="the pipeline whose results it draws")
    sites: int = Field(2, ge=1, le=4, description="how many sites, the largest first")


class DrawDimplePictures:
    name: ClassVar[str] = "draw-dimple-pictures"
    version: ClassVar[str] = "1.0"
    listens: ClassVar[tuple[str, ...]] = ("job.finished",)
    Options: ClassVar[type[BaseModel]] = Options

    def propose(self, event: dict, view: View, options: Options) -> list[JobRequest]:
        if event.get("pipeline") != options.after or event.get("outcome") != "succeeded":
            return []
        blobs = (event.get("summary") or {}).get("blobs") or []
        if not blobs or options.pipeline not in view.taken():
            return []
        job_id = event["job_id"]
        for job in view.jobs_for(event["dataset_id"]):
            if job["pipeline"] == options.pipeline and any(
                i.get("job_id") == job_id for i in job.get("inputs") or []
            ):
                return []
        fit = view.job(job_id) or {}
        return [
            JobRequest(
                pipeline=options.pipeline,
                settings={"sites": [list(b["position"]) for b in blobs[: options.sites]]},
                priority=(fit.get("priority") or 0) - BELOW,
                inputs=[
                    {"as": "model", "kind": "result", "job_id": job_id, "role": "model"},
                    {"as": "maps", "kind": "result", "job_id": job_id, "role": "map_coefficients"},
                ],
            )
        ]
