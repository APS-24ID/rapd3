"""The HTTP interface to pictures of crystals, and to a session's timeline."""

from typing import Literal

from fastapi import APIRouter, Query, Response
from pydantic import Field

from rapd3.hub.models import Picture
from rapd3.hub.timeline import TYPES, Item

CRYSTALS = 15  # shown with their collections unless more are asked for


def picture_dict(p: Picture) -> dict:
    return {
        "picture_id": p.id,
        "taken_at": p.taken_at,
        "point": p.point,
        "omega": p.omega,
        "kappa": p.kappa,
        "phi": p.phi,
        "zoom": p.zoom,
        "um_per_px": p.um_per_px,
        "beam_px": p.beam_px,
        "width": p.width,
        "height": p.height,
    }


def listed_dict(p: Picture) -> dict:
    more = ("record_id", "beamline", "session_id", "sample_id", "mount_seq", "action", "dark")
    return picture_dict(p) | {"received": p.received} | {k: getattr(p, k) for k in more}


def add_pictures(api: APIRouter, hub, found) -> None:
    # Here, since `api.py` imports this module
    from rapd3.hub.api import Out, Processing, processing_dict

    class PictureOut(Out):
        """A picture of the crystal, taken before a collection."""

        picture_id: str
        taken_at: str
        point: int | None = Field(description="of a multipoint record, from 0")
        omega: float | None = Field(description="degrees")
        kappa: float | None = Field(description="degrees")
        phi: float | None = Field(description="degrees")
        zoom: float | None
        um_per_px: list[float] | None = Field(description="µm a pixel, across and down")
        beam_px: list[float] | None = Field(
            description="where the beam goes through: pixels of the file, from its top left"
        )
        width: int = Field(description="pixels")
        height: int = Field(description="pixels")

    class ListedPicture(PictureOut):
        received: str
        record_id: str = Field(description="the beamline's record it was taken for")
        beamline: str | None
        session_id: str | None
        sample_id: str | None
        mount_seq: int | None
        action: str | None = Field(description="what was collected, in the beamline's word")
        dark: bool | None = Field(description="as the beamline marks it")

    class PicturePage(Out):
        pictures: list[ListedPicture] = Field(description="the last received first")
        next: str | None = Field(description="the `before` of the next page; none on the last")

    class Collection(Out):
        """One collection from a crystal: its dataset, its pictures, or both."""

        id: str
        at: str
        point: int | None = Field(description="of a multipoint record, from 0")
        type: Literal[TYPES] = Field(description="what it is, as far as rapd3 tells them apart")
        action: str | None = Field(description="what it is in the beamline's word, if told")
        recorded: bool = Field(
            description="whether rapd3 records its kind; not so of a raster, which has no dataset"
        )
        processing: Processing | None = Field(description="none if it has no dataset, or not yet")
        pictures: list[PictureOut] = Field(description="oldest first")

    class CrystalOut(Out):
        """A crystal while it was mounted."""

        id: str
        beamline: str | None
        mount_seq: int | None = Field(description="the beamline's count of mounts")
        sample_id: str | None
        sample_name: str | None = Field(description="if rapd3 has the sample")
        crystal: str | None = Field(description="its label at the beamline, if given")
        puck_name: str | None
        puck_pos: str | None
        start: str = Field(description="its first collection")
        end: str = Field(description="its last")
        count: int = Field(description="how many collections")
        types: dict[str, int] = Field(description="how many of each type, those it has")
        collections: list[Collection] | None = Field(
            description="in the order they were made; none for a crystal before those asked for"
        )

    class Timeline(Out):
        session_id: str
        crystals: list[CrystalOut] = Field(description="every one of the session, newest first")

    def collection_dict(item: Item, processing: dict) -> dict:
        got = processing.get(item.dataset.id) if item.dataset else None
        first = item.pictures[0] if item.pictures else None
        return {
            "id": item.id,
            "at": item.at,
            "point": item.point,
            "type": item.type,
            "action": first.action if first else None,
            "recorded": item.dataset is not None or bool(first and first.kind),
            "processing": processing_dict(got) if got else None,
            "pictures": [picture_dict(p) for p in item.pictures],
        }

    @api.get("/sessions/{record_id}/timeline", response_model=Timeline)
    def read_timeline(record_id: str, most: int = Query(CRYSTALS, ge=1, le=1000)) -> dict:
        """The session's crystals, newest first; the first `most` with what was
        collected from them, each collection with its processing and its pictures."""
        return {
            "session_id": record_id,
            "crystals": [
                {
                    "id": c["crystal"].id,
                    "beamline": c["crystal"].beamline,
                    "mount_seq": c["crystal"].mount,
                    "sample_id": c["crystal"].sample,
                    "sample_name": c["sample"].get("sample_name"),
                    "crystal": c["name"],
                    "puck_name": c["sample"].get("puck_name"),
                    "puck_pos": c["sample"].get("puck_pos"),
                    "start": c["crystal"].items[0].at,
                    "end": max(i.at for i in c["crystal"].items),
                    "count": len(c["crystal"].items),
                    "types": c["crystal"].types,
                    "collections": None
                    if c["processing"] is None
                    else [collection_dict(i, c["processing"]) for i in c["crystal"].items],
                }
                for c in found(hub.timeline, record_id, most)
            ],
        }

    @api.get("/datasets/{dataset_id}/pictures", response_model=list[PictureOut])
    def dataset_pictures(dataset_id: str) -> list[dict]:
        """The pictures taken for a dataset, oldest first."""
        return [picture_dict(p) for p in found(hub.pictures.of_dataset, dataset_id)]

    @api.get("/pictures", response_model=PicturePage)
    def list_pictures(
        beamline: str | None = None,
        record_id: str | None = None,
        before: str | None = None,
        limit: int = Query(100, ge=1, le=500),
    ) -> dict:
        """Every picture, for staff: those of no known session are found only here."""
        page = hub.pictures.find(beamline=beamline, record_id=record_id, before=before, limit=limit)
        return {
            "pictures": [listed_dict(p) for p in page],
            "next": page[-1].id if len(page) == limit else None,
        }

    @api.get(
        "/pictures/{picture_id}/file",
        response_class=Response,
        responses={200: {"content": {"image/jpeg": {}, "image/png": {}}}},
    )
    def picture_file(picture_id: str) -> Response:
        """The picture itself, as the beamline wrote it. It never changes."""
        picture, data = found(hub.pictures.file, picture_id)
        return Response(
            data,
            media_type=picture.media_type,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, max-age=604800, immutable",
            },
        )
