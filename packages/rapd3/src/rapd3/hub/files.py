"""Result files the hub holds itself: uploaded by a worker that cannot reach the results location.

A file reference `{"kind": "hub", "url": "jobs/<job id>/<attempt>/files/<name>"}`
names it, relative to the hub's address; the hub keeps it at
`<files>/<job id>.<attempt>/<name>`.
"""

import re
from pathlib import Path

URL = re.compile(r"^jobs/([0-9a-f]{24}|[0-9a-f]{32})/(\d+)/files/([^/]+)$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")


def hub_url(job_id: str, attempt: int, name: str) -> str:
    return f"jobs/{job_id}/{attempt}/files/{name}"


def held_path(root: Path, job_id: str, attempt: int, name: str) -> Path:
    """Where the hub keeps a received file. Refuses names that would leave the folder."""
    if not NAME.match(name):
        raise ValueError(f"not a file name rapd3 accepts: {name!r}")
    return Path(root) / f"{job_id}.{attempt}" / name


def resolve(root: Path, url: str) -> Path | None:
    match = URL.match(url)
    if match is None:
        return None
    job_id, attempt, name = match.groups()
    try:
        return held_path(root, job_id, int(attempt), name)
    except ValueError:
        return None
