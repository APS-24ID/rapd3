"""Turn one beamline stream entry into the `signal.dataset` the sender would send.

This sends nothing itself: it says what to send, or why there is nothing to send
(`rapd3-redis-signalling.md` sections 1 and 3). Where each value sits in an entry is
set in the site file, because the beamline's format is still being built.
"""

from __future__ import annotations

import glob
import json
import math
import os
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from rapd3_necat.sender.config import SenderConfig, StreamConfig
from rapd3_necat.sender.pictures import PictureEntry, picture_body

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
    unknown: bool = False  # it has a status, which the site file does not map
    carried: list[str] = field(default_factory=list)  # values taken from earlier entries
    waiting: Waiting | None = None  # a signal held until its master file is known
    files: FilesEntry | None = None  # the entry says what became of a series' files
    picture: PictureEntry | None = None  # the entry names a picture of the crystal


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


def _float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _wedges(start: Any, width: Any, offset: Any, frames: Any) -> list[dict[str, Any]] | None:
    """The collection's wedges, in the file's order (ADR 0018): one of `frames`
    images from `start`, or with an `offset` a pair, the second half of the images
    that far from the first. A pair with no frame count is one image each; a single
    wedge with none is one image, as a snapshot of one image sends no count."""
    start, width, offset = _float(start), _float(width), _float(offset)
    if start is None or width is None or width <= 0:
        return None
    try:
        count = int(str(frames)) if frames is not None else None
    except ValueError:
        return None
    if offset is None:
        return [{"start": start, "width": width, "images": count or 1}]
    count = count or 2
    if count % 2:
        return None  # not a pair of equal wedges
    half = count // 2
    return [
        {"start": start, "width": width, "images": half},
        {"start": start + offset, "width": width, "images": half},
    ]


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


@dataclass(frozen=True)
class FilesEntry:
    """What became of a series' files, as the beamline says once its scan has ended."""

    outcome: str  # ready, timeout or error
    series_unique_id: str
    master: str | None = None
    reason: str | None = None


def files_entry(config: SenderConfig, values: dict[str, Any]) -> FilesEntry | None:
    """What an entry says of a series' files, or None if it is about something else."""

    def get(key: str) -> Any:
        path = config.fields.get(key)
        return lookup(values, path) if path else None

    outcome, series = config.files.outcome(get("state")), get("series_unique_id")
    if outcome is None:
        return None
    master, reason = get("master_file"), get("reason")
    return FilesEntry(
        outcome=outcome,
        series_unique_id=str(series) if series is not None else "",
        master=str(master) if master else None,
        reason=str(reason) if reason else None,
    )


def picture_entry(
    config: SenderConfig, stream: StreamConfig, entry_id: str, values: dict[str, Any]
) -> PictureEntry | None:
    """What an entry says of a picture, or None if it is about something else."""

    def get(key: str) -> Any:
        path = config.fields.get(key)
        return lookup(values, path) if path else None

    ready = config.pictures.ready
    if ready is None or str(get("state")) != ready:
        return None

    def text(key: str) -> str | None:
        value = get(key)
        return None if value is None else str(value)

    kind = stream.kind or config.kinds.get(str(get("kind")))
    given = {k: text(k) for k in ("record_id", "session_id", "sample_id", "series_unique_id")}
    given |= {"beamline": stream.beamline, "kind": kind}
    given |= {"mount_seq": _int(get("mount_seq")), "point": _int(get("point"))}
    return picture_body(config.pictures, values, given, entry_id)


@dataclass
class Waiting:
    """A closing signal, held until its series' files are announced or, for a point
    whose file is not named, until its master file is found on disk."""

    stream: str
    entry_id: str
    signal: dict[str, Any]
    series_unique_id: str
    search: str | None  # the glob to look in, if the file's name is not known
    until: datetime  # given up after this
    for_files: bool = False  # waiting for the files to be announced; else, searching

    def as_dict(self) -> dict[str, Any]:
        return {
            "series_unique_id": self.series_unique_id,
            "search": self.search,
            "until": self.until.isoformat(),
            "for_files": self.for_files,
            "signal": self.signal,
        }

    @classmethod
    def from_dict(cls, stream: str, entry_id: str, data: dict[str, Any]) -> Waiting:
        return cls(
            stream=stream,
            entry_id=entry_id,
            signal=data["signal"],
            series_unique_id=data["series_unique_id"],
            search=data["search"],
            until=datetime.fromisoformat(data["until"]),
            for_files=data.get("for_files", False),
        )


# Where an NXmx master written by the detector keeps its series id.
SERIES_ID_PATH = "entry/instrument/detector/detectorSpecific/series_unique_id"
_series_ids: OrderedDict[tuple[str, float], str | None] = OrderedDict()


