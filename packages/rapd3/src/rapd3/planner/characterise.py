"""`characterise-when-complete`: the characterisation of every snapshot a sender signals.

When a sender's signal makes a snapshot complete (`dataset.complete` with `via:
signal`), the rule proposes the standard `mxi-characterise` job on it (ADR 0018).
The snapshot's wedges, as the sender gave them, go into the job's settings, so the
job says which angles it used and can be run again by hand: the master file's own
angles are wrong for a pair. The exposure and transmission go with them, for the
strategy that joins the pipeline later. Nothing is proposed for another kind, or
when the snapshot already has a standard job.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.planner import JobRequest, View

# What the job takes from the snapshot's meta, as the sender gave it.
FROM_META = ("wedges", "exposure", "transmission")


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipeline: str = Field("mxi-characterise", description="the standard pipeline")
    kinds: list[str] = Field(["snapshot"], description="the dataset kinds it is proposed for")
    settings: dict = Field(default_factory=dict, description="its settings")


class CharacteriseWhenComplete:
    name: ClassVar[str] = "characterise-when-complete"
    version: ClassVar[str] = "1.0"
    listens: ClassVar[tuple[str, ...]] = ("dataset.complete",)
    Options: ClassVar[type[BaseModel]] = Options

    def propose(self, event: dict, view: View, options: Options) -> list[JobRequest]:
        if event.get("via") != "signal" or event.get("dataset_kind") not in options.kinds:
            return []
        dataset_id = event["dataset_id"]
        if any(job["standard"] for job in view.jobs_for(dataset_id)):
            return []
        meta = (view.dataset(dataset_id) or {}).get("meta") or {}
        taken = {k: meta[k] for k in FROM_META if meta.get(k) is not None}
        return [
            JobRequest(
                pipeline=options.pipeline,
                settings=taken | dict(options.settings),
                dataset_id=dataset_id,
                standard=True,
            )
        ]
