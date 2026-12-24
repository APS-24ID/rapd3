"""What a worker can run: each pipeline's programs, found on this machine, and their versions.

A pipeline the worker cannot run is not an error: the worker still starts, and
says why in `worker.ready`, so the pool page can show what is missing (plan 3.2).
"""

import shutil
from collections.abc import Callable
from datetime import UTC, datetime

from rapd3.runner.pipeline import find_pipeline, named_only


def version_tuple(version: str | None) -> tuple[int, ...] | None:
    try:
        return tuple(int(p) for p in version.split(".")) if version else None
    except ValueError:
        return None


def probe_programs(pipelines: list[type]) -> dict[str, dict]:
    """Every program the pipelines' wrappers name: path and version, or not found."""
    found: dict[str, dict] = {}
    at = datetime.now(UTC).isoformat(timespec="seconds")
    for pipeline in pipelines:
        for wrapper in pipeline.wrappers:
            if wrapper.program in found:
                continue
            # A suite has no program of its own name: its wrapper says which to look for.
            path = shutil.which(getattr(wrapper, "executable", None) or wrapper.program)
            version = wrapper.probe(path) if path else None
            found[wrapper.program] = {"path": path, "version": version, "probed": at}
            check = getattr(wrapper, "problem", None)
            problem = check(path) if path and check else None
            if problem:
                found[wrapper.program]["problem"] = problem
    return found


def why_not(pipeline: type, programs: dict[str, dict], *, gpu: bool) -> str | None:
    """Why this machine cannot run the pipeline, or None if it can."""
    for wrapper in pipeline.wrappers:
        have = programs.get(wrapper.program) or {}
        if not have.get("path"):
            return f"{wrapper.program} not found"
        if have.get("problem"):
            return have["problem"]
        minimum = getattr(wrapper, "minimum", None)
        if minimum:
            version = version_tuple(have.get("version"))
            if version is None:
                return f"{wrapper.program} did not report its version"
            if version < version_tuple(minimum):
                return f"{wrapper.program} {have['version']} is below {minimum}"
    if getattr(pipeline, "needs_gpu", False) and not gpu:
        return "needs a GPU"
    return None


def capabilities(
    names: list[str],
    *,
    gpu: bool,
    find: Callable[[str], type] = find_pipeline,
    named: bool = True,
) -> tuple[list[str], dict, dict]:
    """The pipelines it can run, why it cannot run the others, and its programs.

    `named`: whether the worker was told these names, or takes whatever is installed.
    """
    pipelines, cannot = [], {}
    for name in names:
        try:
            pipeline = find(name)
            if named_only(pipeline) and not named:
                cannot[name] = "taken only when named with --takes"
                continue
            pipelines.append(pipeline)
        except Exception as error:  # a broken install says so, and the worker carries on
            cannot[name] = f"cannot be loaded: {error}"
    programs = probe_programs(pipelines)
    takes = []
    for pipeline in pipelines:
        reason = why_not(pipeline, programs, gpu=gpu)
        if reason:
            cannot[pipeline.name] = reason
        else:
            takes.append(pipeline.name)
    return takes, cannot, programs
