"""Connectors, and the changes asked of the systems behind them (ADR 0021).

A site may keep a kind of record in a system of its own, its **home**. A connector, a
program beside the hub, brings that system's records in and carries back the changes
people make here. It has said which kinds it is home to, and what may be changed of
each (`Description`).

A change to a field the home keeps is asked for, not made: a `ChangeRequest` waits,
is handed to the connector in the order asked, and is kept until answered. rapd3's
copy changes when the home has accepted it. A field the home lacks is rapd3's own,
and changes at once; those of a record still to be made wait with it.

A record to be made has its id from here, which the connector sends the home, so
asking twice cannot make two. A home that gives its own id says so in its answer, and
what waits for the record is told.
"""

import hashlib
import re
import secrets
from collections.abc import Iterable
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo import ASCENDING, DESCENDING

from rapd3.hub.errors import BadSettings, Conflict, NotFound
from rapd3.hub.models import PEOPLE, ChangeRequest, Connector, PeopleRecord
from rapd3.hub.store import Tx
from rapd3.ids import is_id, new_id

if TYPE_CHECKING:
    from rapd3.hub.hub import Hub

NAME = re.compile(r"[a-z][a-z0-9_-]{0,39}")
WAITING = "waiting"
# What is said of a change on a page: which record, by the first of these it has
CALLED = ("sample_name", "project_name", "group_name", "user_name", "session_number")


class FieldRule(BaseModel):
    """What a home asks of one field."""

    model_config = ConfigDict(extra="forbid")

    change: bool = Field(True, description="whether it may be changed from rapd3")
    required: bool = Field(False, description="whether a new record needs it")
    pattern: str | None = Field(None, description="a regular expression all of a text must match")
    said: str | None = Field(None, description="the pattern in words, for the person")
    choices: list[str | int | float] | None = None
    most: int | None = Field(None, ge=1, description="the longest text, or most in a list")

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, pattern: str | None) -> str | None:
        if pattern is not None:
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"not a regular expression: {error}") from None
        return pattern

    def problem(self, value) -> str | None:
        """What is wrong with a value, in words; None if nothing is."""
        if value in (None, []):
            return "is needed" if self.required else None
        each = value if isinstance(value, list) else [value]
        if self.choices is not None and any(v not in self.choices for v in each):
            return f"not one of {', '.join(map(str, self.choices))}"
        if self.pattern and any(
            isinstance(v, str) and not re.fullmatch(self.pattern, v) for v in each
        ):
            return self.said or f"does not match {self.pattern}"
        if self.most is not None and isinstance(value, (str, list)) and len(value) > self.most:
            return f"longer than {self.most}"
        return None


class KindHome(BaseModel):
    """What a home keeps of one kind of record, and what may be asked of it."""

    model_config = ConfigDict(extra="forbid")

    make: bool = Field(False, description="whether rapd3 may ask for a new one")
    retire: bool = Field(False, description="whether it may ask to retire or restore one")
    fields: dict[str, FieldRule] = Field(
        description="the fields it keeps; any other of the kind's is rapd3's own"
    )


class Description(BaseModel):
    """What a connector says of the system behind it."""

    model_config = ConfigDict(extra="forbid")

    kinds: dict[str, KindHome] = Field(min_length=1)
    said: str | None = Field(None, max_length=60, description="the system's name, for people")


class Home:
    """The home of one kind, as its connector described it."""

    def __init__(self, connector: Connector, kind: str):
        self.kind = kind
        self.source = connector.name
        self.said = connector.description.get("said") or connector.name
        self.rules = KindHome.model_validate(connector.description["kinds"][kind])

    def keeps(self, record: PeopleRecord) -> set[str]:
        """The fields of a record that are the home's."""
        return set(record.fed) | set(self.rules.fields)

    def may_change(self, field: str) -> bool:
        rule = self.rules.fields.get(field)
        return rule is not None and rule.change

    def problem(self, field: str, value) -> str | None:
        rule = self.rules.fields.get(field)
        return rule.problem(value) if rule else None

    def check(self, values: dict, *, new: bool = False) -> None:
        """Refuse values the home has said it would refuse."""
        rules = self.rules.fields
        asked = set(values) | ({f for f, r in rules.items() if r.required} if new else set())
        for field in sorted(asked):
            if why := self.problem(field, values.get(field)):
                raise BadSettings(f"{self.kind}: {field}: {why} ({self.said})")


