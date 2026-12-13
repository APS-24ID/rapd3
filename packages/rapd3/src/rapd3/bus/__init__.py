"""The message layer between rapd3's own processes (signalling note, sections 1 and 14).

Streams with consumer groups, as Redis has them, and keys that expire. Every entry
carries the envelope: `type`, `v`, `msg_id`, `at`, `from` and a JSON `body`. A
reader in a group gets each entry once, and it stays pending until acknowledged,
so a reader that crashes gets it again; every handler is safe to repeat.

`LocalBus` keeps all of it in one SQLite file, for a single machine with no Redis.
A Redis back end, with the same operations, comes in M3 (decision 35).
"""

from typing import Protocol

from rapd3.bus.local import LocalBus
from rapd3.bus.message import Message


class Bus(Protocol):
    def add(self, stream: str, type: str, body: dict, *, sender: str, v: int = 1) -> str:
        """Append an entry; its id."""

    def read(
        self, group: str, consumer: str, streams: list[str], *, block_s: float = 0, count: int = 100
    ) -> list[Message]:
        """Entries not yet delivered to the group, waiting up to `block_s` for one."""

    def pending(self, group: str, stream: str) -> list[Message]:
        """Entries delivered to the group and not acknowledged."""

    def ack(self, group: str, stream: str, entry_id: str) -> None: ...

    def trim(self, stream: str, upto: str) -> int:
        """Remove entries up to and including `upto`; how many."""

    def entries(self, stream: str, after: str = "0") -> list[Message]:
        """Every entry after an id, without a group (XRANGE)."""

    def set_key(self, key: str, value: str, ttl_s: float | None = None) -> None: ...

    def get_key(self, key: str) -> str | None: ...

    def delete_key(self, key: str) -> None: ...


__all__ = ["Bus", "LocalBus", "Message"]
