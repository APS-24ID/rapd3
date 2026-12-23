"""What the copier remembers, in one SQLite file on a local disk: how far it has read
rapd3's events, and what became of each result.

An event is acknowledged on the stream only once it is here, so nothing rests on the
stream afterwards, and a result that cannot be copied yet holds up no other.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path

WAITING, COPIED, REFUSED, GIVEN_UP = "waiting", "copied", "refused", "given up"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cursor (one INTEGER PRIMARY KEY CHECK (one = 1), seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS results (
    result_id TEXT PRIMARY KEY, seq INTEGER NOT NULL, event TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'waiting', tries INTEGER NOT NULL DEFAULT 0,
    next_try REAL NOT NULL DEFAULT 0, failing_since REAL, folder TEXT, reason TEXT);
CREATE INDEX IF NOT EXISTS results_due ON results (state, next_try);
"""


class State:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    @property
    def seq(self) -> int | None:
        """The last event taken; None before the copier's first start."""
        row = self.db.execute("SELECT seq FROM cursor").fetchone()
        return row["seq"] if row else None

    def take(self, seq: int, events: Iterable[dict] = ()) -> None:
        """Keep these events' results to copy, and that events up to `seq` are taken,
        both or neither. A result already known is left as it is."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.executemany(
                "INSERT OR IGNORE INTO results (result_id, seq, event) VALUES (?, ?, ?)",
                [(e["result_id"], e["seq"], json.dumps(e)) for e in events],
            )
            self.db.execute("INSERT OR REPLACE INTO cursor VALUES (1, ?)", (seq,))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def due(self, now: float, limit: int) -> list[sqlite3.Row]:
        """Results to try now: those not tried yet, then those due longest."""
        return self.db.execute(
            "SELECT * FROM results WHERE state = 'waiting' AND next_try <= ? "
            "ORDER BY next_try, seq LIMIT ?",
            (now, limit),
        ).fetchall()

    def ended(self, result_id: str, state: str, *, folder=None, reason=None) -> None:
        self.db.execute(
            "UPDATE results SET state = ?, folder = ?, reason = ? WHERE result_id = ?",
            (state, folder, reason, result_id),
        )

    def later(self, result_id: str, next_try: float, reason: str, *, failed_at=None) -> None:
        """Try again at `next_try`; `failed_at` if the fault was this result's own."""
        self.db.execute(
            "UPDATE results SET next_try = ?, reason = ?, tries = tries + ?, "
            "failing_since = COALESCE(failing_since, ?) WHERE result_id = ?",
            (next_try, reason, failed_at is not None, failed_at, result_id),
        )

    def retry(self, result_ids: list[str]) -> int:
        """Try results again that were refused or given up, or are waiting; how many."""
        sql = (
            "UPDATE results SET state = 'waiting', tries = 0, next_try = 0, failing_since = NULL "
            "WHERE state != 'copied'"
        )
        if not result_ids:
            return self.db.execute(sql).rowcount
        return sum(self.db.execute(sql + " AND result_id = ?", (r,)).rowcount for r in result_ids)

    def counts(self) -> dict[str, int]:
        rows = self.db.execute("SELECT state, COUNT(*) AS n FROM results GROUP BY state")
        return {r["state"]: r["n"] for r in rows}

    def not_copied(self) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM results WHERE state != 'copied' ORDER BY seq"
        ).fetchall()

    def close(self) -> None:
        self.db.close()
