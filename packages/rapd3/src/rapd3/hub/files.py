"""Files the hub holds itself.

Result files uploaded by a worker that cannot reach the results location: a file
reference `{"kind": "hub", "url": "jobs/<job id>/<attempt>/files/<name>"}` names
one, relative to the hub's address; the hub keeps it at
`<files>/<job id>.<attempt>/<name>`.

Project files, such as a reference model: kept at `<projects>/<project id>/<name>`,
the storage location named `projects`, which is the layout `rapd3 verify
--projects` reads.
"""

import re
from pathlib import Path

URL = re.compile(r"^jobs/([0-9a-f]{24}|[0-9a-f]{32})/(\d+)/files/([^/]+)$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")


PROJECTS = "projects"
ID = re.compile(r"^[0-9a-f]{24}$")


def project_path(root: Path, project_id: str, name: str) -> Path:
    """Where the hub keeps a project file. Refuses ids and names that would leave the folder."""
    if not ID.match(project_id):
        raise ValueError(f"not a project id: {project_id!r}")
    if not NAME.match(name):
        raise ValueError(f"not a file name rapd3 accepts: {name!r}")
    return Path(root) / project_id / name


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
