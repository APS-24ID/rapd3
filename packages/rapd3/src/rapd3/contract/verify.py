"""`rapd3 verify`: check a result back through its lineage to the data (ADR 0007).

It recomputes each result's hashes from the stored document, checks the files it
can read against their sha256, follows each input result back to the data, and
checks the result's place in the ledger. What it cannot reach it reports as not
checked, so a result whose inputs live on storage it cannot read is partly
verified, never passed. A matching hash shows a result is unchanged, not that it
is right.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from rapd3.contract import ledger
from rapd3.contract.provenance import input_hash
from rapd3.contract.result import file_sha256, record_hash
from rapd3.contract.summaries import summary_model

OK, FAILED, UNCHECKED = "ok", "failed", "not checked"


@dataclass
class Check:
    status: str
    what: str
    depth: int = 0


@dataclass
class Verification:
    checks: list[Check] = field(default_factory=list)

    def add(self, status: str, what: str, depth: int) -> None:
        self.checks.append(Check(status, what, depth))

    @property
    def failed(self) -> bool:
        return any(c.status == FAILED for c in self.checks)

    @property
    def partial(self) -> bool:
        return any(c.status == UNCHECKED for c in self.checks)

    @property
    def verdict(self) -> str:
        if self.failed:
            return "failed"
        return "partly verified" if self.partial else "verified"


def load_results(folder: Path | None) -> dict[str, dict]:
    """Result documents in a folder, by job id."""
    found: dict[str, dict] = {}
    for path in sorted(folder.glob("*.json")) if folder else []:
        try:
            doc = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(doc, dict) and "job_id" in doc and "record_hash" in doc:
            found[doc["job_id"]] = doc
    return found


def verify(
    document: dict,
    *,
    results: dict[str, dict] | None = None,
    storages: dict[str, Path] | None = None,
    ledger_path: Path | None = None,
    projects: Path | None = None,
    data: bool = True,
    hub_files: Path | None = None,
) -> Verification:
    """`projects` holds project files as <project_id>/<name>, as the hub keeps them;
    `hub_files` the files workers sent the hub (`rapd3.hub.files`)."""
    v = Verification()
    reach = _Reach(results or {}, storages or {}, projects, data, hub_files)
    _result(v, document, reach, depth=0, seen=set())
    if ledger_path is None:
        v.add(UNCHECKED, "ledger: none given (--ledger)", 0)
    else:
        entries = ledger.read(ledger_path)
        broken = ledger.check(entries)
        for problem in broken:
            v.add(FAILED, f"ledger: {problem}", 0)
        entry = ledger.find(entries, document.get("record_hash", ""))
        if entry is None:
            v.add(FAILED, "ledger: the record hash is not in it", 0)
        elif not broken:
            v.add(OK, f"ledger: entry {entry.seq} of {len(entries)}, chain whole", 0)
    return v


@dataclass
class _Reach:
    """What this machine can read."""

    results: dict[str, dict]
    storages: dict[str, Path]
    projects: Path | None
    data: bool
    hub_files: Path | None = None


def _result(v, doc, reach: _Reach, *, depth, seen) -> None:
    name = f"result {doc.get('result_id')} (job {doc.get('job_id')})"
    d = depth + 1
    stored = doc.get("record_hash")
    if stored == record_hash(doc):
        v.add(OK, f"{name}: record hash", depth)
    else:
        v.add(FAILED, f"{name}: record hash does not match the document", depth)

    provenance = doc.get("provenance", {})
    try:
        same = provenance.get("input_hash") == input_hash(provenance)
    except (KeyError, TypeError):
        same = False
    v.add(OK if same else FAILED, "input hash" + ("" if same else " does not match"), d)

    try:
        summary_model(doc["summary_version"]).model_validate(doc["summary"])
        v.add(OK, f"summary is valid {doc['summary_version']}", d)
    except (KeyError, ValueError, ValidationError) as error:
        v.add(FAILED, f"summary: {str(error).splitlines()[0]}", d)

    for f in doc.get("files", []):
        _file(v, f, reach, d)

    for i in provenance.get("inputs", []):
        if i.get("kind") == "dataset":
            _dataset(v, i, reach.data, d)
        elif i.get("kind") == "project_file":
            _project_file(v, i, reach.projects, d)
        elif i.get("kind") == "result":
            _input_result(v, i, reach, depth=d, seen=seen)


def _file(v, f, reach: _Reach, depth) -> None:
    from rapd3.hub.files import resolve

    label = f"file {f.get('name')} ({f.get('role')})"
    where = f.get("where", {})
    if where.get("kind") == "hub":
        if reach.hub_files is None:
            v.add(UNCHECKED, f"{label}: on the hub (--hub-files)", depth)
            return
        path = resolve(reach.hub_files, where.get("url", ""))
        if path is None:
            v.add(FAILED, f"{label}: not a hub file address: {where.get('url')}", depth)
            return
    else:
        root = reach.storages.get(where.get("storage"))
        if root is None:
            v.add(
                UNCHECKED, f"{label}: storage {where.get('storage')!r} not given (--storage)", depth
            )
            return
        path = root / where["path"]
    if not path.is_file():
        v.add(FAILED, f"{label}: missing from {path}", depth)
        return
    sha, size = file_sha256(path)
    if (sha, size) == (f.get("sha256"), f.get("size")):
        v.add(OK, f"{label}: sha256", depth)
    else:
        v.add(FAILED, f"{label}: sha256 or size differs", depth)


def _dataset(v, i, data, depth) -> None:
    label = f"dataset {i.get('dataset_id')}"
    if not data:
        v.add(UNCHECKED, f"{label}: data not hashed (--no-data)", depth)
        return
    folder = Path(i.get("master", "")).parent
    if not folder.is_dir():
        v.add(UNCHECKED, f"{label}: cannot read {folder}", depth)
        return
    bad = []
    for f in i.get("files", []):
        path = folder / f["name"]
        if not path.is_file():
            bad.append(f"{f['name']} missing")
        elif file_sha256(path) != (f["sha256"], f["size"]):
            bad.append(f"{f['name']} differs")
    if bad:
        v.add(FAILED, f"{label}: {', '.join(bad)}", depth)
    else:
        v.add(OK, f"{label}: {len(i.get('files', []))} files, sha256", depth)


def _project_file(v, i, projects: Path | None, depth) -> None:
    label = f"project file {i.get('project_id')}/{i.get('name')}"
    if projects is None:
        v.add(UNCHECKED, f"{label}: no project files given (--projects)", depth)
        return
    path = projects / str(i.get("project_id")) / str(i.get("name"))
    if not path.is_file():
        v.add(FAILED, f"{label}: missing from {path}", depth)
    elif file_sha256(path)[0] == i.get("sha256"):
        v.add(OK, f"{label}: sha256", depth)
    else:
        v.add(FAILED, f"{label}: sha256 differs", depth)


def _input_result(v, i, reach: _Reach, *, depth, seen) -> None:
    job = i.get("job_id")
    doc = reach.results.get(job)
    if doc is None:
        v.add(UNCHECKED, f"input job {job}: its result was not found (--results)", depth)
        return
    if doc.get("record_hash") != i.get("record_hash"):
        v.add(FAILED, f"input job {job}: its record hash is not the one this result used", depth)
        return
    used = [f for f in doc.get("files", []) if f.get("role") == i.get("role")]
    if not any(f.get("sha256") == i.get("sha256") for f in used):
        v.add(FAILED, f"input job {job}: no {i.get('role')} file with the sha256 used", depth)
        return
    if job in seen:
        return
    seen.add(job)
    _result(v, doc, reach, depth=depth, seen=seen)


def format_verification(v: Verification) -> str:
    width = max(len(s) for s in (OK, FAILED, UNCHECKED))
    lines = [f"{c.status:<{width}}  {'  ' * c.depth}{c.what}" for c in v.checks]
    lines.append(f"\n{v.verdict}")
    return "\n".join(lines)
