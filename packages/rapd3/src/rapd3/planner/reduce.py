"""`reduce-when-complete`: the standard reduction of every dataset a sender signals.

When a sender's signal makes a dataset complete (`dataset.complete` with `via:
signal`), the rule proposes the standard `mxi-reduce` job on it, the job whose
result is the answer the beamline waits for (signalling note, sections 3.2 and 13).
A dataset added by `rapd3 process` is not signalled: the command queues its own job.
Nothing is proposed for a kind the rule is not set to take, or when the dataset
already has a standard job, as after `complete` corrects an earlier `aborted`.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.planner import JobRequest, View


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipeline: str = Field("mxi-reduce", description="the standard pipeline")
    kinds: list[str] = Field(["run"], description="the dataset kinds it is proposed for")
    settings: dict = Field(default_factory=dict, description="its settings")


class ReduceWhenComplete:
    name: ClassVar[str] = "reduce-when-complete"
    version: ClassVar[str] = "1.0"
    listens: ClassVar[tuple[str, ...]] = ("dataset.complete",)
    Options: ClassVar[type[BaseModel]] = Options

    def propose(self, event: dict, view: View, options: Options) -> list[JobRequest]:
        if event.get("via") != "signal" or event.get("dataset_kind") not in options.kinds:
            return []
        dataset_id = event["dataset_id"]
        if any(job["standard"] for job in view.jobs_for(dataset_id)):
            return []
        return [
            JobRequest(
                pipeline=options.pipeline,
                settings=dict(options.settings),
                dataset_id=dataset_id,
                standard=True,
            )
        ]
