"""Making, editing and feeding the records of people and samples (`people.py`).

Each record remembers where it came from. A feed keeps the fields it sends up to
date, and rapd3 may edit the rest; a record made in rapd3 is edited freely and no
feed touches it. That gives one answer to which system is right about a field.

Every change is written with its history (`Change`, with the values before and
after) and an event. The event names the fields that changed but not their values,
since the event log is read more widely than the records are. A change that changes
nothing writes nothing, so a feed may send everything again.

Records are retired, never deleted: results go on referring to them.

Where a kind lives in a system of its own (`connectors.py`), what is made here is
asked of that system, and so is a change to a field it keeps. Then these give the
`ChangeRequest` in place of the record.
"""

import logging
import re
from collections.abc import Iterable

from pydantic import ValidationError
from pymongo import ASCENDING, DESCENDING

from rapd3.contract.result import first_error
from rapd3.hub.connectors import Home, called, group_of
from rapd3.hub.errors import BadSettings, Conflict, HubError, NotFound
from rapd3.hub.models import PEOPLE, Change, ChangeRequest, PeopleRecord
from rapd3.hub.people import SENSE, fed_id
from rapd3.hub.store import Tx
from rapd3.ids import new_id

log = logging.getLogger(__name__)

# Never edited here once made: a record that moved would leave behind, with the
# group it left, the samples and datasets that hang from it.
FIXED = frozenset({"group_id", "user_id"})
# What a person looks for a record by
SOUGHT = {
    "user": ("user_name", "short_name", "email"),
    "group": ("group_name", "short_name", "institution"),
}


