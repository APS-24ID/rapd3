"""The hub's store: rapd3's MongoDB database (ADR 0015).

MongoDB runs as a replica set, of one node on a single machine, so that a change
and its events are written in one multi-document transaction. Writes are
majority-acknowledged and journalled.

`Store.write` runs a function in a transaction, and runs it again if MongoDB says
the transaction failed for a passing reason (an election, a write conflict); the
function only reads, computes and writes, so running it again is safe. Within one
hub, writes also take a lock of the process first, as SQLite's write lock did, so
the hub's own threads never conflict. `Tx` loads records, and writes back at the
end of the function, and before every query, those it changed.

Every document carries its shape version, `v`. Opening the store moves documents
of an older shape forward (`SHAPES`), and refuses a database with documents of a
shape newer than this rapd3 knows, so upgrading rapd3 upgrades the store.

The hub holds a lock in the database, a lease the server's own clock times out,
and every transaction it writes first touches that lock where it names this hub:
a hub that has lost its lock cannot commit.
"""

import contextlib
import copy
import json
import logging
import os
import re
import stat
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import unquote, urlsplit

from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from rapd3.hub.models import (
    PEOPLE,
    RECORDS,
    Anticipation,
    Change,
    ChangeRequest,
    Connector,
    Dataset,
    Event,
    Job,
    LedgerEntry,
    Membership,
    Picture,
    Project,
    ProjectFile,
    Record,
    Result,
    Sample,
    Session,
    Share,
    SheetUpload,
    User,
    Worker,
)

log = logging.getLogger(__name__)

DEFAULT_URL = "mongodb://127.0.0.1:27017/?replicaSet=rs0"
DEFAULT_DATABASE = "rapd3"
CREDENTIALS = Path("~/.config/rapd3").expanduser()
SETTINGS = "store.json"  # in the data folder: the database it uses
HUB = "hub"  # the collection of the hub's own documents: its lock, the event counter, its place
LEASE_S = 15  # how long the hub's lock lasts unless renewed
BATCH = 500  # documents moved forward in one transaction

R = TypeVar("R", bound=Record)
T = TypeVar("T")


class StoreError(Exception):
    pass


class LockLost(StoreError):
    """Another hub holds the lock: this one must not write."""


# Shapes: for each collection, the steps that move a document from version n to
# n + 1, in order; a record's `shape` is the version it is written in. A step is a
# function of the document, returning it in the next shape.
SHAPES: dict[str, list[Callable[[dict], dict]]] = {r.collection: [] for r in RECORDS}

