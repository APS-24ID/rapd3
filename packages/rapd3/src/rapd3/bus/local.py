"""The local back end: streams, consumer groups and expiring keys in one SQLite file.

Any number of processes on the machine may open the same file. Each operation is
one transaction taking the write lock at its start, so delivering an entry to a
group and recording it as pending cannot interleave with another reader's.
Waiting for an entry is polling, every 20 ms by default: fine on one machine.
"""

import json
import sqlite3
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from rapd3.bus.message import Message

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT, stream TEXT NOT NULL, type TEXT NOT NULL,
    v INTEGER NOT NULL, msg_id TEXT NOT NULL, at TEXT NOT NULL, sender TEXT NOT NULL,
    body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS entries_stream ON entries (stream, id);
CREATE TABLE IF NOT EXISTS groups (
    stream TEXT NOT NULL, name TEXT NOT NULL, delivered INTEGER NOT NULL,
    PRIMARY KEY (stream, name));
CREATE TABLE IF NOT EXISTS pending (
    stream TEXT NOT NULL, name TEXT NOT NULL, entry INTEGER NOT NULL,
    consumer TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (stream, name, entry));
CREATE TABLE IF NOT EXISTS keys (key TEXT PRIMARY KEY, value TEXT NOT NULL, expires REAL);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class LocalBus:
    def __init__(self, path: Path | str, *, prefix: str = "rapd3:local:", poll_s: float = 0.02):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.prefix = prefix
        self.poll_s = poll_s
        self._local = threading.local()
        self._db().executescript(SCHEMA)

    # Connections: one per thread, each transaction taking the write lock first

    def _db(self) -> sqlite3.Connection:
        db = getattr(self._local, "db", None)
        if db is None:
            db = sqlite3.connect(self.path, isolation_level=None, timeout=30)
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=30000")
            self._local.db = db
        return db

    class _Tx:
        def __init__(self, db):
            self.db = db

        def __enter__(self):
            self.db.execute("BEGIN IMMEDIATE")
            return self.db

        def __exit__(self, kind, *_):
            self.db.execute("COMMIT" if kind is None else "ROLLBACK")

    def _tx(self):
        return self._Tx(self._db())

    def _name(self, stream: str) -> str:
        return self.prefix + stream

    def _message(self, row) -> Message:
        id_, stream, type_, v, msg_id, at, sender, body = row
        return Message(
            stream=stream.removeprefix(self.prefix),
            entry_id=str(id_),
            type=type_,
            v=v,
            msg_id=msg_id,
            at=at,
            sender=sender,
            body=json.loads(body),
        )

    # Streams

    def add(
        self,
        stream: str,
        type: str,
        body: dict,
        *,
        sender: str,
        v: int = 1,
        msg_id: str | None = None,
        maxlen: int | None = None,
    ) -> str:
        """Add an entry; with `maxlen`, the stream is trimmed to that many."""
        with self._tx() as db:
            cursor = db.execute(
                "INSERT INTO entries (stream, type, v, msg_id, at, sender, body) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    self._name(stream),
                    type,
                    v,
                    msg_id or uuid.uuid4().hex,
                    _now(),
                    sender,
                    json.dumps(body, sort_keys=True),
                ),
            )
            if maxlen is not None:
                db.execute(
                    "DELETE FROM entries WHERE stream = ?1 AND id <= (SELECT id FROM entries "
                    "WHERE stream = ?1 ORDER BY id DESC LIMIT 1 OFFSET ?2)",
                    (self._name(stream), maxlen),
                )
            return str(cursor.lastrowid)

    def read(
        self, group: str, consumer: str, streams: list[str], *, block_s: float = 0, count: int = 100
    ) -> list[Message]:
        deadline = time.monotonic() + block_s
        while True:
            found = self._deliver(group, consumer, streams, count)
            if found or time.monotonic() >= deadline:
                return found
            time.sleep(min(self.poll_s, max(0.0, deadline - time.monotonic())))

    def _deliver(self, group: str, consumer: str, streams: list[str], count: int) -> list[Message]:
        out = []
        with self._tx() as db:
            for stream in streams:
                name = self._name(stream)
                row = db.execute(
                    "SELECT delivered FROM groups WHERE stream = ? AND name = ?", (name, group)
                ).fetchone()
                if row is None:  # a new group starts at the stream's beginning
                    db.execute("INSERT INTO groups VALUES (?, ?, 0)", (name, group))
                    delivered = 0
                else:
                    delivered = row[0]
                rows = db.execute(
                    "SELECT id, stream, type, v, msg_id, at, sender, body FROM entries "
                    "WHERE stream = ? AND id > ? ORDER BY id LIMIT ?",
                    (name, delivered, count - len(out)),
                ).fetchall()
                if rows:
                    db.execute(
                        "UPDATE groups SET delivered = ? WHERE stream = ? AND name = ?",
                        (rows[-1][0], name, group),
                    )
                    db.executemany(
                        "INSERT INTO pending VALUES (?, ?, ?, ?, ?)",
                        [(name, group, r[0], consumer, time.time()) for r in rows],
                    )
                    out += [self._message(r) for r in rows]
                if len(out) >= count:
                    break
        return out

    def pending(self, group: str, stream: str) -> list[Message]:
        rows = (
            self._db()
            .execute(
                "SELECT e.id, e.stream, e.type, e.v, e.msg_id, e.at, e.sender, e.body "
                "FROM pending p JOIN entries e ON e.id = p.entry "
                "WHERE p.stream = ? AND p.name = ? ORDER BY e.id",
                (self._name(stream), group),
            )
            .fetchall()
        )
        return [self._message(r) for r in rows]

    def ack(self, group: str, stream: str, entry_id: str) -> None:
        with self._tx() as db:
            db.execute(
                "DELETE FROM pending WHERE stream = ? AND name = ? AND entry = ?",
                (self._name(stream), group, int(entry_id)),
            )

    def trim(self, stream: str, upto: str) -> int:
        with self._tx() as db:
            return db.execute(
                "DELETE FROM entries WHERE stream = ? AND id <= ?", (self._name(stream), int(upto))
            ).rowcount

    def trim_older(self, stream: str, age_s: float) -> int:
        cutoff = datetime.fromtimestamp(time.time() - age_s, UTC).isoformat(timespec="milliseconds")
        with self._tx() as db:
            return db.execute(
                "DELETE FROM entries WHERE stream = ? AND at < ?", (self._name(stream), cutoff)
            ).rowcount

    def entries(self, stream: str, after: str = "0") -> list[Message]:
        rows = (
            self._db()
            .execute(
                "SELECT id, stream, type, v, msg_id, at, sender, body FROM entries "
                "WHERE stream = ? AND id > ? ORDER BY id",
                (self._name(stream), int(after)),
            )
            .fetchall()
        )
        return [self._message(r) for r in rows]

    def entries_from(self, stream: str, first: str) -> list[Message]:
        return self.entries(stream, str(int(first) - 1))

    def first(self, stream: str) -> Message | None:
        return self._end(stream, "ASC")

    def last(self, stream: str) -> Message | None:
        return self._end(stream, "DESC")

    def _end(self, stream: str, order: str) -> Message | None:
        row = (
            self._db()
            .execute(
                "SELECT id, stream, type, v, msg_id, at, sender, body FROM entries "
                f"WHERE stream = ? ORDER BY id {order} LIMIT 1",
                (self._name(stream),),
            )
            .fetchone()
        )
        return None if row is None else self._message(row)

    # Keys

    def set_key(
        self, key: str, value: str, ttl_s: float | None = None, *, once: bool = False
    ) -> None:
        """`once` is for Redis, where a write may wait; here none does."""
        expires = time.time() + ttl_s if ttl_s is not None else None
        with self._tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO keys VALUES (?, ?, ?)", (self.prefix + key, value, expires)
            )

    def get_key(self, key: str) -> str | None:
        row = (
            self._db()
            .execute("SELECT value, expires FROM keys WHERE key = ?", (self.prefix + key,))
            .fetchone()
        )
        if row is None or (row[1] is not None and row[1] <= time.time()):
            return None
        return row[0]

    def delete_key(self, key: str) -> None:
        with self._tx() as db:
            db.execute("DELETE FROM keys WHERE key = ?", (self.prefix + key,))