def series_id_in(path: str) -> str | None:
    """The detector's series id in a master file, or None if it has none or is unreadable.
    Remembered by path and modification time, so a directory is not read again."""
    try:
        mtime = Path(path).stat().st_mtime
    except OSError:
        return None
    key = (path, mtime)
    if key in _series_ids:
        return _series_ids[key]
    # The beamline's data are on NFS, where HDF5's file locks fail.
    os.environ.setdefault("HDF5_USE_FILE_LOCKING", "FALSE")
    import h5py

    try:
        with h5py.File(path, "r") as f:
            value = f[SERIES_ID_PATH][()] if SERIES_ID_PATH in f else None
    except (OSError, KeyError):
        return None
    if isinstance(value, bytes):
        value = value.decode()
    found = None if value is None else str(value)
    _series_ids[key] = found
    while len(_series_ids) > 1000:
        _series_ids.popitem(last=False)
    return found


def find_master(search: str, series_unique_id: str) -> str | None:
    """The file matching `search` that holds this series, newest first."""
    paths = sorted(glob.glob(search), key=_mtime, reverse=True)
    return next((p for p in paths if series_id_in(p) == series_unique_id), None)


def _mtime(path: str) -> float:
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return 0.0


def with_master(config: SenderConfig, signal: dict[str, Any], master: str) -> list[str]:
    """Put a found master file into a waiting signal; returns any problems."""
    body = signal["body"]
    relative, problem = _relative(master, config.storage_root)
    body["files"] = [relative]
    if "modified" not in body:
        modified = _modified_from_disk(master)
        if modified is not None:
            body["modified"] = modified
    return [problem] if problem else []


