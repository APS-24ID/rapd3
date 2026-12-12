"""The sender's log: one JSON line per entry read, one file per UTC day.

Each line holds the entry exactly as it arrived and what the sender made of it, so
the log can be compared later with what was collected and with the stream itself.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import IO, Any


def file_for(directory: Path, day: date) -> Path:
    return directory / f"{day.isoformat()}.jsonl"


class EntryLog:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self._day: date | None = None
        self._file: IO[str] | None = None

    def write(self, record: dict[str, Any], now: datetime | None = None) -> None:
        now = now or datetime.now(UTC)
        record = {"logged_at": now.isoformat(), **record}
        if now.date() != self._day:
            self.close()
            self._day = now.date()
            self._file = open(  # noqa: SIM115 - held open across writes, closed in close()
                file_for(self.directory, self._day), "a", encoding="utf-8"
            )
        assert self._file is not None
        self._file.write(json.dumps(record, sort_keys=True) + "\n")

    def sync(self) -> None:
        """Make what was written durable; called before entries are acknowledged."""
        if self._file is not None:
            self._file.flush()
            os.fsync(self._file.fileno())

    def close(self) -> None:
        if self._file is not None:
            self.sync()
            self._file.close()
            self._file = None

    def __enter__(self) -> EntryLog:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def read(directory: Path, since: datetime, until: datetime) -> Iterator[dict[str, Any]]:
    """Every record in the files that can hold entries from `since` to `until`.

    A file is named by the day an entry was logged, which can be a day after the
    entry was added to the stream, so one extra day is read on each side.
    """
    day = since.date() - timedelta(days=1)
    while day <= until.date() + timedelta(days=1):
        path = file_for(directory, day)
        if path.exists():
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        yield json.loads(line)
        day += timedelta(days=1)