INDEXES: dict[type[Record], list[tuple[list[tuple[str, int]], dict]]] = {
    Dataset: [
        (
            [("source", ASCENDING), ("source_dataset_id", ASCENDING)],
            {
                "unique": True,
                "partialFilterExpression": {
                    "source": {"$type": "string"},
                    "source_dataset_id": {"$type": "string"},
                },
            },
        ),
        (
            [("locations.storage", ASCENDING), ("locations.key", ASCENDING)],
            {"unique": True, "partialFilterExpression": {"locations.key": {"$exists": True}}},
        ),
        ([("created", DESCENDING), ("_id", DESCENDING)], {}),
        ([("meta.beamline", ASCENDING), ("created", DESCENDING), ("_id", DESCENDING)], {}),
        ([("meta.session_id", ASCENDING), ("created", DESCENDING), ("_id", DESCENDING)], {}),
        ([("meta.sample_id", ASCENDING), ("created", DESCENDING), ("_id", DESCENDING)], {}),
        ([("meta.sender_ref", ASCENDING)], {}),
    ],
    Picture: [
        (
            [(k, ASCENDING) for k in ("record_id", "beamline", "point", "taken_at")],
            {"unique": True},
        ),
        ([("session_id", ASCENDING)], {}),
    ],
    Anticipation: [
        ([("source", ASCENDING), ("source_dataset_id", ASCENDING)], {}),
        ([("storage", ASCENDING), ("key", ASCENDING)], {}),
        ([("sender_ref", ASCENDING)], {}),
        ([("expires", ASCENDING)], {}),
    ],
    Job: [
        (
            [("state", ASCENDING), ("priority", DESCENDING), ("queued_at", ASCENDING)],
            {},
        ),
        ([("queued_at", DESCENDING), ("_id", DESCENDING)], {}),
        ([("waits_for", ASCENDING), ("state", ASCENDING)], {}),
        ([("dataset_id", ASCENDING), ("queued_at", DESCENDING)], {}),
        ([("state", ASCENDING), ("ended_at", DESCENDING)], {}),
    ],
    Result: [
        ([("record_hash", ASCENDING)], {"unique": True}),
        ([("job_id", ASCENDING)], {}),
        ([("dataset_id", ASCENDING)], {}),
        # A result corrects one other, and is corrected once
        (
            [("document.supersedes", ASCENDING)],
            {
                "unique": True,
                "partialFilterExpression": {"document.supersedes": {"$type": "string"}},
            },
        ),
    ],
    # A dataset's or a job's events in log order (`GET /events?dataset_id=`), without
    # walking the whole log
    Event: [
        (
            [("dataset_id", ASCENDING), ("_id", ASCENDING)],
            {"partialFilterExpression": {"dataset_id": {"$exists": 1}}},
        ),
        (
            [("job_id", ASCENDING), ("_id", ASCENDING)],
            {"partialFilterExpression": {"job_id": {"$exists": 1}}},
        ),
        # the signals refused lately, for the status page
        (
            [("kind", ASCENDING), ("_id", DESCENDING)],
            {"partialFilterExpression": {"kind": "signal.refused"}},
        ),
    ],
    LedgerEntry: [([("record_hash", ASCENDING)], {"unique": True})],
    ProjectFile: [
        ([("project_id", ASCENDING), ("name", ASCENDING)], {"unique": True}),
        ([("project_id", ASCENDING), ("added", ASCENDING), ("name", ASCENDING)], {}),
    ],
    Worker: [
        (
            [("token_hash", ASCENDING)],
            {"unique": True, "partialFilterExpression": {"token_hash": {"$type": "string"}}},
        ),
        (
            [("join_hash", ASCENDING)],
            {"unique": True, "partialFilterExpression": {"join_hash": {"$type": "string"}}},
        ),
    ],
}

# A feed's own id names one record of a kind.
for _cls in PEOPLE.values():
    INDEXES[_cls] = [
        (
            [("source", ASCENDING), ("source_id", ASCENDING)],
            {"unique": True, "partialFilterExpression": {"source": {"$type": "string"}}},
        )
    ]
INDEXES[User].append(
    (
        [("subject", ASCENDING)],
        {"unique": True, "partialFilterExpression": {"subject": {"$type": "string"}}},
    )
)
INDEXES[Membership] += [
    ([("user_id", ASCENDING), ("group_id", ASCENDING)], {"unique": True}),
    ([("group_id", ASCENDING)], {}),
]
INDEXES[Session] += [
    ([("group_id", ASCENDING), ("_id", DESCENDING)], {}),
    ([("beamline", ASCENDING), ("_id", DESCENDING)], {}),
]
INDEXES[Project].append(([("group_id", ASCENDING), ("_id", DESCENDING)], {}))
INDEXES[Sample] += [
    ([("group_id", ASCENDING), ("_id", DESCENDING)], {}),
    ([("project_id", ASCENDING), ("_id", DESCENDING)], {}),
]
INDEXES[SheetUpload] = [([("group_id", ASCENDING), ("_id", DESCENDING)], {})]
INDEXES[Share] = [([("result_id", ASCENDING), ("_id", DESCENDING)], {})]
INDEXES[Connector] = [
    (
        [("token_hash", ASCENDING)],
        {"unique": True, "partialFilterExpression": {"token_hash": {"$type": "string"}}},
    )
]
INDEXES[ChangeRequest] = [
    ([("connector", ASCENDING), ("state", ASCENDING), ("_id", ASCENDING)], {}),
    ([("group_id", ASCENDING), ("state", ASCENDING), ("_id", DESCENDING)], {}),
    ([("record_id", ASCENDING), ("state", ASCENDING)], {}),
]
INDEXES[Change] = [([("record_id", ASCENDING), ("_id", ASCENDING)], {})]


def mongo_password(user: str | None, path: Path | None = None) -> str | None:
    """A MongoDB password: from `$RAPD3_MONGO_PASSWORD`, else from a file readable by
    its owner alone, `~/.config/rapd3/mongo-<user>.password` unless named."""
    if os.environ.get("RAPD3_MONGO_PASSWORD"):
        return os.environ["RAPD3_MONGO_PASSWORD"]
    path = path or (CREDENTIALS / f"mongo-{user or 'default'}.password")
    if not path.exists():
        return None
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise PermissionError(f"{path} must be readable by its owner alone (chmod 600)")
    return path.read_text().strip() or None


