"""The ledger: an append-only list of accepted results' record hashes (ADR 0007).

Each entry is `{seq, record_hash, prev_entry_hash, time}`; an entry's own hash is
sha256 over its canonical JSON, and the next entry carries it. Removing,
reordering or slipping in an entry breaks every hash after it. The hub keeps the
ledger in its store; until the hub exists it is a JSON Lines file.
"""

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from rapd3.contract.base import sha256_of


@dataclass(frozen=True)
class Entry:
    seq: int
    record_hash: str
    prev_entry_hash: str | None
    time: str

    @property
    def entry_hash(self) -> str:
        return sha256_of(asdict(self))


def read(path: Path) -> list[Entry]:
    """The ledger from a JSON Lines file, or from a hub's store (a `.db` file or its folder)."""
    if path.is_dir():
        path = path / "store.db"
    if path.suffix == ".db":
        return read_store(path)
    if not path.exists():
        return []
    with path.open() as f:
        return [Entry(**json.loads(line)) for line in f if line.strip()]


def append(path: Path, record_hash: str, *, time: str | None = None) -> Entry:
    """Add a record hash after the last entry, and write it through to disk."""
    entries = read(path)
    last = entries[-1] if entries else None
    entry = Entry(
        seq=last.seq + 1 if last else 1,
        record_hash=record_hash,
        prev_entry_hash=last.entry_hash if last else None,
        time=time or datetime.now(UTC).isoformat(timespec="seconds"),
    )
    with path.open("a") as f:
        f.write(json.dumps(asdict(entry), sort_keys=True) + "\n")
        f.flush()
    return entry


def read_store(path: Path) -> list[Entry]:
    """The ledger table of a hub's store, opened read-only."""
    import sqlite3

    if not path.exists():
        raise FileNotFoundError(f"no hub store {path}")
    db = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT seq, record_hash, prev_entry_hash, time FROM ledger ORDER BY seq"
        ).fetchall()
    finally:
        db.close()
    return [Entry(*row) for row in rows]


def check(entries: list[Entry]) -> list[str]:
    """Where the chain is broken; empty if it is whole."""
    problems = []
    previous: Entry | None = None
    for i, entry in enumerate(entries):
        if entry.seq != i + 1:
            problems.append(f"entry {i + 1} has seq {entry.seq}")
        expected = previous.entry_hash if previous else None
        if entry.prev_entry_hash != expected:
            problems.append(f"entry {entry.seq} does not follow the entry before it")
        previous = entry
    return problems


def head(entries: list[Entry]) -> tuple[int, str] | None:
    """The ledger's head, as the hub publishes it: seq and entry hash."""
    return (entries[-1].seq, entries[-1].entry_hash) if entries else None


def find(entries: list[Entry], record_hash: str) -> Entry | None:
    return next((e for e in entries if e.record_hash == record_hash), None)