TOGETHER = 100  # how many of a feed's records are written in one transaction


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
        search: str | None = None,
        **where,
    ) -> list[PeopleRecord]:
        """Records of a kind with these values, by id, newest first; `before` is an
        id, for the next page. A list field matches a record that holds the value.
        `groups`: only those of these groups. `search`: only those with this text in
        what they are called (`SOUGHT`)."""
        cls = _class(kind)
        query = {k: v for k, v in where.items() if v is not None}
        if not include_retired:
            query["retired"] = None
        if before:
            query["id"] = {"$lt": before}
        if search and search.strip():
            holds = {"$regex": re.escape(search.strip()), "$options": "i"}
            query["$or"] = [{f: holds} for f in SOUGHT[kind]]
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

    def create(self, kind: str, values: dict, *, by: dict) -> PeopleRecord | ChangeRequest:
        return self.hub._write(lambda tx: self.create_in(tx, kind, values, by=by))

    def edit(
        self, kind: str, record_id: str, changes: dict, *, by: dict
    ) -> PeopleRecord | ChangeRequest:
        """Change some fields; a field given no value (None) goes back to its default."""
        return self.hub._write(lambda tx: self.edit_in(tx, kind, record_id, changes, by=by))

    def retire(self, kind: str, record_id: str, *, by: dict) -> PeopleRecord | ChangeRequest:
        return self.hub._write(lambda tx: self.retire_in(tx, kind, record_id, True, by=by))

    def restore(self, kind: str, record_id: str, *, by: dict) -> PeopleRecord | ChangeRequest:
        return self.hub._write(lambda tx: self.retire_in(tx, kind, record_id, False, by=by))

    # The same within a transaction, so that many can be changed together

    def create_in(
        self, tx: Tx, kind: str, values: dict, *, by: dict, group_id: str | None = None
    ) -> PeopleRecord | ChangeRequest:
        """`group_id`: whose members may follow it, for a record of no group's own."""
        cls = _class(kind)
        checked = _sensible(kind, _checked(cls, values))
        home = self.hub.connectors.home(tx, kind)
        self._check_links(tx, cls, checked, waiting=home is not None)
        self._check_unique(tx, cls, checked)
        if home is not None:
            if not home.rules.make:
                raise Conflict(f"a new {kind} is made in {home.said}, not here")
            theirs = {f: v for f, v in checked.items() if f in home.rules.fields}
            home.check(theirs, new=True)
            record_id = new_id()
            return self.hub.connectors.ask(
                tx,
                home,
                "make",
                record_id,
                by=by,
                name=called(kind, checked) or self._member(tx, checked),
                group_id=group_id or group_of(kind, record_id, checked),
                values={f: v for f, v in theirs.items() if v not in (None, [])},
                own={
                    f: v
                    for f, (_, v) in _differences({}, checked).items()
                    if f not in theirs and v != cls.fields_model.model_fields[f].default
                },
            )
        now = self.hub.clock()
        record = cls(id=new_id(), created=now, updated=now, values=checked)
        tx.add(record)
        self._note(tx, record, "created", by, _differences({}, checked))
        return record

    def edit_in(
        self, tx: Tx, kind: str, record_id: str, changes: dict, *, by: dict
    ) -> PeopleRecord | ChangeRequest:
        """rapd3's own fields change at once; the home's, if any, are asked for."""
        cls = _class(kind)
        record = self._get(tx, cls, record_id)
        if record.retired:
            raise Conflict(f"{kind} {record_id} is retired")
        merged = {k: v for k, v in (record.values | changes).items() if v is not None}
        checked = _checked(cls, merged)
        checked = _sensible(kind, checked, only=_differences(record.values, checked))
        differ = _differences(record.values, checked)
        home = self.home_of(tx, record)
        theirs = set(differ) & (home.keeps(record) if home else set(record.fed))
        if kept := sorted(f for f in theirs if home is None or not home.may_change(f)):
            said = home.said if home else record.source
            raise Conflict(f"{said} keeps {', '.join(kept)} of this {kind}")
        if fixed := sorted(set(differ) & FIXED):
            raise Conflict(f"a {kind}'s {', '.join(fixed)} cannot be changed")
        if not differ:
            return record
        self._check_links(tx, cls, checked, only=differ, waiting=home is not None)
        self._check_unique(tx, cls, checked, but=record.id)
        request = None
        if theirs:
            asked = {f: checked[f] for f in sorted(theirs)}
            home.check(asked)
            request = self.hub.connectors.ask(
                tx,
                home,
                "change",
                record.id,
                by=by,
                name=called(kind, record.values) or self._member(tx, record.values),
                group_id=group_of(kind, record.id, record.values),
                values=asked,
                was={f: record.values.get(f) for f in asked},
            )
            differ = {f: d for f, d in differ.items() if f not in theirs}
        if differ:
            record.values = record.values | {f: now for f, (_, now) in differ.items()}
            record.updated = self.hub.clock()
            self._note(tx, record, "changed", by, differ)
        return request or record

    def retire_in(
        self,
        tx: Tx,
        kind: str,
        record_id: str,
        retired: bool,
        *,
        by: dict,
        values: dict | None = None,
    ) -> PeopleRecord | ChangeRequest:
        """Retire a record, or bring it back, then with these values if any are given."""
        cls = _class(kind)
        record = self._get(tx, cls, record_id)
        if bool(record.retired) == retired:
            return record
        if not record.source:
            self._mark(tx, record, retired, by)
            return self.edit_in(tx, kind, record_id, values, by=by) if values else record
        home = self.home_of(tx, record)
        if home is None or not home.rules.retire:
            said = home.said if home else record.source
            raise Conflict(f"{said} says whether this {kind} is retired")
        home.check(values or {})
        return self.hub.connectors.ask(
            tx,
            home,
            "retire" if retired else "restore",
            record.id,
            by=by,
            name=called(kind, record.values) or self._member(tx, record.values),
            group_id=group_of(kind, record.id, record.values),
            values=values,
        )

    def home_of(self, tx: Tx, record: PeopleRecord) -> Home | None:
        """The system that answers for a record: None if rapd3 does, or if none is
        there to be asked."""
        home = self.hub.connectors.home(tx, record.kind) if record.source else None
        return home if home and home.source == record.source else None

    def _member(self, tx: Tx, values: dict) -> str | None:
        """What a membership is called: by its user."""
        if not (user_id := values.get("user_id")):
            return None
        user = tx.get(PEOPLE["user"], user_id)
        if user is not None:
            return user.values["user_name"]
        made = self.hub.connectors.pending(tx, "user", user_id, "make")
        return made.name if made else None

    # From a feed

    def feed(self, source: str, kind: str, source_id: str, values: dict) -> PeopleRecord:
        """A feed's record as it now is: made, brought up to date in the fields sent,
        or taken back out of retirement. The fields sent are the feed's from now on.

        A link to a record not yet here is kept as it is: records arrive in any order.
        """
        return self.hub._write(lambda tx: self.feed_in(tx, source, kind, source_id, values))

    def feed_many(self, source: str, kind: str, records: dict[str, dict]) -> dict[str, str]:
        """Many of a feed's records of one kind, by source id. Those already here as they
        are given cost next to nothing, since a feed sends everything at each start. Gives
        those refused, and why; each refusal is of that record alone."""
        cls = _class(kind)

        def differing(tx: Tx) -> list[str]:
            ids = {fed_id(kind, source, i): i for i in records}
            here = {r.id: r for r in tx.find(cls, {"id": {"$in": list(ids)}})}
            home = self.hub.connectors.home(tx, kind)
            return [
                i
                for record_id, i in ids.items()
                if not self._is_so(here.get(record_id), source, i, records[i], home)
            ]

        def write(some: list[str]) -> None:
            self.hub._write(
                lambda tx: [self.feed_in(tx, source, kind, i, records[i]) and None for i in some]
            )

        refused = {}
        left = self.hub._read(differing)
        for start in range(0, len(left), TOGETHER):
            some = left[start : start + TOGETHER]
            try:
                write(some)
            except HubError:  # one of them: find which, and take the others
                for source_id in some:
                    try:
                        write([source_id])
                    except HubError as error:
                        refused[source_id] = str(error)
        return refused

    def _is_so(self, record, source: str, source_id: str, values: dict, home) -> bool:
        """Whether a feed's record is here already just as it is given."""
        if record is None or record.retired:
            return False
        if (record.source, record.source_id) != (source, source_id):
            return False
        given = self._given(record.kind, source, values, home)
        try:
            checked = self._merged(record, given)
        except BadSettings:
            return False
        return checked == record.values and record.fed == sorted(given)

    def _given(self, kind: str, source: str, values: dict, home, ours: bool = False) -> dict:
        """What a feed gives, by rapd3's ids, with no value for what its home left out."""
        given = dict(values)
        if home is not None and home.source == source:
            given = dict.fromkeys(home.rules.fields) | given
        links = {} if ours else _class(kind).fields_model.links
        for name, linked in links.items():
            if isinstance(given.get(name), list):
                given[name] = [fed_id(linked, source, str(i)) for i in given[name]]
            elif given.get(name):
                given[name] = fed_id(linked, source, str(given[name]))
        return given

    def _merged(self, record: PeopleRecord, given: dict) -> dict:
        merged = {k: v for k, v in (record.values | given).items() if v is not None}
        return _checked(type(record), merged)

    def feed_in(
        self,
        tx: Tx,
        source: str,
        kind: str,
        source_id: str,
        values: dict,
        *,
        by: dict | None = None,
        ours: bool = False,
        more: bool = False,
        whole: bool = True,
    ) -> PeopleRecord:
        """`by`: who asked for it here, if someone did. `ours`: the links are by
        rapd3's ids already. `more`: the fields sent join those the feed keeps.
        `whole`: this is all its home keeps of it, so a field left out has no value."""
        cls = _class(kind)
        home = self.hub.connectors.home(tx, kind) if whole else None
        given = self._given(kind, source, values, home, ours)
        record_id = fed_id(kind, source, source_id)
        by = by or {"kind": "feed", "id": source}
        now = self.hub.clock()
        record = tx.get(cls, record_id)
        if record is None:
            checked = _checked(cls, {k: v for k, v in given.items() if v is not None})
            self._check_unique(tx, cls, checked, fed=True)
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
            raise Conflict(f"{kind} {record_id} is {record.source or 'rapd3'}'s, not {source}'s")
        checked = self._merged(record, given)
        differ = _differences(record.values, checked)
        if differ:
            self._check_unique(tx, cls, checked, but=record.id, fed=True)
            record.values, record.updated = checked, now
            self._note(tx, record, "changed", by, differ)
        record.fed = sorted(set(given) | (set(record.fed) if more else set()))
        self._mark(tx, record, False, by)
        return record

    def feed_removed(self, source: str, kind: str, source_id: str) -> PeopleRecord | None:
        """The feed no longer has this record: it is retired here, if it was here."""
        record_id = fed_id(_class(kind).kind, source, source_id)
        by = {"kind": "feed", "id": source}
        return self.hub._write(lambda tx: self.feed_removed_in(tx, source, kind, record_id, by=by))

    def feed_removed_in(
        self, tx: Tx, source: str, kind: str, record_id: str, *, by: dict
    ) -> PeopleRecord | None:
        record = tx.get(_class(kind), record_id)
        if record is None or record.source != source:
            return None
        self._mark(tx, record, True, by)
        return record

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
        self,
        tx: Tx,
        cls: type[PeopleRecord],
        values: dict,
        *,
        only: Iterable[str] | None = None,
        waiting: bool = False,
    ) -> None:
        """A record made here names records that are here, in use, and of its own group;
        `waiting`: or that have been asked for."""
        for name, kind in cls.fields_model.links.items():
            if values.get(name) is None or (only is not None and name not in only):
                continue
            for linked_id in values[name] if isinstance(values[name], list) else [values[name]]:
                linked = tx.get(PEOPLE[kind], linked_id)
                if linked is None and waiting:
                    linked = self.hub.connectors.pending(tx, kind, linked_id, "make")
                    if linked is not None:
                        theirs = linked.values.get("group_id")
                        if theirs is not None and theirs != values["group_id"]:
                            raise Conflict(f"{kind} {linked_id} belongs to another group")
                        continue
                if linked is None:
                    raise NotFound(f"no {kind} {linked_id}")
                if linked.retired:
                    raise Conflict(f"{kind} {linked_id} is retired")
                theirs = linked.values.get("group_id")
                if theirs is not None and theirs != values["group_id"]:
                    raise Conflict(f"{kind} {linked_id} belongs to another group")

    def _check_unique(
        self,
        tx: Tx,
        cls: type[PeopleRecord],
        values: dict,
        *,
        but: str | None = None,
        fed: bool = False,
    ) -> None:
        """What the store's indexes would refuse, said in words; and, unless `fed`, what
        has been asked for already."""
        if cls.kind == "membership":
            same = {"user_id": values["user_id"], "group_id": values["group_id"]}
        elif cls.kind == "user" and values["subject"]:
            same = {"subject": values["subject"]}
        else:
            return
        found = tx.find_one(cls, same)
        if found is not None and found.id != but:
            raise Conflict(f"{cls.kind} {found.id} already has that {' and '.join(same)}")
        if not fed and but is None:
            asked = {f"values.{k}": v for k, v in same.items()}
            asked |= {"record": cls.kind, "action": "make", "state": "waiting"}
            if tx.exists(ChangeRequest, asked):
                raise Conflict(f"this {cls.kind} has been asked for already, and is waiting")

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
