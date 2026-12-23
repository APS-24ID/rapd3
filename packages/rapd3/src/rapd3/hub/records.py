"""Making, editing and feeding the records of people and samples (`people.py`).

Each record remembers where it came from. A feed keeps the fields it sends up to
date, and rapd3 may edit the rest; a record made in rapd3 is edited freely and no
feed touches it. That gives one answer to which system is right about a field.

Every change is written with its history (`Change`, with the values before and
after) and an event. The event names the fields that changed but not their values,
since the event log is read more widely than the records are. A change that changes
nothing writes nothing, so a feed may send everything again.

Records are retired, never deleted: results go on referring to them.
"""

import logging
from collections.abc import Iterable

from pydantic import ValidationError
from pymongo import ASCENDING, DESCENDING

from rapd3.contract.result import first_error
from rapd3.hub.errors import BadSettings, Conflict, NotFound
from rapd3.hub.models import PEOPLE, Change, PeopleRecord
from rapd3.hub.people import SENSE, fed_id
from rapd3.hub.store import Tx
from rapd3.ids import new_id

log = logging.getLogger(__name__)

# Never edited here once made: a record that moved would leave behind, with the
# group it left, the samples and datasets that hang from it.
FIXED = frozenset({"group_id", "user_id"})


def _class(kind: str) -> type[PeopleRecord]:
    if kind not in PEOPLE:
        raise BadSettings(f"no kind of record {kind!r}: one of {', '.join(PEOPLE)}")
    return PEOPLE[kind]


def _checked(cls: type[PeopleRecord], values: dict) -> dict:
    try:
        return cls.fields_model.model_validate(values).model_dump()
    except ValidationError as error:
        raise BadSettings(f"{cls.kind}: {first_error(error)}") from None


def _sensible(kind: str, values: dict, only: Iterable[str] | None = None) -> dict:
    """A person's values, those of `SENSE` checked and put as they are kept."""
    out = dict(values)
    for name, sense in SENSE.get(kind, {}).items():
        if out.get(name) is not None and (only is None or name in only):
            try:
                out[name] = sense(out[name])
            except ValueError as error:
                raise BadSettings(f"{kind}: {name}: {error}") from None
    return out


