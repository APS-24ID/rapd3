"""The message layer between rapd3's own processes (signalling note, sections 1 and 14).

Streams with consumer groups, as Redis has them, and keys that expire. Every entry
carries the envelope: `type`, `v`, `msg_id`, `at`, `from` and a JSON `body`. A
reader in a group gets each entry once, and it stays pending until acknowledged,
so a reader that crashes gets it again; every handler is safe to repeat.

`LocalBus` keeps all of it in one SQLite file, for a single machine with no Redis.
`RedisBus` keeps it in Redis or Valkey, for workers on other machines (M3,
decision 35): one server, or a master and its replicas behind Sentinel (decision 39,
amended); `open_bus` chooses.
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

    def entries_from(self, stream: str, first: str) -> list[Message]:
        """Every entry from an id on, that one included."""

    def first(self, stream: str) -> Message | None:
        """The stream's oldest entry, if it holds any."""

    def last(self, stream: str) -> Message | None:
        """The stream's newest entry, if it holds any."""

    def set_key(
        self, key: str, value: str, ttl_s: float | None = None, *, once: bool = False
    ) -> None:
        """Set a key, for `ttl_s` if given. `once`: do not wait for a message layer that
        is away, for a key that is only shown."""

    def get_key(self, key: str) -> str | None: ...

    def delete_key(self, key: str) -> None: ...


def prefix_for(site: str) -> str:
    return f"rapd3:{site}:"


def redis_password(user: str | None, path: Path | None = None) -> str | None:
    """A Redis password: from `$RAPD3_REDIS_PASSWORD`, else from a file readable by
    its owner alone, `~/.config/rapd3/redis-<user>.password` unless named."""
    return _secret(
        "RAPD3_REDIS_PASSWORD", path or (CREDENTIALS / f"redis-{user or 'default'}.password")
    )


def sentinel_password_for(user: str | None, path: Path | None = None) -> str | None:
    """The Sentinels' own password, if they ask for one: from `$RAPD3_SENTINEL_PASSWORD`,
    else from `~/.config/rapd3/sentinel-<user>.password`, readable by its owner alone."""
    return _secret(
        "RAPD3_SENTINEL_PASSWORD", path or (CREDENTIALS / f"sentinel-{user or 'default'}.password")
    )


def _secret(variable: str, path: Path) -> str | None:
    if os.environ.get(variable):
        return os.environ[variable]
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
    sentinel_password: str | None = None,
    cert: str | None = None,
    key: str | None = None,
) -> "Bus":
    """`RedisBus` when a Redis address is given, else `LocalBus` in the file `local`.

    The address names the user, never the password: `redis://rapd3-hub@host:6379/0`,
    `redis+sentinel://rapd3-hub@s1,s2,s3/MASTER/0` through Sentinel, and `rediss` for
    TLS (`rapd3.bus.address`). `ca`, `cert` and `key` are used only with TLS.
    """
    if not redis:
        return LocalBus(local, prefix=prefix_for(site))
    from rapd3.bus.address import parse
    from rapd3.bus.redis_bus import RedisBus

    address = parse(redis)
    username = username or address.username
    if password is None:
        password = redis_password(username)
    if sentinel_password is None and address.sentinel:
        sentinel_password = sentinel_password_for(address.sentinel_user)
    return RedisBus(
        redis,
        prefix=prefix_for(site),
        username=username,
        password=password,
        ca=ca,
        sentinel_password=sentinel_password,
        cert=cert,
        key=key,
    )


__all__ = [
    "Bus",
    "LocalBus",
    "Message",
    "open_bus",
    "prefix_for",
    "redis_password",
    "sentinel_password_for",
]
