"""Turn one beamline stream entry into the `signal.dataset` the sender would send.

The prototype decides nothing and sends nothing: it says what it would have sent,
or why it would have sent nothing (`rapd3-redis-signalling.md` sections 1 and 3).
Where each value sits in an entry is set in the site file, because the beamline's
format is still being built.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from rapd3_necat.sender.config import SenderConfig, StreamConfig

SIGNAL_TYPE = "signal.dataset"
SIGNAL_VERSION = 1

# States after which the file is closed, so `modified` and `frames_written` matter.
CLOSED = ("complete", "aborted")
# A status mapped to this in the site file needs no signal, and says so in the log,
# apart from a status nobody has mapped (such as preparing and armed).
NO_SIGNAL = "none"


@dataclass
class Reading:
    """What the sender made of one entry."""

    signal: dict[str, Any] | None = None
    no_signal: str | None = None  # why no signal would be sent
    problems: list[str] = field(default_factory=list)  # a signal that is incomplete
    notes: list[str] = field(default_factory=list)  # worth knowing, but nothing wrong
    values: dict[str, Any] = field(default_factory=dict)  # this entry's own values
    record_id: str | None = None
    state: str | None = None  # the rapd3 state, if the entry's status is mapped
    carried: list[str] = field(default_factory=list)  # values taken from earlier entries


def message_id(stream: str, entry_id: str) -> str:
    """The same entry always gives the same id, so the hub can drop a redelivery."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"redis-stream:{stream}/{entry_id}"))


def entry_values(fields: dict[str, str], payload: str | None) -> dict[str, Any]:
    """The entry's fields, with the payload field's JSON merged in if there is one."""
    values: dict[str, Any] = dict(fields)
    if payload and payload in fields:
        parsed = json.loads(fields[payload])
        if not isinstance(parsed, dict):
            raise ValueError(f"field {payload!r} holds JSON that is not an object")
        values.update(parsed)
    return values


def lookup(values: dict[str, Any], path: str) -> Any:
    """Find a value by a dotted path, such as `collection.master_file`."""
    if path in values:
        return values[path]
    current: Any = values
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def record_id_of(config: SenderConfig, fields: dict[str, str]) -> str | None:
    """The beamline's record id in an entry, if the site file says where it is."""
    path = config.fields.get("record_id")
    if not path:
        return None
    try:
        value = lookup(entry_values(fields, config.payload), path)
    except ValueError:
        return None
    return None if value is None else str(value)


def _int(value: Any) -> Any:
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        raise KeyError(key)


def master_from_template(template: str, values: dict[str, Any]) -> tuple[str | None, str | None]:
    """The master file path made from other values, and a problem if one is missing."""
    try:
        return template.format_map(_Blank({k: v for k, v in values.items() if v is not None})), None
    except KeyError as e:
        return None, f"no {e.args[0]} for the master file name"


def _relative(path: str, root: Path | None) -> tuple[str, str | None]:
    """The path relative to the storage root, and a problem if it is not under it."""
    if root is None:
        return path, None
    try:
        return str(PurePosixPath(path).relative_to(PurePosixPath(root))), None
    except ValueError:
        return path, f"master file {path} is not under the storage root {root}"


def _modified_from_disk(path: str) -> str | None:
    try:
        mtime = Path(path).stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(mtime, UTC).isoformat()


def interpret(
    config: SenderConfig,
    stream: StreamConfig,
    entry_id: str,
    fields: dict[str, str],
    now: datetime | None = None,
    earlier: dict[str, Any] | None = None,
    started: bool | None = None,
) -> Reading:
    """Say what signal this entry would give, or why it gives none.

    `earlier` holds the values of the same record's earlier entries, which this
    entry's own values override. `started` says whether collecting had begun for
    the record (None if unknown): a failure before it is `withdrawn`, not `aborted`.
    """
    try:
        own = entry_values(fields, config.payload)
    except ValueError as e:
        return Reading(no_signal=f"payload not readable: {e}")
    values = {**(earlier or {}), **own}
    reading = Reading(values=own)

    def get(key: str) -> Any:
        path = config.fields.get(key)
        if not path:
            return None
        value = lookup(values, path)
        if value is not None and lookup(own, path) is None:
            reading.carried.append(key)
        return value

    record_id = get("record_id")
    reading.record_id = str(record_id) if record_id is not None else None
    reading.carried.clear()

    raw_state = stream.state or get("state")
    if raw_state is None:
        reading.no_signal = "no state in entry"
        return reading
    state = stream.state or config.states.get(str(raw_state))
    if state == NO_SIGNAL:
        reading.no_signal = f"state {raw_state!r} needs no signal"
        return reading
    if state == "aborted" and started is False:
        state = "withdrawn"  # it failed before any frame was collected
    reading.state = state
    if state is None:
        reading.no_signal = f"state {raw_state!r} not mapped"
        return reading

    raw_kind = stream.kind or get("kind")
    kind = stream.kind or (config.kinds.get(str(raw_kind)) if raw_kind is not None else None)

    if kind is None:
        # The hub refuses a signal with no kind, so none is sent; a kind is mapped
        # once rapd3 has a pipeline for it (a raster, a multipoint run).
        reading.no_signal = (
            "no kind in entry" if raw_kind is None else f"kind {raw_kind!r} not mapped"
        )
        return reading
    body: dict[str, Any] = {"state": state, "kind": kind, "storage": config.storage_name}

    master = get("master_file")
    template_problem = None
    if master is None and config.master_file_template:
        master, template_problem = master_from_template(config.master_file_template, values)
    if master is None:
        if state != "withdrawn":
            reading.problems.append(template_problem or "no master file")
    else:
        relative, problem = _relative(str(master), config.storage_root)
        body["files"] = [relative]
        if problem:
            reading.problems.append(problem)

    modified = get("modified")
    if modified is None and state in CLOSED and master is not None and config.stat_files:
        modified = _modified_from_disk(str(master))
        if modified is None:
            # The detector writes its files seconds after the controls say success,
            # and workers wait for them; a name that is never there shows as a job
            # failure. Only noted here, where a wrong file-name template shows too.
            reading.notes.append(f"master file {master} not on disk yet")
    if modified is not None:
        body["modified"] = str(modified)
    elif state in CLOSED and not reading.notes:
        reading.problems.append("no modification time")

    body["sender_ref"] = str(record_id) if record_id is not None else f"{stream.name}/{entry_id}"
    body["beamline"] = stream.beamline
    if record_id is not None:
        body["source_ids"] = {config.record_system: str(record_id)}

    for key in ("run_number", "puck", "sample_position", "session_id", "sample_id"):
        value = get(key)
        if value is not None:
            body[key] = value
    for key in ("crystal", "group_name", "expected_start", "reason"):
        value = get(key)
        if value is not None:
            body[key] = str(value)
    for key in ("expected_frames", "frames_written"):
        value = get(key)
        if value is not None:
            body[key] = _int(value)
    if state in CLOSED and "frames_written" not in body:
        reading.problems.append("no frames written")

    reading.signal = {
        "type": SIGNAL_TYPE,
        "v": SIGNAL_VERSION,
        "msg_id": message_id(stream.name, entry_id),
        "at": (now or datetime.now(UTC)).isoformat(),
        "from": f"sender:{stream.beamline}",
        "body": body,
    }
    return reading
