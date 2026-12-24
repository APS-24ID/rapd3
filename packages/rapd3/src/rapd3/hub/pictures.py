"""The hub's pictures of crystals (ADR 0024): taken from senders' signals, kept with
its records, and matched to what was collected when they are read.

A picture names its beamline's record, as a dataset's `sender_ref` does. The match is
made at each read and never stored, so it does not matter which of the two comes first.
"""

import logging
from datetime import UTC, datetime

from pymongo import ASCENDING, DESCENDING

from rapd3.hub.errors import NotFound
from rapd3.hub.models import Dataset, Picture, PictureFile
from rapd3.hub.store import Tx
from rapd3.ids import new_id
from rapd3.picture import NotAPicture, content_of, look, said_of

log = logging.getLogger(__name__)


def _time(value) -> str | None:
    """A time as the hub writes them, or None if it is not one."""
    try:
        found = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if found.tzinfo is None:
        found = found.replace(tzinfo=UTC)
    return found.astimezone(UTC).isoformat(timespec="milliseconds")


def is_of(picture: Picture, dataset: Dataset) -> bool:
    """Whether a picture was taken for this dataset: the same record of the same
    beamline, and the same point where both name one."""
    meta = dataset.meta or {}
    return (
        meta.get("sender_ref") == picture.record_id
        and meta.get("beamline") == picture.beamline
        and (picture.point is None or meta.get("point") in (None, picture.point))
    )


def _of_record(picture: Picture) -> dict:
    return {"meta.sender_ref": picture.record_id, "meta.beamline": picture.beamline}


class Pictures:
    def __init__(self, hub):
        self.hub = hub

    def receive(self, body: dict, *, sender: str, msg_id: str | None = None) -> str:
        """Act on one `signal.picture`. Safe to repeat: a picture of the same record and
        point taken at the same time is the one already here. Returns what was done."""
        record_id, taken_at = body.get("record_id"), _time(body.get("taken_at"))
        try:
            if not isinstance(record_id, str) or not 0 < len(record_id) <= 200:
                raise NotAPicture("no record_id to know it by")
            if taken_at is None:
                raise NotAPicture("no time it was taken")
            data = content_of(body)
            looked = look(data)
        except NotAPicture as error:
            reason = f"a picture: {error}"
            self.hub.note(
                "signal.refused",
                reason=reason,
                sender=sender,
                msg_id=msg_id,
                sender_ref=str(record_id)[:200] if record_id else None,
            )
            return f"refused: {reason}"
        said = said_of(body)

        def write(tx: Tx) -> str:
            same = {
                "beamline": said.get("beamline"),
                "record_id": record_id,
                "point": said.get("point"),
                "taken_at": taken_at,
            }
            found = tx.find_one(Picture, same)
            if found is not None:
                return f"dropped: picture {found.id} is already here"
            picture = Picture(
                id=new_id(),
                received=self.hub.clock(),
                size=len(data),
                media_type=looked.media_type,
                width=looked.width,
                height=looked.height,
                **(said | same),
            )
            tx.insert(picture)
            tx.insert(PictureFile(id=picture.id, content=data))
            wanted = {"session_id": picture.session_id, "sample_id": picture.sample_id}
            self.hub.connectors.want(tx, wanted)
            self.hub._event(
                tx,
                "picture.added",
                picture_id=picture.id,
                record_id=record_id,
                session_id=self.session_of(tx, picture),
                beamline=picture.beamline,
            )
            return f"new picture {picture.id}"

        return self.hub._write(write)

    def session_of(self, tx: Tx, picture: Picture) -> str | None:
        """The session it belongs to, which decides who sees it: its own, or if it
        names none, that of the dataset collected with it."""
        if picture.session_id:
            return picture.session_id
        found = tx.find(Dataset, _of_record(picture))
        return next((s for d in found if (s := (d.meta or {}).get("session_id"))), None)

    def file(self, picture_id: str) -> tuple[Picture, bytes]:
        def body(tx: Tx) -> tuple[Picture, bytes]:
            picture = tx.get(Picture, picture_id)
            held = tx.get(PictureFile, picture_id) if picture else None
            if picture is None or held is None:
                raise NotFound(f"no picture {picture_id}")
            return picture, bytes(held.content)

        return self.hub._read(body)

    def find(
        self,
        *,
        beamline: str | None = None,
        record_id: str | None = None,
        before: str | None = None,
        limit: int = 100,
    ) -> list[Picture]:
        """Pictures, the last received first; `before` is an id, for the next page."""
        query: dict = {}
        if beamline:
            query["beamline"] = beamline
        if record_id:
            query["record_id"] = record_id
        if before:
            query["id"] = {"$lt": before}
        return self.hub._read(
            lambda tx: tx.find(Picture, query, sort=[("id", DESCENDING)], limit=limit)
        )

    def of_dataset(self, dataset_id: str) -> list[Picture]:
        """A dataset's pictures, oldest first."""

        def body(tx: Tx) -> list[Picture]:
            dataset = tx.get(Dataset, dataset_id)
            if dataset is None:
                raise NotFound(f"no dataset {dataset_id}")
            meta = dataset.meta or {}
            if not meta.get("sender_ref"):
                return []
            query = {
                "record_id": meta["sender_ref"],
                "beamline": meta.get("beamline"),
                "session_id": {"$in": [None, meta.get("session_id")]},
            }
            found = tx.find(Picture, query, sort=[("taken_at", ASCENDING), ("id", ASCENDING)])
            return [p for p in found if is_of(p, dataset)]

        return self.hub._read(body)
