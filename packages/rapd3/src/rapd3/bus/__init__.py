"""The message layer between rapd3's own processes (signalling note, sections 1 and 14).

Streams with consumer groups, as Redis has them, and keys that expire. Every entry
carries the envelope: `type`, `v`, `msg_id`, `at`, `from` and a JSON `body`. A
reader in a group gets each entry once, and it stays pending until acknowledged,
so a reader that crashes gets it again; every handler is safe to repeat.

`LocalBus` keeps all of it in one SQLite file, for a single machine with no Redis.
`RedisBus` keeps it in Redis or Valkey, for workers on other machines (M3,
decision 35); `open_bus` chooses.
"""

import os
import stat
from pathlib import Path
from typing import Protocol

from rapd3.bus.local import LocalBus
from rapd3.bus.message import Message

CREDENTIALS = Path("~/.config/rapd3").expanduser()


class Bus(Protocol):
    def add(
        self,
        stream: str,
        type: str,
        body: dict,
        *,
        sender: str,
        v: int = 1,
        msg_id: str | None = None,
    ) -> str:
        """Add an entry; `msg_id` is the sender's own, if it gives the same message the
        same id every time it sends it, so a receiver can drop a repeat."""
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

    def trim_older(self, stream: str, age_s: float) -> int:
        """Remove entries older than `age_s` seconds; how many."""

    def entries(self, stream: str, after: str = "0") -> list[Message]:
        """Every entry after an id, without a group (XRANGE)."""

    def set_key(self, key: str, value: str, ttl_s: float | None = None) -> None: ...

    def get_key(self, key: str) -> str | None: ...

    def delete_key(self, key: str) -> None: ...


def prefix_for(site: str) -> str:
    return f"rapd3:{site}:"


def redis_password(user: str | None, path: Path | None = None) -> str | None:
    """A Redis password: from `$RAPD3_REDIS_PASSWORD`, else from a file readable by
    its owner alone, `~/.config/rapd3/redis-<user>.password` unless named."""
    if os.environ.get("RAPD3_REDIS_PASSWORD"):
        return os.environ["RAPD3_REDIS_PASSWORD"]
    path = path or (CREDENTIALS / f"redis-{user or 'default'}.password")
    if not path.exists():
        return None
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise PermissionError(f"{path} must be readable by its owner alone (chmod 600)")
    return path.read_text().strip() or None


def open_bus(
    *,
    local: Path,
    redis: str | None = None,
    site: str = "local",
    username: str | None = None,
    password: str | None = None,
    ca: str | None = None,
) -> "Bus":
    """`RedisBus` when a Redis address is given, else `LocalBus` in the file `local`.

    The address names the user, never the password: `redis://rapd3-hub@host:6379/0`,
    or `rediss://` for TLS.
    """
    if not redis:
        return LocalBus(local, prefix=prefix_for(site))
    from urllib.parse import urlsplit

    from rapd3.bus.redis_bus import RedisBus

    username = username or urlsplit(redis).username
    if password is None:
        password = redis_password(username)
    return RedisBus(redis, prefix=prefix_for(site), username=username, password=password, ca=ca)


__all__ = ["Bus", "LocalBus", "Message", "open_bus", "prefix_for", "redis_password"]