def settle(config: SenderConfig, held: Waiting, files: FilesEntry | None, now: datetime) -> Reading:
    """What becomes of a signal held for its files: sent with the file named, sent as
    aborted if they failed, or, if they are late (or `files` is None, for never
    announced), sent as it would be without the announcement."""
    signal, reading = held.signal, Reading()
    body = signal["body"]
    if files is not None and files.outcome == "ready" and files.master:
        reading.signal, reading.problems = signal, with_master(config, signal, files.master)
        return reading
    if files is not None and files.outcome == "error":
        reason = f"files not written: {files.reason or 'no reason given'}"
        if not body.get("files"):
            # The hub has heard nothing of a point before it ends.
            reading.no_signal = f"series {held.series_unique_id}: {reason}"
            return reading
        body.update(state="aborted", reason=reason)
        reading.signal = signal
        return reading
    reading.notes.append(f"files of series {held.series_unique_id} not announced in time")
    if body.get("files"):
        # The name made from the template; a worker waits a while for the file itself.
        master = str((config.storage_root or Path()) / body["files"][0])
        if config.stat_files and "modified" not in body:
            modified = _modified_from_disk(master)
            if modified is not None:
                body["modified"] = modified
        reading.signal = signal
    elif held.search and held.for_files:
        reading.waiting = replace(
            held, for_files=False, until=now + timedelta(seconds=config.series.search_for_s)
        )
        reading.no_signal = f"looking for the master file of series {held.series_unique_id}"
    else:
        reading.no_signal = f"no master file for series {held.series_unique_id}"
    return reading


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

    For an action whose record holds one series per point (`[series]`), each
    series is its own dataset. A point ends when the next one is armed: the entry
    naming a new series gives the previous series' `complete`.
    """
    now = now or datetime.now(UTC)
    earlier = earlier or {}
    try:
        own = entry_values(fields, config.payload)
    except ValueError as e:
        return Reading(no_signal=f"payload not readable: {e}")
    values = {**earlier, **own}
    reading = Reading(values=own)

    def get(key: str, among: dict[str, Any] | None = None) -> Any:
        path = config.fields.get(key)
        if not path:
            return None
        value = lookup(values if among is None else among, path)
        if among is None and value is not None and lookup(own, path) is None:
            reading.carried.append(key)
        return value

    record_id = get("record_id")
    reading.record_id = str(record_id) if record_id is not None else None
    reading.carried.clear()

    files = files_entry(config, own)
    if files is not None:
        # It may come when the record has moved on to its next series, so it says
        # nothing of the record's state, and its values are not the record's.
        reading.files, reading.values = files, {}
        reading.no_signal = f"files of series {files.series_unique_id or '?'}: {files.outcome}"
        return reading

    picture = picture_entry(config, stream, entry_id, own)
    if picture is not None:
        # Nor does this: a multipoint record's is written before its point is armed.
        reading.picture, reading.values = picture, {}
        reading.no_signal = picture.problem and f"picture not sent: {picture.problem}"
        return reading

    raw_kind = stream.kind or get("kind")
    series = raw_kind is not None and str(raw_kind) in config.series.actions
    if series:
        previous, current = get("series_unique_id", earlier), get("series_unique_id", own)
        if previous is not None and current is not None and str(previous) != str(current):
            # The next point is armed, so the previous one has ended.
            return _signal(
                config, stream, entry_id, now, reading, earlier, "complete", raw_kind, True
            )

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
        reading.unknown = True
        reading.no_signal = f"state {raw_state!r} not mapped"
        return reading
    reading.carried.clear()
    return _signal(config, stream, entry_id, now, reading, values, state, raw_kind, series)


def _signal(
    config: SenderConfig,
    stream: StreamConfig,
    entry_id: str,
    now: datetime,
    reading: Reading,
    values: dict[str, Any],
    state: str,
    raw_kind: Any,
    series: bool,
) -> Reading:
    """The signal for one collection, or one series of a record, from its values."""
    own = reading.values

    def get(key: str) -> Any:
        path = config.fields.get(key)
        if not path:
            return None
        value = lookup(values, path)
        if value is not None and lookup(own, path) is None:
            reading.carried.append(key)
        return value

    kind = stream.kind or (config.kinds.get(str(raw_kind)) if raw_kind is not None else None)
    if kind is None:
        # The hub refuses a signal with no kind, so none is sent; a kind is mapped
        # once rapd3 has a pipeline for it (a raster, for one).
        reading.no_signal = (
            "no kind in entry" if raw_kind is None else f"kind {raw_kind!r} not mapped"
        )
        return reading
    body: dict[str, Any] = {"state": state, "kind": kind, "storage": config.storage_name}
    record_id = get("record_id")
    detector_series = get("series_unique_id")
    series_unique_id = detector_series if series else None  # what a point is known by
    # A finished scan's files are still being written: wait to hear of them.
    for_files = bool(config.files.ready and state == "complete" and detector_series is not None)

    master = get("master_file")
    search = None
    template_problem = None
    if series:
        # One name per series, which a template cannot give: the beamline's own,
        # else a search of the record's directory once the series is closed.
        if master is None and state in CLOSED and series_unique_id and config.series.search:
            search, template_problem = master_from_template(config.series.search, values)
            if search is not None and not for_files:
                master = find_master(search, str(series_unique_id))
    elif master is None and config.master_file_template:
        master, template_problem = master_from_template(config.master_file_template, values)
    if master is None:
        if series and state == "started":
            # Its file is named only once it is written; the hub learns of the
            # series when it ends.
            reading.no_signal = (
                f"master file of series {series_unique_id} not known until written"
                if series_unique_id is not None
                else "no series id"
            )
            return reading
        quiet = state == "withdrawn" or (series and (state == "anticipated" or search))
        if not quiet:
            missing = "no series id" if series and series_unique_id is None else "no master file"
            reading.problems.append(template_problem or missing)
    else:
        relative, problem = _relative(str(master), config.storage_root)
        body["files"] = [relative]
        if problem:
            reading.problems.append(problem)

    modified = get("modified")
    if for_files:
        pass  # read from the file once it is known to be written
    elif modified is None and state in CLOSED and master is not None and config.stat_files:
        modified = _modified_from_disk(str(master))
        if modified is None:
            # The detector writes its files seconds after the controls say success,
            # and workers wait for them; a name that is never there shows as a job
            # failure. Only noted here, where a wrong file-name template shows too.
            reading.notes.append(f"master file {master} not on disk yet")
    if modified is not None:
        body["modified"] = str(modified)
    elif state in CLOSED and not reading.notes and not search and not for_files:
        reading.problems.append("no modification time")

    body["sender_ref"] = str(record_id) if record_id is not None else f"{stream.name}/{entry_id}"
    body["beamline"] = stream.beamline
    if series and series_unique_id is not None:
        body["source_ids"] = {config.series.system: str(series_unique_id)}
    elif record_id is not None and not (series and state == "anticipated"):
        # A record's anticipation is fulfilled by its first series, whose id it
        # cannot know, so it is matched by sender_ref alone.
        body["source_ids"] = {config.record_system: str(record_id)}
    if detector_series is not None:
        # Sent for every kind, whatever the dataset is known by: outside systems
        # identify the data by it.
        body["series_unique_id"] = str(detector_series)

    mount = get("mount_seq")
    if mount is not None:
        body["mount_seq"] = _int(mount)
    for key in ("run_number", "puck", "sample_position", "session_id", "sample_id"):
        value = get(key)
        if value is not None:
            body[key] = value
    if series:
        point = get("point")
        if point is not None:
            body["point"] = _int(point)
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
    start, width, offset = get("wedge_start"), get("wedge_width"), get("wedge_offset")
    wedges = _wedges(start, width, offset, body.get("expected_frames"))
    if wedges:
        body["wedges"] = wedges
    for key in ("exposure", "transmission"):
        value = _float(get(key))
        if value is not None:
            body[key] = value

    signal = {
        "type": SIGNAL_TYPE,
        "v": SIGNAL_VERSION,
        "msg_id": message_id(stream.name, entry_id),
        "at": now.isoformat(),
        "from": f"sender:{stream.beamline}",
        "body": body,
    }
    if for_files:
        reading.waiting = Waiting(
            stream=stream.name,
            entry_id=entry_id,
            signal=signal,
            series_unique_id=str(detector_series),
            search=search,
            until=now + timedelta(seconds=config.files.wait_s),
            for_files=True,
        )
        reading.no_signal = f"waiting for the files of series {detector_series}"
        return reading
    if search and master is None:
        reading.waiting = Waiting(
            stream=stream.name,
            entry_id=entry_id,
            signal=signal,
            series_unique_id=str(series_unique_id),
            search=search,
            until=now + timedelta(seconds=config.series.search_for_s),
        )
        reading.no_signal = f"waiting for the master file of series {series_unique_id}"
        return reading
    reading.signal = signal
    return reading
