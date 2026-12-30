"""Which of the Authenticator's records are sent, when a site wants only some of them.

A session is kept by its beamline and when it started; a group if one of its sessions is
kept; a project or sample if its group is. People, and who is in which group, are sent
for the groups that are kept, or not at all.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from rapd3_necat.connector.database import Database


@dataclass(frozen=True)
class Only:
    """The settings' `[only]`. One that says nothing keeps everything."""

    beamlines: tuple[str, ...] = ()
    since: datetime | None = None  # sessions that started then or later
    people: bool = True

    @property
    def sessions(self) -> dict:
        """The sessions to keep, as a query; empty for all of them."""
        query: dict = {}
        if self.beamlines:
            query["beamline"] = {"$in": list(self.beamlines)}
        if self.since:
            query["start_time"] = {"$gte": self.since}
        return query


@dataclass
class Scope:
    """`Only`, with the groups it comes to as last looked at."""

    only: Only = field(default_factory=Only)
    groups: frozenset[str] = frozenset()

    def look(self, database: Database) -> bool:
        """Find the groups again; whether they are others than before."""
        if not self.only.sessions:
            return False
        kept = database.db["sessions"].find(self.only.sessions, {"group_id": 1})
        before, found = self.groups, {str(s["group_id"]) for s in kept if s.get("group_id")}
        self.groups = frozenset(found)
        return self.groups != before

    def keeps(self, kind: str, document: dict) -> bool:
        """Whether a document is sent. For a membership, its group's; for a user, whose
        `group_ids` say where they are, their own."""
        if kind in ("user", "membership") and not self.only.people:
            return False
        if not self.only.sessions:
            return True
        if kind == "session":
            return self._session(document)
        if kind in ("group", "membership"):
            return str(document["_id"]) in self.groups
        if kind == "user":
            return any(str(g) in self.groups for g in document.get("group_ids") or [])
        return str(document.get("group_id")) in self.groups

    def _session(self, document: dict) -> bool:
        only, start = self.only, document.get("start_time")
        if only.beamlines and document.get("beamline") not in only.beamlines:
            return False
        if only.since is None:
            return True
        if not isinstance(start, datetime):
            return False
        return (start if start.tzinfo else start.replace(tzinfo=UTC)) >= only.since