class Connectors:
    """The hub's side of its connectors."""

    def __init__(self, hub: "Hub"):
        self.hub = hub

    # Which connectors there are: the staff's

    def add(self, name: str) -> str:
        """A connector by this name, or the one there with a new token. Returns the
        token, which is shown only now: its hash alone is kept."""
        if not NAME.fullmatch(name):
            raise BadSettings("a connector's name is lower-case letters, digits, _ and -")
        token = secrets.token_urlsafe(32)

        def body(tx: Tx) -> None:
            connector = tx.get(Connector, name)
            if connector is None:
                connector = Connector(name=name, added=self.hub.clock())
                tx.add(connector)
            connector.removed = None
            connector.token_hash = _hash(token)

        self.hub._write(body)
        return token

    def remove(self, name: str) -> Connector:
        """Its token stops working and what waits for it is refused. The records it
        sent stay, as they are."""

        def body(tx: Tx) -> Connector:
            connector = self._get(tx, name)
            connector.removed, connector.token_hash = self.hub.clock(), None
            for request in self._waiting(tx, name):
                self._refuse(tx, request, "its connector was removed")
            return connector

        return self.hub._write(body)

    def all(self) -> list[tuple[Connector, int]]:
        """Each connector in use, and how many changes wait for it."""

        def body(tx: Tx) -> list[tuple[Connector, int]]:
            found = tx.find(Connector, {"removed": None}, sort=[("name", ASCENDING)])
            return [(c, len(self._waiting(tx, c.name))) for c in found]

        return self.hub._read(body)

    def by_token(self, token: str) -> Connector | None:
        return self.hub._read(
            lambda tx: tx.find_one(Connector, {"token_hash": _hash(token), "removed": None})
        )

    # What a connector says

    def describe(self, name: str, said: Description) -> Connector:
        """What a connector's system keeps. One kind has one home."""
        for kind, home in said.kinds.items():
            if kind not in PEOPLE:
                raise BadSettings(f"no kind of record {kind!r}: one of {', '.join(PEOPLE)}")
            known = PEOPLE[kind].fields_model.model_fields
            if unknown := sorted(set(home.fields) - set(known)):
                raise BadSettings(f"a {kind} has no {', '.join(unknown)}")
            if home.make:
                needed = {f for f, field in known.items() if field.is_required()}
                if missing := sorted(needed - set(home.fields)):
                    raise BadSettings(f"to make a {kind}, its home keeps {', '.join(missing)}")

        def body(tx: Tx) -> Connector:
            for other in tx.find(Connector, {"removed": None}):
                both = sorted(set(other.description.get("kinds", {})) & set(said.kinds))
                if other.name != name and both:
                    raise Conflict(f"{other.name} is home to {', '.join(both)} already")
            connector = self._get(tx, name)
            connector.description = said.model_dump()
            connector.described = connector.heard = self.hub.clock()
            return connector

        return self.hub._write(body)

    def heard(self, name: str) -> None:
        """The connector is there: it has just asked for changes."""

        def body(tx: Tx) -> None:
            self._get(tx, name).heard = self.hub.clock()

        self.hub._write(body)

    def changes(self, name: str, limit: int = 100) -> list[dict]:
        """What waits for a connector, in the order it was asked for, with links as the
        home knows them."""

        def body(tx: Tx) -> list[dict]:
            return [self._handed(tx, r) for r in self._waiting(tx, name, limit)]

        return self.hub._read(body)

    def _handed(self, tx: Tx, request: ChangeRequest) -> dict:
        def theirs(kind: str, record_id: str) -> str:
            record = tx.get(PEOPLE[kind], record_id)
            return (record.source_id if record and record.source else None) or record_id

        values = dict(request.values)
        for field, kind in PEOPLE[request.record].fields_model.links.items():
            linked = values.get(field)
            if isinstance(linked, list):
                values[field] = [theirs(kind, i) for i in linked]
            elif linked:
                values[field] = theirs(kind, linked)
        return {
            "change_id": request.id,
            "kind": request.record,
            "action": request.action,
            "source_id": theirs(request.record, request.record_id),
            "values": values,
            "was": request.was,
            "by": request.by,
            "at": request.at,
        }

    def answer(
        self,
        name: str,
        request_id: str,
        *,
        accepted: bool,
        reason: str | None = None,
        source_id: str | None = None,
        values: dict | None = None,
    ) -> ChangeRequest:
        """The home's answer. `values`: the record's fields as the home now has them;
        without them, as they were asked for. The same answer again changes nothing."""
        if not accepted and not (reason or "").strip():
            raise BadSettings("a refusal needs its reason, in words")

        def body(tx: Tx) -> ChangeRequest:
            request = self._request(tx, request_id)
            if request.connector != name:
                raise NotFound(f"no change {request_id}")
            if request.state in ("accepted", "refused"):
                if (request.state == "accepted") != accepted:
                    raise Conflict(f"change {request_id} was {request.state} already")
                return request
            if accepted:
                self._accept(tx, request, source_id, values)
            else:
                self._refuse(tx, request, reason.strip()[:2000])
            return request

        return self.hub._write(body)

    def _accept(self, tx: Tx, request, source_id: str | None, values: dict | None) -> None:
        records, name, kind = self.hub.records, request.connector, request.record
        by = request.by | {"through": name}
        if request.action == "retire":
            records.feed_removed_in(tx, name, kind, request.record_id, by=by)
        else:
            if request.action == "fetch" and values is None:
                raise BadSettings("a record fetched needs its values")
            record = tx.get(PEOPLE[kind], request.record_id)
            known = record.source_id if record is not None else None
            record = records.feed_in(
                tx,
                name,
                kind,
                source_id or known or request.record_id,
                request.values if values is None else values,
                by=by,
                ours=values is None,
                more=request.action != "fetch",
                whole=values is not None,
            )
            if record.id != request.record_id:
                self._renamed(tx, request, record.id)
            if request.own:
                records.edit_in(tx, kind, record.id, request.own, by=request.by)
        request.state, request.answered = "accepted", self.hub.clock()
        self._say(tx, request, "accepted")

    def _renamed(self, tx: Tx, request: ChangeRequest, record_id: str) -> None:
        """The home gave the record an id of its own: what waits for it names that."""
        promised, request.record_id = request.record_id, record_id
        for other in self._waiting(tx, request.connector):
            if other.record_id == promised:
                other.record_id = record_id
            for field in PEOPLE[other.record].fields_model.links:
                linked = other.values.get(field)
                if linked == promised:
                    other.values = other.values | {field: record_id}
                elif isinstance(linked, list) and promised in linked:
                    swapped = [record_id if i == promised else i for i in linked]
                    other.values = other.values | {field: swapped}

    def _refuse(self, tx: Tx, request: ChangeRequest, reason: str) -> None:
        request.state, request.reason = "refused", reason
        request.answered = self.hub.clock()
        self._say(tx, request, "refused")
        if request.action == "make":  # nothing can hang from a record that will not be
            self._drop_dependents(tx, request, f"{request.name or request.record} was refused")

    def _drop_dependents(self, tx: Tx, request: ChangeRequest, why: str) -> None:
        for other in self._waiting(tx, request.connector):
            linked = PEOPLE[other.record].fields_model.links
            names = [other.values.get(f) for f in linked]
            if other.record_id == request.record_id or any(
                request.record_id == n or (isinstance(n, list) and request.record_id in n)
                for n in names
            ):
                self._refuse(tx, other, why)

    # Asking

    def home(self, tx: Tx, kind: str) -> Home | None:
        """The system a kind lives in, as its connector describes it; None if rapd3."""
        for connector in tx.find(Connector, {"removed": None}):
            if kind in connector.description.get("kinds", {}):
                return Home(connector, kind)
        return None

    def ask(
        self,
        tx: Tx,
        home: Home,
        action: Literal["make", "change", "retire", "restore"],
        record_id: str,
        *,
        by: dict,
        name: str | None,
        group_id: str | None,
        values: dict | None = None,
        was: dict | None = None,
        own: dict | None = None,
    ) -> ChangeRequest:
        if action != "make" and self.pending(tx, home.kind, record_id):
            raise Conflict(f"a change to this {home.kind} is still waiting for {home.said}")
        request = ChangeRequest(
            id=new_id(),
            connector=home.source,
            system=home.said,
            record=home.kind,
            record_id=record_id,
            action=action,
            name=name,
            group_id=group_id,
            values=values or {},
            was=was or {},
            own=own or {},
            by=by,
            at=self.hub.clock(),
        )
        tx.add(request)
        self._say(tx, request, "asked")
        return request

    def pending(self, tx: Tx, kind: str, record_id: str, action: str | None = None):
        """What waits to be done to a record, if anything."""
        asked = {"record_id": record_id, "record": kind, "state": WAITING}
        if action:
            asked["action"] = action
        return tx.find_one(ChangeRequest, asked)

    def waiting_of(self, tx: Tx, group_id: str, kinds: Iterable[str]) -> int:
        """How many changes to a group's records of these kinds wait."""
        asked = {"group_id": group_id, "record": {"$in": list(kinds)}, "state": WAITING}
        return len(tx.find(ChangeRequest, asked))

    def want(self, tx: Tx, meta: dict) -> None:
        """Ask the homes for the session and sample a dataset names, if rapd3 has no
        record of them (people and samples note, 4.3). Each is asked for once."""
        for kind in ("session", "sample"):
            source_id = meta.get(f"{kind}_id")
            if not isinstance(source_id, str) or not is_id(source_id):
                continue
            if tx.get(PEOPLE[kind], source_id) is not None:
                continue
            home = self.home(tx, kind)
            if home is None:
                continue
            asked = {"record_id": source_id, "record": kind}
            if tx.find_one(ChangeRequest, asked) is None:
                tx.add(
                    ChangeRequest(
                        id=new_id(),
                        connector=home.source,
                        record=kind,
                        record_id=source_id,
                        action="fetch",
                        by={"kind": "hub"},
                        at=self.hub.clock(),
                    )
                )

    # For people

    def requests(
        self,
        *,
        groups: frozenset[str] | None = None,
        group_id: str | None = None,
        record_id: str | None = None,
        open_only: bool = True,
        limit: int = 200,
    ) -> list[ChangeRequest]:
        """Changes people asked for, newest first: those waiting, and those refused that
        no one has yet dismissed; or all. `groups`: only those of these groups."""
        asked: dict = {"action": {"$ne": "fetch"}}
        if open_only:
            asked["$or"] = [{"state": WAITING}, {"state": "refused", "seen": None}]
        if record_id:
            asked["record_id"] = record_id
        if group_id is not None:
            if groups is not None and group_id not in groups:
                return []
            asked["group_id"] = group_id
        elif groups is not None:
            asked["group_id"] = {"$in": sorted(groups)}
        order = [("id", DESCENDING)]
        return self.hub._read(lambda tx: tx.find(ChangeRequest, asked, sort=order, limit=limit))

    def withdraw(self, request_id: str) -> ChangeRequest:
        """Ask no more. If the home has done it by now, its answer still counts."""

        def body(tx: Tx) -> ChangeRequest:
            request = self._request(tx, request_id)
            if request.state != WAITING:
                raise Conflict(f"this change is no longer waiting: it was {request.state}")
            request.state, request.answered = "withdrawn", self.hub.clock()
            self._say(tx, request, "withdrawn")
            if request.action == "make":
                called = request.name or request.record
                self._drop_dependents(tx, request, f"{called} was withdrawn")
            return request

        return self.hub._write(body)

    def dismiss(self, request_id: str) -> ChangeRequest:
        """A refusal has been read, and need not be shown again."""

        def body(tx: Tx) -> ChangeRequest:
            request = self._request(tx, request_id)
            if request.state != "refused":
                raise Conflict(f"only a refused change is dismissed: this one is {request.state}")
            if request.seen is None:
                request.seen = self.hub.clock()
                self._say(tx, request, "dismissed")
            return request

        return self.hub._write(body)

    # Inside

    def _get(self, tx: Tx, name: str) -> Connector:
        connector = tx.get(Connector, name)
        if connector is None or connector.removed:
            raise NotFound(f"no connector {name}")
        return connector

    def _request(self, tx: Tx, request_id: str) -> ChangeRequest:
        request = tx.get(ChangeRequest, request_id) if is_id(request_id) else None
        if request is None:
            raise NotFound(f"no change {request_id}")
        return request

    def _waiting(self, tx: Tx, name: str, limit: int = 0) -> list[ChangeRequest]:
        asked = {"connector": name, "state": WAITING}
        return tx.find(ChangeRequest, asked, sort=[("id", ASCENDING)], limit=limit)

    def _say(self, tx: Tx, request: ChangeRequest, what: str) -> None:
        if request.action == "fetch":  # no one asked
            return
        self.hub._event(
            tx,
            f"change.{what}",
            change_id=request.id,
            record=request.record,
            record_id=request.record_id,
            group_id=request.group_id,
            action=request.action,
        )


def called(kind: str, values: dict) -> str | None:
    """What a record is called, for a person."""
    return next((str(values[f]) for f in CALLED if values.get(f) is not None), None)


def group_of(kind: str, record_id: str, values: dict) -> str | None:
    return record_id if kind == "group" else values.get("group_id")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
