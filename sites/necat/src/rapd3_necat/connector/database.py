"""The Authenticator's database, read only (ADR 0009).

Everything read from `users` passes through here, with the password hashes left out by
the server. A change stream carries only which document changed, never its fields; the
document is then read as any other.
"""

from __future__ import annotations

from collections.abc import Iterator

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import MongoClient
from pymongo.errors import OperationFailure, PyMongoError

SECRET = {"pass": 0, "pass_history": 0}
WATCHED = ("users", "groups", "sessions", "projects", "samples", "pucks")
# Only which document changed: no field of it, so no hash
ONLY_WHICH = [{"$project": {"operationType": 1, "documentKey": 1}}]


class Lost(Exception):
    """A change stream cannot go on from where it was: compare everything again."""


def oid(text) -> ObjectId | None:
    try:
        return ObjectId(str(text))
    except InvalidId:
        return None


class Database:
    def __init__(self, url: str, name: str, client: MongoClient | None = None):
        self.client = client or MongoClient(
            url, serverSelectionTimeoutMS=5000, appname="rapd3-necat-connector"
        )
        self.db = self.client[name]

    def find(self, collection: str, query: dict | None = None, **options) -> Iterator[dict]:
        hidden = SECRET if collection == "users" else None
        return self.db[collection].find(query or {}, hidden, **options)

    def one(self, collection: str, source_id) -> dict | None:
        key = oid(source_id)
        if key is None:
            return None
        return next(iter(self.find(collection, {"_id": key}, limit=1)), None)

    def user_by_email(self, email: str) -> dict | None:
        same = {"locale": "en", "strength": 2}  # in any capitals
        return next(iter(self.find("users", {"email": email}, collation=same, limit=1)), None)


class Streams:
    """What changed since this was made, in any of the collections."""

    def __init__(self, database: Database):
        self.streams = {
            name: database.db[name].watch(ONLY_WHICH, max_await_time_ms=20) for name in WATCHED
        }

    def changed(self, most: int = 1000) -> set[tuple[str, str]]:
        """The documents changed since last asked: (collection, id)."""
        out: set[tuple[str, str]] = set()
        for name, stream in self.streams.items():
            try:
                while len(out) < most and (event := stream.try_next()) is not None:
                    if event["operationType"] in ("invalidate", "drop", "rename"):
                        raise Lost(f"{name}: {event['operationType']}")
                    if key := event.get("documentKey"):
                        out.add((name, str(key["_id"])))
            except OperationFailure as error:  # its place is no longer in the oplog
                raise Lost(f"{name}: {error}") from error
            if not stream.alive:
                raise Lost(f"{name}: the stream ended")
        return out

    def close(self) -> None:
        for stream in self.streams.values():
            try:
                stream.close()
            except PyMongoError:
                continue
