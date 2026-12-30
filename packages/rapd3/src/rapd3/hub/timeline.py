"""A session's timeline: the crystals mounted in it, newest first, and what was
collected from each, with its pictures (web design, 5.3).

Every crystal of the session is listed, so that a page can show the whole visit. Only
the newest few come with their collections, which cost far more to read and to show.
"""

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from rapd3.hub import overview
from rapd3.hub.errors import NotFound
from rapd3.hub.models import Dataset, Picture, Sample, Session, oid
from rapd3.hub.store import Tx

# A beamline's count of mounts may start again: the same number after this long is
# another crystal
SAME_MOUNT = timedelta(hours=24)
# What placing a dataset on the timeline takes, without the rest of its record
PLACED = (
    "created",
    "kind",
    *(
        f"meta.{k}"
        for k in (
            "beamline",
            "sender_ref",
            "point",
            "mount_seq",
            "sample_id",
            "crystal",
            "anticipated_at",
        )
    ),
)

# The types a page tells apart. An action of the beamline's that says more than whether
# it is a run or a snapshot, and the type it is
ACTIONS = {"raster": "raster", "scan4d": "scan4d", "run_multipoint": "multipoint"}
TYPES = ("run", "multipoint", "scan4d", "snapshot", "raster", "other")


@dataclass
class Item:
    """One collection: its dataset, its pictures, or both."""

    at: str
    beamline: str | None
    dataset: Dataset | None = None
    pictures: list[Picture] = field(default_factory=list)
    id: str = ""  # the same before and after its dataset or picture comes

    @property
    def meta(self) -> dict:
        return (self.dataset.meta or {}) if self.dataset else {}

    def _first(self, name: str):
        own = self.meta.get(name)
        given = (getattr(p, name, None) for p in self.pictures)
        return own if own is not None else next((v for v in given if v is not None), None)

    @property
    def mount(self):
        return self._first("mount_seq")

    @property
    def sample(self) -> str | None:
        return self._first("sample_id")

    @property
    def point(self) -> int | None:
        return self._first("point")

    @property
    def type(self) -> str:
        """One of `TYPES`: by the beamline's word if it tells more, else by its kind. A
        dataset without a picture has no such word, so a 4D scan is then a run."""
        said = next((ACTIONS[p.action] for p in self.pictures if p.action in ACTIONS), None)
        if said:
            return said
        kind = self.dataset.kind if self.dataset else self._first("kind")
        if kind == "run" and self.point is not None:
            return "multipoint"
        return kind if kind in TYPES else "other"


@dataclass
class Crystal:
    """What was collected between one mount and the next."""

    beamline: str | None
    items: list[Item]
    mount: int | None = None
    sample: str | None = None

    def takes(self, item: Item) -> bool:
        """Whether an item is of this crystal: by its mount, else by its sample."""
        if item.beamline != self.beamline:
            return False
        if item.mount is not None and self.mount is not None:
            apart = datetime.fromisoformat(item.at) - datetime.fromisoformat(self.items[-1].at)
            return item.mount == self.mount and apart < SAME_MOUNT
        if item.sample is None or self.sample is None:  # nothing to tell them apart by
            return item.mount is None and self.mount is None and item.sample == self.sample
        return item.sample == self.sample

    def take(self, item: Item) -> None:
        self.items.append(item)
        self.mount = item.mount if self.mount is None else self.mount
        self.sample = self.sample or item.sample

    @property
    def id(self) -> str:
        return self.items[0].id

    @property
    def types(self) -> dict[str, int]:
        """How many of its collections are of each type, those it has."""
        n = Counter(i.type for i in self.items)
        return {t: n[t] for t in TYPES if n[t]}


