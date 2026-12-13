"""A result: what a finished job produced, kept as it was made (rapd3-result-summary.md).

Its `record_hash` is sha256 over the canonical JSON of the stored document
(ADR 0007): the ids, the summary and its version, the display blocks, the file
references with their sha256, the provenance with its input hash and the record
hashes of the results it was built on, and what it supersedes. Annotations and
copied display values are kept outside it. The hash is always taken over the
document as stored, never by passing a stored result through a newer model.
"""

import hashlib
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError, model_validator

from rapd3.contract.base import Model, Sha256, sha256_of
from rapd3.contract.blocks import BLOCKS_LIMIT, validate_blocks
from rapd3.contract.files import FileRef
from rapd3.contract.provenance import Provenance, input_hash
from rapd3.contract.roles import check_file, missing_roles, roles_for
from rapd3.contract.summaries import summary_model

# Kept beside a result, outside its hash: corrections touch no hash.
UNHASHED = frozenset({"record_hash", "annotations"})


class Result(Model):
    result_id: str = Field(min_length=1)
    job_id: str = Field(min_length=1)
    question: str = Field(min_length=1)
    summary_version: str = Field(min_length=1, description='e.g. "reduce/1"')
    summary: dict[str, Any]
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    files: list[FileRef]
    provenance: Provenance
    supersedes: str | None = Field(None, description="the result_id this one corrects")
    record_hash: Sha256 | None = None
    annotations: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self):
        model = summary_model(self.summary_version)
        if model.question != self.question:
            raise ValueError(f"{self.summary_version} does not answer {self.question}")
        if self.provenance.request.question != self.question:
            raise ValueError("the request asked a different question")
        return self


def hashed_content(document: dict) -> dict:
    return {k: v for k, v in document.items() if k not in UNHASHED}


def record_hash(document: dict) -> str:
    """The record hash of a stored result document."""
    return sha256_of(hashed_content(document))


def seal(document: dict) -> dict:
    """The document with its input hash and record hash set, as the hub stores it."""
    sealed = dict(document)
    sealed["provenance"] = dict(document["provenance"])
    sealed["provenance"]["input_hash"] = input_hash(sealed["provenance"])
    sealed["record_hash"] = record_hash(sealed)
    return sealed


def file_sha256(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def check_result(
    document: dict,
    files: dict[str, Path] | None = None,
    *,
    blocks_limit: int = BLOCKS_LIMIT,
    all_files: bool = False,
) -> list[str]:
    """Every reason the hub would refuse a finished job's result; empty if none.

    `files` maps each file reference's name to where the hub holds it, to check
    sha256, size and hand-over format. A file that is not given is not checked,
    unless `all_files`: the hub must hold every file a result names.
    """
    problems: list[str] = []
    try:
        result = Result.model_validate(document)
    except ValidationError as error:
        return [f"result invalid: {first_error(error)}"]

    outcome = result.provenance.execution.outcome
    try:
        summary = summary_model(result.summary_version).model_validate(result.summary)
    except ValidationError as error:
        problems.append(f"summary invalid: {first_error(error)}")
    else:
        if (summary.negative is not None) != (outcome == "negative"):
            problems.append(f"summary and outcome disagree: outcome is {outcome}")

    try:
        validate_blocks(result.blocks, limit=blocks_limit)
    except (ValidationError, ValueError) as error:
        problems.append(f"display blocks invalid: {first_error(error)}")

    roles = roles_for(result.question)
    present = {f.role for f in result.files}
    for f in result.files:
        if f.role not in roles:
            problems.append(f"{f.name}: {result.question} has no file role {f.role!r}")
    for role in missing_roles(result.question, outcome, present):
        problems.append(f"missing required file role {role}")
    for block in result.blocks:
        if block.get("type") == "image" and block.get("role") not in (None, *present):
            problems.append(f"image block {block.get('title')!r} shows absent role")

    for f in result.files:
        path = (files or {}).get(f.name)
        if path is None or not path.is_file():
            if all_files:
                problems.append(f"{f.name}: the file was not received")
            continue
        sha, size = file_sha256(path)
        if (sha, size) != (f.sha256, f.size):
            problems.append(f"{f.name}: sha256 or size does not match the file")
            continue
        if f.role in roles:
            why = check_file(result.question, f.role, path)
            if why:
                problems.append(f"{f.name} ({f.role}): {why}")

    expected = input_hash(document["provenance"])
    if result.provenance.input_hash != expected:
        problems.append("input_hash does not match the provenance")
    if result.record_hash is not None and result.record_hash != record_hash(document):
        problems.append("record_hash does not match the document")
    return problems


def first_error(error: Exception) -> str:
    """The first thing wrong, as `where: what`."""
    if isinstance(error, ValidationError):
        e = error.errors()[0]
        where = ".".join(str(p) for p in e["loc"])
        return f"{where}: {e['msg']}" if where else e["msg"]
    return str(error)
