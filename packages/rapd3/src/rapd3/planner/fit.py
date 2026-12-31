"""What the rules that fit a model to a reduction's data share."""

from rapd3.planner import JobRequest, View


def newest_model(files: list[dict]) -> tuple[str | None, str | None]:
    """A project's newest model by name, and the newest free set kept for it, if any."""
    models = [f for f in files if f["kind"] == "model"]
    if not models:
        return None, None
    model = models[-1]["name"]
    free = [f for f in files if f["kind"] == "free_set" and f["goes_with"] == model]
    return model, free[-1]["name"] if free else None


def project_file(project_id: str, name: str) -> dict:
    return {"kind": "project_file", "project_id": project_id, "name": name}


def fits(
    view: View,
    dataset_id: str,
    job_id: str,
    *,
    pipelines: list[str],
    model: dict,
    free_set: str | None = None,
    settings: dict[str, dict],
    priority: int,
) -> list[JobRequest]:
    """A job for each pipeline on that reduction's merged file, unless it has one already.

    `model` is the input as a job has it: a project's file, or the model of a job's
    result. For the latter, only a job on that same model is one it has already: another
    may have been placed first, and not have fitted.

    Each after the first is a step below it in priority, so with one free worker the first
    is answered first.
    """
    mark = model.get("job_id", job_id)
    have = {
        job["pipeline"]
        for job in view.jobs_for(dataset_id)
        if any(i.get("job_id") == mark for i in job.get("inputs") or [])
    }
    inputs = [
        {"as": "merged", "kind": "result", "job_id": job_id, "role": "merged"},
        {"as": "model", **model},
    ]
    if free_set:
        inputs.append({"as": "free_set", **project_file(model["project_id"], free_set)})
    return [
        JobRequest(
            pipeline=name,
            settings=dict(settings.get(name, {})),
            priority=priority - place,
            inputs=[dict(i) for i in inputs],
        )
        for place, name in enumerate(pipelines)
        if name not in have
    ]
