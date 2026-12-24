"""Pictures of the crystal: what an entry says of one, and its file (ADR 0024).

The beamline writes an entry once a picture's file is written. The sender sends the file
itself, since the hub may run where the beamline's storage is not. The entry changes
nothing of its record: it may come before, between or after the record's other entries,
and for a multipoint record names a point that has not started.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from rapd3.picture import MOST_BYTES, SIGNAL_TYPE, NotAPicture, carried, look, number
from rapd3_necat.sender.config import PicturesConfig

SIGNAL_VERSION = 1


class CannotRead(Exception):
    """A picture that could not be read this time, and why."""


@dataclass
class PictureEntry:
    """A picture's entry: its file, and the signal's body but for the picture itself."""

    path: str | None
    body: dict[str, Any]
    problem: str | None = None  # why it can never be sent


@dataclass
class Waiting:
    """A picture still to be sent."""

    entry: PictureEntry
    msg_id: str
    sender: str
    tries: int = 0
    after: float = 0.0  # on the monotonic clock: not tried again before it


def picture_body(
    config: PicturesConfig, values: dict[str, Any], given: dict[str, Any], entry_id: str
) -> PictureEntry:
    """What an entry says of its picture. `given`: what the site file's `[fields]` find
    in it, by rapd3's names. An entry with no time gives when it was written."""

    def get(name: str) -> Any:
        return values.get(config.fields.get(name, name))

    body = {k: v for k, v in given.items() if v is not None}
    body["taken_at"] = str(get("taken_at") or _written(entry_id))
    if get("action") is not None:
        body["action"] = str(get("action"))
    for name in ("omega", "kappa", "phi", "zoom"):
        if (value := number(get(name))) is not None:
            body[name] = value
    for name, parts in (
        ("um_per_px", ("um_per_px_x", "um_per_px_y")),
        ("beam_px", ("beam_x_px", "beam_y_px")),
        ("sample_um", ("sample_x_um", "sample_y_um", "sample_z_um")),
    ):
        found = [number(get(p)) for p in parts]
        if None not in found:
            body[name] = found
    if get("dark") is not None:
        body["dark"] = str(get("dark")).lower() in ("1", "true", "yes")
    path = get("image_file")
    problem = None
    if not body.get("record_id"):
        problem = "no record id"
    elif not path:
        problem = "no file named"
    else:
        body["name"] = PurePosixPath(str(path)).name
    return PictureEntry(str(path) if path else None, body, problem)


def _written(entry_id: str) -> str:
    """When Redis took the entry, from its id."""
    try:
        return datetime.fromtimestamp(int(entry_id.split("-")[0]) / 1000, UTC).isoformat()
    except ValueError:
        return datetime.now(UTC).isoformat()


def read_file(path: str, root: Path) -> bytes:
    """The picture's bytes, if the file is under the storage root, of a sensible size and
    really a picture. The path comes from the stream, so it is not trusted."""
    try:
        real = Path(path).resolve(strict=True)
        if not real.is_relative_to(root.resolve()):
            raise CannotRead(f"it is not under the storage root {root}")
        # Not through a link put there since, and never waiting on a pipe
        opened = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(opened, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise CannotRead("it is not a file")
            data = f.read(MOST_BYTES + 1)
        look(data)
    except OSError as error:
        raise CannotRead(error.strerror or type(error).__name__) from None
    except (NotAPicture, ValueError, RuntimeError) as error:
        raise CannotRead(str(error)) from None
    return data


def signal_of(waiting: Waiting, data: bytes, now: datetime) -> dict[str, Any]:
    return {
        "type": SIGNAL_TYPE,
        "v": SIGNAL_VERSION,
        "msg_id": waiting.msg_id,
        "at": now.isoformat(),
        "from": waiting.sender,
        "body": waiting.entry.body | carried(data),
    }