def without_password(url: str) -> str:
    """The address with any password taken out, fit to write down or log: the
    user's, and a TLS key file's (`tlsCertificateKeyFilePassword`)."""
    url = re.sub(r"(//[^:/@]+):[^@/]*@", r"\1@", url)
    return re.sub(r"([?&])tlsCertificateKeyFilePassword=[^&]*&?", r"\1", url).rstrip("&?")


def client_for(url: str) -> MongoClient:
    """A client for the address, which names the user but never the password: that
    comes from `mongo_password`."""
    parts = urlsplit(url)
    options: dict[str, Any] = {
        "tz_aware": False,
        "uuidRepresentation": "standard",
        "serverSelectionTimeoutMS": 10_000,
    }
    if parts.username and parts.password is None:
        password = mongo_password(unquote(parts.username))
        if password is not None:
            options["password"] = password
    return MongoClient(url, **options)


class Tx:
    """Records read, and changed, within one transaction or snapshot.

    A record loaded twice is the same object. Changes to loaded records, and records
    added or deleted, are written at `flush`, which runs before every query and at
    the end of the transaction, so a query always sees what was changed before it.
    """

    def __init__(self, store: "Store", session, *, writing: bool):
        self.db = store.db
        self.session = session
        self.writing = writing
        self.loaded: dict[tuple[type, Any], tuple[Record, dict]] = {}
        self.added: list[Record] = []
        self.deleted: list[Record] = []
        self.events: list[Event] = []

    def _adopt(self, cls: type[R], doc: dict) -> R:
        key = (cls, doc["_id"])
        if key in self.loaded:
            return self.loaded[key][0]  # type: ignore[return-value]
        record = cls.from_doc(doc)
        self.loaded[key] = (record, copy.deepcopy(record.to_doc()))
        return record

    def get(self, cls: type[R], pk) -> R | None:
        key = (cls, cls.encode_value(cls.primary, pk))
        if key in self.loaded:
            return self.loaded[key][0]  # type: ignore[return-value]
        return self.find_one(cls, {cls.primary: pk})

    def find(
        self,
        cls: type[R],
        query: dict | None = None,
        *,
        sort: list[tuple[str, int]] | None = None,
        limit: int = 0,
    ) -> list[R]:
        self.flush()
        sort = [("_id" if k == cls.primary else k, d) for k, d in sort or []]
        cursor = self.db[cls.collection].find(
            cls.encode(query or {}), sort=sort or None, limit=limit, session=self.session
        )
        return [self._adopt(cls, doc) for doc in cursor]

    def find_one(self, cls: type[R], query: dict, *, sort=None) -> R | None:
        found = self.find(cls, query, sort=sort, limit=1)
        return found[0] if found else None

    def exists(self, cls: type[Record], query: dict) -> bool:
        self.flush()
        return (
            self.db[cls.collection].find_one(
                cls.encode(query), projection={"_id": 1}, session=self.session
            )
            is not None
        )

    def insert(self, record: Record) -> None:
        """Write a record now that is never changed after, such as an event."""
        self.db[record.collection].insert_one(record.to_doc(), session=self.session)

    def add(self, record: Record) -> None:
        self.added.append(record)

    def delete(self, record: Record) -> None:
        self.deleted.append(record)

    def flush(self) -> None:
        if not self.writing:
            return
        for record in self.deleted:
            self.db[record.collection].delete_one(
                {"_id": record.to_doc()["_id"]}, session=self.session
            )
            self.loaded.pop((type(record), record.to_doc()["_id"]), None)
        self.deleted = []
        for record in self.added:
            doc = record.to_doc()
            self.db[record.collection].insert_one(doc, session=self.session)
            self.loaded[(type(record), doc["_id"])] = (record, copy.deepcopy(doc))
        self.added = []
        for key, (record, was) in list(self.loaded.items()):
            doc = record.to_doc()
            if doc != was:
                self.db[record.collection].replace_one(
                    {"_id": doc["_id"]}, doc, session=self.session
                )
                self.loaded[key] = (record, copy.deepcopy(doc))

    def next_seq(self, counter: str) -> int:
        """The next number of a counter in the hub's collection. Every transaction
        that takes one writes the counter's document, so two cannot both commit at
        once: numbers are given in the order transactions commit, with no gaps."""
        found = self.db[HUB].find_one_and_update(
            {"_id": counter},
            {"$inc": {"seq": 1}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
            session=self.session,
        )
        return found["seq"]


class Store:
    """rapd3's database, opened, its shapes brought up to date and its indexes made."""

    def __init__(self, client: MongoClient, database: str):
        self.client = client
        self.name = database
        self.db = client.get_database(
            database,
            write_concern=WriteConcern("majority", j=True),
            read_concern=ReadConcern("majority"),
        )
        self.holder: str | None = None  # this hub, once it holds the lock
        self._writes = threading.RLock()

    def close(self) -> None:
        self.client.close()

    # Transactions

    def write(self, body: Callable[[Tx], T]) -> tuple[T, list[Event]]:
        """Run `body` in a transaction; returns what it returned and the events it wrote."""

        def run(session) -> tuple[T, Tx]:
            tx = Tx(self, session, writing=True)
            if self.holder is not None:
                self._fence(session)
            value = body(tx)
            tx.flush()
            return value, tx

        with self._writes, self.client.start_session() as session:
            value, tx = session.with_transaction(run)
        return value, tx.events

    def read(self, body: Callable[[Tx], T]) -> T:
        """Run `body` on one snapshot of the database."""
        with self.client.start_session(snapshot=True) as session:
            return body(Tx(self, session, writing=False))

    # The hub's lock

    def _fence(self, session) -> None:
        done = self.db[HUB].update_one(
            {"_id": "lock", "holder": self.holder}, {"$inc": {"writes": 1}}, session=session
        )
        if done.matched_count == 0:
            raise LockLost(f"{self.holder} no longer holds the hub's lock on {self.name}")

    def lock_holder(self) -> str | None:
        """Who holds the lock while it lasts, by the server's clock."""
        found = self.db[HUB].find_one(
            {"_id": "lock", "$expr": {"$gt": ["$expires", "$$NOW"]}}, projection={"holder": 1}
        )
        return found["holder"] if found else None

    def take_lock(self, me: str, *, stopped: str | None = None) -> bool:
        """Take the lock, if it is free, has lapsed, or is held by `stopped`, a hub
        known to have stopped. Returns whether it was taken."""
        free = [{"holder": me}, {"holder": None}, {"$expr": {"$lte": ["$expires", "$$NOW"]}}]
        if stopped:
            free.append({"holder": stopped})
        with self._writes:
            with contextlib.suppress(DuplicateKeyError):  # held by nobody, the first time
                self.db[HUB].insert_one({"_id": "lock", "holder": None, "expires": None})
            done = self.db[HUB].update_one(
                {"_id": "lock", "$or": free},
                [{"$set": {"holder": me, "expires": {"$add": ["$$NOW", LEASE_S * 1000]}}}],
            )
        if done.matched_count == 0:
            return False
        self.holder = me
        return True

    def renew_lock(self) -> None:
        """Extend the lock this hub holds; `LockLost` if it does not hold it."""
        with self._writes:
            done = self.db[HUB].update_one(
                {"_id": "lock", "holder": self.holder},
                [{"$set": {"expires": {"$add": ["$$NOW", LEASE_S * 1000]}}}],
            )
        if done.matched_count == 0:
            raise LockLost(f"{self.holder} no longer holds the hub's lock on {self.name}")

    def release_lock(self) -> None:
        if self.holder is not None:
            with self._writes:
                self.db[HUB].update_one(
                    {"_id": "lock", "holder": self.holder},
                    {"$set": {"holder": None, "expires": None}},
                )
            self.holder = None

    def claim(self, project_id: str) -> None:
        """Tie the database to the data folder whose project it is: a database that
        another folder uses is refused, as that folder's result files are not here."""
        self.db[HUB].update_one(
            {"_id": "place"}, {"$setOnInsert": {"project_id": project_id}}, upsert=True
        )
        found = self.db[HUB].find_one({"_id": "place"})
        if found["project_id"] != project_id:
            raise StoreError(
                f"database {self.name} belongs to the rapd3 folder of project "
                f"{found['project_id']}, not this one ({project_id})"
            )

    # Opening

    def prepare(self) -> None:
        existing = set(self.db.list_collection_names())
        for cls in RECORDS:
            if cls.collection not in existing:
                self.db.create_collection(cls.collection)
        if HUB not in existing:
            self.db.create_collection(HUB)
        for cls in RECORDS:
            self._bring_forward(cls)
        for cls, indexes in INDEXES.items():
            for keys, options in indexes:
                self.db[cls.collection].create_index(keys, **options)

    def _bring_forward(self, cls: type[Record]) -> None:
        collection = self.db[cls.collection]
        newer = collection.find_one({"v": {"$gt": cls.shape}}, projection={"v": 1})
        if newer is not None:
            raise StoreError(
                f"{self.name}.{cls.collection} holds documents of shape {newer['v']}, newer "
                f"than this rapd3's {cls.shape}: install the rapd3 that wrote them"
            )
        steps = SHAPES.get(cls.collection, [])
        older = {"$or": [{"v": {"$lt": cls.shape}}, {"v": {"$exists": False}}]}
        count = collection.count_documents(older)
        if not count:
            return
        log.warning(
            "moving %d documents of %s.%s forward to shape %d",
            count,
            self.name,
            cls.collection,
            cls.shape,
        )
        while True:
            batch = list(collection.find(older, limit=BATCH))
            if not batch:
                break

            def move(session, batch=batch):
                for doc in batch:
                    v = doc.get("v", 1)
                    for step in steps[v - 1 : cls.shape - 1]:
                        doc = step(doc)
                    doc["v"] = cls.shape
                    collection.replace_one({"_id": doc["_id"]}, doc, session=session)

            with self.client.start_session() as session:
                session.with_transaction(move)


def open_store(url: str | None = None, database: str | None = None) -> Store:
    """rapd3's database at `url` (default `$RAPD3_MONGO`, else a one-node replica set
    on this machine), named `database` (default `$RAPD3_MONGO_DATABASE`, else
    `rapd3`), its documents brought to this rapd3's shapes."""
    url = url or os.environ.get("RAPD3_MONGO") or DEFAULT_URL
    database = database or os.environ.get("RAPD3_MONGO_DATABASE") or DEFAULT_DATABASE
    if not isinstance(url, str) or not url.startswith(("mongodb://", "mongodb+srv://")):
        raise ValueError(
            f"{url!r} is not a MongoDB address (mongodb://...); the hub's store is "
            "MongoDB, not a file"
        )
    store = Store(client_for(url), database)
    try:
        store.prepare()
    except Exception:
        store.close()
        raise
    return store


# The data folder's database


def settings(data: Path) -> dict:
    """The database a data folder uses, as `rapd3 start` wrote it down."""
    path = data / SETTINGS
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def remember(data: Path, url: str | None, database: str | None) -> tuple[str, str]:
    """The database for a data folder: as given, else as written down, else the
    default; written down, without any password, for later commands."""
    kept = settings(data)
    url = url or kept.get("url") or os.environ.get("RAPD3_MONGO") or DEFAULT_URL
    database = (
        database
        or kept.get("database")
        or os.environ.get("RAPD3_MONGO_DATABASE")
        or DEFAULT_DATABASE
    )
    wanted = {"url": without_password(url), "database": database}
    if kept != wanted:
        data.mkdir(parents=True, exist_ok=True)
        (data / SETTINGS).write_text(json.dumps(wanted, indent=2) + "\n")
    return url, database


def open_folder_store(data: Path) -> Store:
    """The database of a data folder, as written down by `rapd3 start`."""
    kept = settings(data)
    if not kept:
        raise FileNotFoundError(f"no {SETTINGS} in {data}: rapd3 has not been started there")
    return open_store(kept["url"], kept["database"])


def stored_ledger(store: Store) -> list:
    from rapd3.contract.ledger import Entry

    return [
        Entry(seq=e.seq, record_hash=e.record_hash, prev_entry_hash=e.prev_entry_hash, time=e.time)
        for e in store.read(lambda tx: tx.find(LedgerEntry, sort=[("seq", ASCENDING)]))
    ]


def stored_results(store: Store) -> dict[str, dict]:
    return {
        r.id: r.document for r in store.read(lambda tx: tx.find(Result, sort=[("id", ASCENDING)]))
    }
