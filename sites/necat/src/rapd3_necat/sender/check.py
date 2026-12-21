"""Compare the sender's log with the streams, reading the streams only.

This is how M0(c) shows that a second consumer group sees every entry: every
entry the stream still holds for a time window should be in the log. It uses
`XRANGE` and `XINFO GROUPS` only, so it changes nothing on the beamline's Redis.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import redis

from rapd3_necat.sender import entrylog
from rapd3_necat.sender.config import SenderConfig

BATCH = 1000


def stream_id_at(moment: datetime) -> str:
    """The smallest stream id at or after a moment (ids start with milliseconds)."""
    return f"{int(moment.timestamp() * 1000)}-0"


def id_time(entry_id: str) -> datetime:
    return datetime.fromtimestamp(int(entry_id.split("-")[0]) / 1000, UTC)


@dataclass
class StreamCheck:
    name: str
    exists: bool = True
    in_stream: int = 0
    logged: int = 0
    missing: list[str] = field(default_factory=list)  # in the stream, not in the log
    gone: list[str] = field(default_factory=list)  # in the log, no longer in the stream
    first_kept: str | None = None  # the oldest entry the stream still holds
    groups: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Check:
    since: datetime
    until: datetime
    streams: list[StreamCheck]
    signals: Counter = field(default_factory=Counter)  # (kind, state) -> count
    no_signal: Counter = field(default_factory=Counter)  # reason -> count
    problems: Counter = field(default_factory=Counter)  # problem -> count
    notes: Counter = field(default_factory=Counter)  # note -> count

    @property
    def missing(self) -> int:
        return sum(len(s.missing) for s in self.streams)

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": "sender-check",
            "version": 1,
            "since": self.since.isoformat(),
            "until": self.until.isoformat(),
            "streams": [vars(s) for s in self.streams],
            "signals": [
                {"kind": k, "state": s, "count": n} for (k, s), n in sorted(self.signals.items())
            ],
            "no_signal": dict(self.no_signal),
            "problems": dict(self.problems),
            "notes": dict(self.notes),
        }


def stream_ids(client: redis.Redis, name: str, since: datetime, until: datetime) -> list[str]:
    start, end = stream_id_at(since), stream_id_at(until)
    ids: list[str] = []
    while True:
        batch = client.xrange(name, min=start, max=end, count=BATCH)
        ids.extend(entry_id for entry_id, _fields in batch)
        if len(batch) < BATCH:
            return [i for i in ids if i != end]  # the window ends just before `until`
        last_ms, last_seq = batch[-1][0].split("-")
        start = f"{last_ms}-{int(last_seq) + 1}"


def check(client: redis.Redis, config: SenderConfig, since: datetime, until: datetime) -> Check:
    logged: dict[str, set[str]] = {s.name: set() for s in config.streams}
    result = Check(since=since, until=until, streams=[])
    for record in entrylog.read(config.log_directory, since, until):
        name, entry_id = record.get("stream"), record.get("id")
        if name not in logged or not since <= id_time(entry_id) < until:
            continue
        logged[name].add(entry_id)
        signal = record.get("signal")
        if signal is not None:
            body = signal["body"]
            result.signals[(body.get("kind", "?"), body["state"])] += 1
        if record.get("no_signal"):
            result.no_signal[record["no_signal"]] += 1
        for problem in record.get("problems", []):
            result.problems[problem] += 1
        for note in record.get("notes", []):
            result.notes[note] += 1

    for stream in config.streams:
        report = StreamCheck(stream.name, logged=len(logged[stream.name]))
        result.streams.append(report)
        if not client.exists(stream.name):
            report.exists = False
            report.gone = sorted(logged[stream.name])
            continue
        in_stream = stream_ids(client, stream.name, since, until)
        report.in_stream = len(in_stream)
        report.missing = [i for i in in_stream if i not in logged[stream.name]]
        kept = set(in_stream)
        report.gone = sorted(i for i in logged[stream.name] if i not in kept)
        first = client.xrange(stream.name, count=1)
        report.first_kept = first[0][0] if first else None
        report.groups = [
            {
                "name": g["name"],
                "consumers": g["consumers"],
                "pending": g["pending"],
                "last_delivered": g["last-delivered-id"],
                "lag": g.get("lag"),
            }
            for g in client.xinfo_groups(stream.name)
        ]
    return result


def table(result: Check, group: str) -> str:
    lines = [f"From {result.since:%Y-%m-%d %H:%M} to {result.until:%Y-%m-%d %H:%M} UTC", ""]
    for s in result.streams:
        if not s.exists:
            lines.append(f"{s.name}: does not exist ({s.logged} entries logged)")
            continue
        lines.append(
            f"{s.name}: {s.in_stream} in stream, {s.logged} logged, "
            f"{len(s.missing)} missing, {len(s.gone)} logged but no longer in the stream"
        )
        if s.missing:
            shown = ", ".join(s.missing[:5]) + (" ..." if len(s.missing) > 5 else "")
            lines.append(f"  missing: {shown}")
        if s.first_kept and id_time(s.first_kept) > result.since:
            lines.append(
                f"  the stream keeps entries only from {id_time(s.first_kept):%Y-%m-%d %H:%M}"
            )
        for g in s.groups:
            mark = "  <- this sender" if g["name"] == group else ""
            lag = "?" if g["lag"] is None else g["lag"]
            lines.append(
                f"  group {g['name']}: {g['consumers']} consumers, {g['pending']} pending, "
                f"lag {lag}, last delivered {g['last_delivered']}{mark}"
            )
    lines.append("")
    if result.signals:
        lines.append("Signals it would have sent:")
        for (kind, state), n in sorted(result.signals.items()):
            lines.append(f"  {kind:<9} {state:<12} {n}")
    else:
        lines.append("No signals it would have sent.")
    if result.problems:
        lines.append("Signals with something missing:")
        for problem, n in result.problems.most_common():
            lines.append(f"  {n:>5}  {problem}")
    if result.no_signal:
        lines.append("Entries that gave no signal:")
        for reason, n in result.no_signal.most_common():
            lines.append(f"  {n:>5}  {reason}")
    if result.notes:
        lines.append("Notes:")
        for note, n in result.notes.most_common():
            lines.append(f"  {n:>5}  {note}")
    return "\n".join(lines)
