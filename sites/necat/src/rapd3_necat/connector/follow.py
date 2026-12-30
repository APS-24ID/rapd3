"""The connector at work: sending what the Authenticator has, and carrying changes to it.

One loop does both, so that a change just carried out is answered before the stream
tells of it. At the start, after losing a stream's place, and once a day, everything is
read and compared.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator

import httpx
from pymongo.errors import PyMongoError

from rapd3_necat.connector import records
from rapd3_necat.connector.authenticator import Away, Refused
from rapd3_necat.connector.database import Lost, Streams
from rapd3_necat.connector.home import Home

log = logging.getLogger("rapd3_necat.connector")

BATCH = 500
WAIT_S = 2.0  # how long to wait for a change before looking at the streams
Note = Callable[[str], None]


class Hub:
    """rapd3, by the interface in `docs/connector.md`."""

    def __init__(self, url: str, token: str, ca: str | None = None, http=None):
        self.http = http or httpx.Client(
            base_url=f"{url}/api/v1/connector",
            headers={"Authorization": f"Bearer {token}"},
            timeout=120,
            verify=ca or True,
        )

    def call(self, method: str, path: str, body: dict | None = None):
        response = self.http.request(method, path, json=body)
        response.raise_for_status()
        return response.json() if response.content else None


def everything(home: Home, kind: str, note: Callable[[str, str], None]) -> Iterator[tuple]:
    """Every record of a kind: (id, fields)."""
    db, scope = home.db, home.scope
    if kind in ("user", "membership") and not scope.only.people:
        return
    if kind == "membership":
        fields = {"group_ids": 1}
        users = {str(u["_id"]): u for u in db.db["users"].find({}, fields)}
        for group in db.find("groups"):
            if not scope.keeps(kind, group):
                continue
            for user_id in dict.fromkeys(map(str, group.get("user_ids") or [])):
                values = records.membership(group, users.get(user_id))
                source_id = records.membership_id(group["_id"], user_id)
                if values is not None:
                    yield source_id, values
                elif str(group.get("status") or "").upper() != records.GONE:
                    note(source_id, "only the group lists it, so not taken")
        return
    pucks = {}
    if kind == "sample":
        pucks = {p["_id"]: p.get("puck_name") for p in db.db["pucks"].find({}, {"puck_name": 1})}
    for document in db.find(records.COLLECTIONS[kind]):
        if not scope.keeps(kind, document):
            continue
        source_id = str(document["_id"])
        values = records.record(
            kind,
            document,
            puck_name=pucks.get(document.get("puck_id")),
            note=lambda text, i=source_id: note(i, text),
        )
        if values is not None:
            yield source_id, values


class Connector:
    def __init__(self, home: Home, hub: Hub, *, compare_every_h: float = 24.0):
        self.home, self.hub = home, hub
        self.compare_every_s = compare_every_h * 3600
        # The memberships sent, by group and by user, to know which are gone
        self.members: dict[str, set[str]] = defaultdict(set)

    # Sending

    def compare_all(self) -> Counter:
        """Send every record, and the list of all there are, kind by kind."""
        sent: Counter = Counter()
        self.members.clear()
        self.home.scope.look(self.home.db)
        for kind in records.KINDS:
            noted: Counter = Counter()

            def note(source_id: str, text: str, noted=noted, kind=kind) -> None:
                noted[text] += 1
                log.debug("%s %s: %s", kind, source_id, text)

            present, batch = [], {}
            for source_id, values in everything(self.home, kind, note):
                present.append(source_id)
                batch[source_id] = values
                if kind == "membership":
                    self._know(source_id)
                if len(batch) == BATCH:
                    self._send(kind, batch)
                    batch = {}
            if batch:
                self._send(kind, batch)
            if present:
                gone = self.hub.call("POST", f"/records/{kind}/compare", {"source_ids": present})
                if gone["retired"]:
                    log.info("%d of kind %s are gone and were retired", len(gone["retired"]), kind)
            for text, n in noted.items():
                log.warning("%s: %d %s", kind, n, text)
            sent[kind] = len(present)
        return sent

    def _send(self, kind: str, batch: dict[str, dict]) -> None:
        refused = self.hub.call("PUT", f"/records/{kind}", {"records": batch})["refused"]
        for source_id, why in refused.items():
            log.warning("%s %s: rapd3 did not take it: %s", kind, source_id, why)

    def _know(self, source_id: str) -> None:
        for end in source_id.split(":"):
            self.members[end].add(source_id)

    def send_changed(self, changed: set[tuple[str, str]]) -> None:
        """Send the documents a stream told of, and what follows from each."""
        if any(c == "sessions" for c, _ in changed) and self.home.scope.look(self.home.db):
            # A group with its projects and samples is to be sent, or no longer to be
            raise Lost("other groups have the sessions that are sent")
        batches: dict[str, dict] = defaultdict(dict)
        kinds = {c: k for k, c in records.COLLECTIONS.items()}
        memberships: set[str] = set()
        todo: set[tuple[str, str]] = set()
        for collection, source_id in changed:
            if collection == "pucks":  # a sample carries its puck's name
                puck = self.home.db.one("pucks", source_id)
                held = self.home.db.find("samples", {"puck_id": puck["_id"]}) if puck else ()
                todo |= {("sample", str(s["_id"])) for s in held}
                continue
            todo.add((kinds[collection], source_id))
            if collection in ("users", "groups"):
                document = self.home.db.one(collection, source_id) or {}
                other = "group_ids" if collection == "users" else "user_ids"
                memberships |= self.members[source_id]
                for i in document.get(other) or []:
                    pair = (i, source_id) if collection == "users" else (source_id, i)
                    memberships.add(records.membership_id(*pair))
        todo |= {("membership", i) for i in memberships}
        for kind, source_id in sorted(todo):
            values = self.home.read(kind, source_id)
            if values is not None:
                batches[kind][source_id] = values
                if kind == "membership":
                    self._know(source_id)
                continue
            self.hub.call("DELETE", f"/records/{kind}/{source_id}")
            for end in source_id.split(":") if kind == "membership" else ():
                self.members[end].discard(source_id)
        for kind in records.KINDS:
            if batches[kind]:
                self._send(kind, batches[kind])

    # Changing

    def carry_changes(self, wait: float = 0) -> int:
        """Carry out what waits, in order, answering each."""
        changes = self.hub.call("GET", f"/changes?wait={wait}")["changes"]
        for change in changes:
            said = f"{change['action']} {change['kind']} {change['source_id']}"
            try:
                source_id, values = self.home.carry_out(change)
            except Refused as why:
                log.info("%s: refused: %s", said, why)
                answer = {"accepted": False, "reason": str(why)}
            else:
                log.info("%s: done", said)
                answer = {"accepted": True, "source_id": source_id, "values": values}
                if change["kind"] == "membership" and values is not None:
                    self._know(source_id)
            self._answer(f"/changes/{change['change_id']}/answer", answer, said)
        return len(changes)

    def _answer(self, path: str, answer: dict, said: str) -> None:
        """Give it. One rapd3 cannot take must not be given for ever, holding up the rest:
        it was done, so that is said without the record, which is sent again later."""
        try:
            self.hub.call("POST", path, answer)
        except httpx.HTTPStatusError as error:
            if error.response.status_code not in (404, 409, 422):
                raise
            log.error("%s: rapd3 did not take the answer: %s", said, error.response.text)
            if error.response.status_code == 422 and answer.pop("values", None) is not None:
                self._answer(path, answer, said)

    # The loop

    def run(self, stop: threading.Event) -> None:
        pause = 1.0
        while not stop.is_set():
            streams = None
            try:
                self.hub.call("PUT", "/description", records.description(bool(self.home.auth)))
                streams = Streams(self.home.db)  # first, so that nothing is missed meanwhile
                began = time.monotonic()
                log.info("sent %s", dict(self.compare_all()))
                pause = 1.0
                while not stop.is_set():
                    if time.monotonic() - began > self.compare_every_s:
                        break
                    self._carry_or_wait()
                    if changed := streams.changed():
                        self.send_changed(changed)
            except Lost as why:
                log.warning("comparing everything again: %s", why)
            except httpx.HTTPStatusError as error:
                if error.response.status_code == 401:
                    raise SystemExit("rapd3 does not know this token") from None
                log.error("rapd3 said %s: %s", error.response.status_code, error.response.text)
                pause = self._pause(stop, pause)
            except (httpx.HTTPError, PyMongoError) as error:
                log.error("%s: %s", type(error).__name__, error)
                pause = self._pause(stop, pause)
            finally:
                if streams is not None:
                    streams.close()

    def _carry_or_wait(self) -> None:
        """A change is left waiting while the Authenticator is away; reading goes on."""
        try:
            self.carry_changes(WAIT_S)
        except Away as why:
            log.error("the Authenticator is away: %s", why)
            time.sleep(WAIT_S)

    def _pause(self, stop: threading.Event, pause: float) -> float:
        stop.wait(pause)
        return min(pause * 2, 60.0)