def joined(datasets: list[Dataset], pictures: list[Picture]) -> list[Item]:
    """Datasets and pictures as one list of collections, in the order they were made."""
    items = []
    of_record: dict[tuple, list[Item]] = defaultdict(list)
    for d in datasets:
        meta = d.meta or {}
        # Started when it was anticipated, if it was; a point is recorded only at its end
        item = Item(meta.get("anticipated_at") or d.created, meta.get("beamline"), dataset=d)
        items.append(item)
        if meta.get("sender_ref"):
            of_record[(meta.get("beamline"), meta["sender_ref"])].append(item)
    for p in sorted(pictures, key=lambda p: (p.taken_at, p.id)):
        there = of_record[(p.beamline, p.record_id)]
        fits = (i for i in there if None in (p.point, i.point) or p.point == i.point)
        item = next(fits, None)
        if item is None:  # no dataset yet, or one rapd3 does not record
            item = Item(p.taken_at, p.beamline)
            items.append(item)
            there.append(item)
        item.pictures.append(p)
        item.at = p.taken_at if len(item.pictures) == 1 else item.at
    items.sort(key=lambda i: (i.at, i.point or 0, i.dataset.id if i.dataset else ""))
    seen = set()
    for item in items:
        ref = item.meta.get("sender_ref") or next((p.record_id for p in item.pictures), None)
        said = f"{item.beamline}|{ref}|{item.point}"
        item.id = hashlib.sha256(said.encode()).hexdigest()[:24]
        if ref is None or item.id in seen:  # only a dataset can be without, or a second
            item.id = item.dataset.id if item.dataset else item.pictures[0].id
        seen.add(item.id)
    return items


def crystals(items: list[Item]) -> list[Crystal]:
    """Collections by the crystal they were made from, oldest first. A collection of an
    unknown mount goes with the one before it, if that is of the same sample."""
    found: list[Crystal] = []
    last: dict[tuple, Crystal] = {}  # by beamline and mount
    for item in items:
        by_mount = last.get((item.beamline, item.mount)) if item.mount is not None else None
        near = [c for c in (by_mount, found[-1] if found else None) if c is not None]
        crystal = next((c for c in near if c.takes(item)), None)
        if crystal is None:
            crystal = Crystal(item.beamline, [], item.mount, item.sample)
            found.append(crystal)
        crystal.take(item)
        if crystal.mount is not None:
            last[(crystal.beamline, crystal.mount)] = crystal
    return found


def read(tx: Tx, session_id: str, most: int) -> list[dict]:
    """The session's crystals, newest first, the first `most` with their collections."""
    session = tx.get(Session, session_id)
    if session is None:
        raise NotFound(f"no session {session_id}")
    docs = tx.db[Dataset.collection].find(
        {"meta.session_id": session_id}, dict.fromkeys(PLACED, 1), session=tx.session
    )
    datasets = [Dataset.from_doc(d) for d in docs]
    refs = sorted({r for d in datasets if (r := (d.meta or {}).get("sender_ref"))})
    unsaid = {"session_id": None, "record_id": {"$in": refs}}
    pictures = tx.find(Picture, {"$or": [{"session_id": session_id}, unsaid]})
    newest = crystals(joined(datasets, pictures))[::-1]

    shown = [i.dataset.id for c in newest[:most] for i in c.items if i.dataset]
    whole = tx.db[Dataset.collection].find(
        {"_id": {"$in": [oid(i) for i in shown]}}, session=tx.session
    )
    processed = overview.with_processing(tx, [Dataset.from_doc(d) for d in whole])
    processing = {p["dataset"].id: p for p in processed}
    samples = {
        s.id: s.values
        for s in tx.find(Sample, {"id": {"$in": sorted({c.sample for c in newest if c.sample})}})
        # Of the session's own group: whoever sees the session may see its names
        if s.values.get("group_id") == session.values.get("group_id")
    }
    return [
        {
            "crystal": c,
            "sample": samples.get(c.sample or "", {}),
            "name": next((s for i in c.items if (s := i.meta.get("crystal"))), None),
            "processing": processing if n < most else None,
        }
        for n, c in enumerate(newest)
    ]