class Records:
    """The hub's records of people and samples."""

    def __init__(self, hub):
        self.hub = hub

    # Reading

    def get(self, kind: str, record_id: str) -> PeopleRecord:
        return self.hub._read(lambda tx: self._get(tx, _class(kind), record_id))

    def find(
        self,
        kind: str,
        *,
        include_retired: bool = False,
        before: str | None = None,
        limit: int = 100,
        groups: Iterable[str] | None = None,
        **where,
    ) -> list[PeopleRecord]:
        """Records of a kind with these values, by id, newest first; `before` is an
        id, for the next page. A list field matches a record that holds the value.
        `groups`: only those of these groups."""
        cls = _class(kind)
        query = {k: v for k, v in where.items() if v is not None}
        if not include_retired:
            query["retired"] = None
        if before:
            query["id"] = {"$lt": before}
        if groups is not None:
            if query.get("group_id") is not None and query["group_id"] not in groups:
                return []
            own = "id" if kind == "group" else "group_id"
            if not isinstance(query.get(own), str):
                query[own] = query.get(own, {}) | {"$in": sorted(groups)}
        return self.hub._read(
            lambda tx: tx.find(cls, query, sort=[("id", DESCENDING)], limit=limit)
        )

    def history(self, kind: str, record_id: str) -> list[Change]:
        """Every change to a record, oldest first."""

        def body(tx: Tx) -> list[Change]:
            self._get(tx, _class(kind), record_id)
            return tx.find(
                Change, {"record_id": record_id, "record": kind}, sort=[("id", ASCENDING)]
            )

        return self.hub._read(body)

    # Making and editing here

    def create(self, kind: str, values: dict, *, by: dict) -> PeopleRecord:
        return self.hub._write(lambda tx: self.create_in(tx, kind, values, by=by))

    def edit(self, kind: str, record_id: str, changes: dict, *, by: dict) -> PeopleRecord:
        """Change some fields; a field given no value (None) goes back to its default."""
        return self.hub._write(lambda tx: self.edit_in(tx, kind, record_id, changes, by=by))

    def retire(self, kind: str, record_id: str, *, by: dict) -> PeopleRecord:
        return self.hub._write(lambda tx: self.retire_in(tx, kind, record_id, True, by=by))

    def restore(self, kind: str, record_id: str, *, by: dict) -> PeopleRecord:
        return self.hub._write(lambda tx: self.retire_in(tx, kind, record_id, False, by=by))

    # The same within a transaction, so that many can be changed together

    def create_in(self, tx: Tx, kind: str, values: dict, *, by: dict) -> PeopleRecord:
        cls = _class(kind)
        checked = _sensible(kind, _checked(cls, values))
        self._check_links(tx, cls, checked)
        self._check_unique(tx, cls, checked)
        now = self.hub.clock()
        record = cls(id=new_id(), created=now, updated=now, values=checked)
        tx.add(record)
        self._note(tx, record, "created", by, _differences({}, checked))
        return record

    def edit_in(
        self, tx: Tx, kind: str, record_id: str, changes: dict, *, by: dict
    ) -> PeopleRecord:
        cls = _class(kind)
        record = self._get(tx, cls, record_id)
        if record.retired:
            raise Conflict(f"{kind} {record_id} is retired")
        merged = {k: v for k, v in (record.values | changes).items() if v is not None}
        checked = _checked(cls, merged)
        checked = _sensible(kind, checked, only=_differences(record.values, checked))
        differ = _differences(record.values, checked)
        if kept := sorted(set(differ) & set(record.fed)):
            raise Conflict(f"{record.source} keeps {', '.join(kept)} of this {kind}")
        if fixed := sorted(set(differ) & FIXED):
            raise Conflict(f"a {kind}'s {', '.join(fixed)} cannot be changed")
        if differ:
            self._check_links(tx, cls, checked, only=differ)
            self._check_unique(tx, cls, checked, but=record.id)
            record.values, record.updated = checked, self.hub.clock()
            self._note(tx, record, "changed", by, differ)
        return record

    def retire_in(
        self, tx: Tx, kind: str, record_id: str, retired: bool, *, by: dict
    ) -> PeopleRecord:
        record = self._get(tx, _class(kind), record_id)
        if record.source:
            raise Conflict(f"{record.source} says whether this {kind} is retired")
        self._mark(tx, record, retired, by)
        return record

    # From a feed

    def feed(self, source: str, kind: str, source_id: str, values: dict) -> PeopleRecord:
        """A feed's record as it now is: made, brought up to date in the fields sent,
        or taken back out of retirement. The fields sent are the feed's from now on.

        A link to a record not yet here is kept as it is: records arrive in any order.
        """
        cls = _class(kind)
        given = dict(values)
        for name, linked in cls.fields_model.links.items():
            if isinstance(given.get(name), list):
                given[name] = [fed_id(linked, source, str(i)) for i in given[name]]
            elif given.get(name):
                given[name] = fed_id(linked, source, str(given[name]))
        record_id = fed_id(kind, source, source_id)
        by = {"kind": "feed", "id": source}

        def body(tx: Tx) -> PeopleRecord:
            now = self.hub.clock()
            record = tx.get(cls, record_id)
            if record is None:
                checked = _checked(cls, given)
                self._check_unique(tx, cls, checked)
                record = cls(
                    id=record_id,
                    created=now,
                    updated=now,
                    source=source,
                    source_id=source_id,
                    fed=sorted(given),
                    values=checked,
                )
                tx.add(record)
                self._note(tx, record, "created", by, _differences({}, checked))
                return record
            if (record.source, record.source_id) != (source, source_id):
                raise Conflict(
                    f"{kind} {record_id} is {record.source or 'rapd3'}'s, not {source}'s"
                )
            merged = {k: v for k, v in (record.values | given).items() if v is not None}
            checked = _checked(cls, merged)
            differ = _differences(record.values, checked)
            if differ:
                self._check_unique(tx, cls, checked, but=record.id)
                record.values, record.updated = checked, now
                self._note(tx, record, "changed", by, differ)
            record.fed = sorted(given)
            self._mark(tx, record, False, by)
            return record

        return self.hub._write(body)

    def feed_removed(self, source: str, kind: str, source_id: str) -> PeopleRecord | None:
        """The feed no longer has this record: it is retired here, if it was here."""
        cls = _class(kind)

        def body(tx: Tx) -> PeopleRecord | None:
            record = tx.get(cls, fed_id(kind, source, source_id))
            if record is None or record.source != source:
                return None
            self._mark(tx, record, True, {"kind": "feed", "id": source})
            return record

        return self.hub._write(body)

    def feed_compared(self, source: str, kind: str, present: Iterable[str]) -> list[str]:
        """After a full comparison: retire the feed's records that are not among
        `present`, the source ids it still has. Returns the ids of those retired.
        An empty `present` is refused, as a failed read rather than an empty site."""
        cls = _class(kind)
        there = {fed_id(kind, source, i) for i in present}

        def body(tx: Tx) -> list[str]:
            ours = tx.find(cls, {"source": source, "retired": None}, sort=[("id", ASCENDING)])
            if ours and not there:
                raise Conflict(f"{source} sent no {kind} at all, and rapd3 has {len(ours)}")
            gone = [r for r in ours if r.id not in there]
            for record in gone:
                self._mark(tx, record, True, {"kind": "feed", "id": source})
            return [r.id for r in gone]

        return self.hub._write(body)

    # Inside

    def _get(self, tx: Tx, cls: type[PeopleRecord], record_id: str) -> PeopleRecord:
        record = tx.get(cls, record_id)
        if record is None:
            raise NotFound(f"no {cls.kind} {record_id}")
        return record

    def _check_links(
        self, tx: Tx, cls: type[PeopleRecord], values: dict, *, only: Iterable[str] | None = None
    ) -> None:
        """A record made here names records that are here, in use, and of its own group."""
        for name, kind in cls.fields_model.links.items():
            if values.get(name) is None or (only is not None and name not in only):
                continue
            for linked_id in values[name] if isinstance(values[name], list) else [values[name]]:
                linked = tx.get(PEOPLE[kind], linked_id)
                if linked is None:
                    raise NotFound(f"no {kind} {linked_id}")
                if linked.retired:
                    raise Conflict(f"{kind} {linked_id} is retired")
                theirs = linked.values.get("group_id")
                if theirs is not None and theirs != values["group_id"]:
                    raise Conflict(f"{kind} {linked_id} belongs to another group")

    def _check_unique(
        self, tx: Tx, cls: type[PeopleRecord], values: dict, *, but: str | None = None
    ) -> None:
        """What the store's indexes would refuse, said in words."""
        if cls.kind == "membership":
            same = {"user_id": values["user_id"], "group_id": values["group_id"]}
        elif cls.kind == "user" and values["subject"]:
            same = {"subject": values["subject"]}
        else:
            return
        found = tx.find_one(cls, same)
        if found is not None and found.id != but:
            raise Conflict(f"{cls.kind} {found.id} already has that {' and '.join(same)}")

    def _mark(self, tx: Tx, record: PeopleRecord, retired: bool, by: dict) -> None:
        if bool(record.retired) == retired:
            return
        record.updated = self.hub.clock()
        record.retired = record.updated if retired else None
        self._note(tx, record, "retired" if retired else "restored", by, {})

    def _note(self, tx: Tx, record: PeopleRecord, action: str, by: dict, changes: dict) -> None:
        tx.insert(
            Change(
                id=new_id(),
                record=record.kind,
                record_id=record.id,
                at=self.hub.clock(),
                by=by,
                action=action,
                changes=changes,
            )
        )
        self.hub._event(
            tx,
            f"record.{action}",
            record=record.kind,
            record_id=record.id,
            fields=sorted(changes),
        )


def _differences(was: dict, now: dict) -> dict:
    """Each field that differs, as [before, after]; a new record's empty ones left out."""
    return {
        k: [was.get(k), v]
        for k, v in now.items()
        if was.get(k) != v and (was or v not in (None, []))
    }
