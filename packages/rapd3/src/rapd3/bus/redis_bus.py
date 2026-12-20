"""The Redis back end: the same streams, groups and keys as `LocalBus`, in Redis or Valkey.

Every key carries the installation's prefix, `rapd3:<site>:` (signalling note,
section 14). Entry ids are Redis's own, `<ms>-<seq>`. A group is made at the
start of its stream the first time it is read, and made again if Redis lost it.

Each process connects as its own Redis user (ADR 0014): the hub with rights over
the installation's keys and the access rules of workers' users, each worker only
to its own streams and heartbeat key (`worker_rules`). Passwords never go on a
command line: they come from a file under `~/.config/rapd3/`, readable by its
owner alone, or from the environment.

While Redis restarts, every operation waits and retries for up to a minute
(`RETRY_S`), so the hub and the workers ride through it; nothing that was
acknowledged is sent again, and nothing unacknowledged is lost if Redis keeps its
append-only file (`appendonly yes`), which rapd3 requires of a Redis it uses.
"""

import hashlib
import json
import time
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit

import redis
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry

from rapd3.bus.message import Message

RETRY_S = 60.0
FIELDS = ("type", "v", "msg_id", "at", "from", "body")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _next(entry_id: str) -> str:
    ms, seq = entry_id.split("-")
    return f"{ms}-{int(seq) + 1}"


class RedisBus:
    def __init__(
        self,
        url: str,
        *,
        prefix: str = "rapd3:local:",
        username: str | None = None,
        password: str | None = None,
        retry_s: float = RETRY_S,
        client: redis.Redis | None = None,
        ca: str | None = None,
    ):
        """`ca`: the certificate authority to check a `rediss://` server against."""
        # A user in the address would override `username` (redis-py takes the URL's
        # over its arguments), so the address is kept without one.
        parts = urlsplit(url)
        username = username or parts.username
        host = (parts.hostname or "") + (f":{parts.port}" if parts.port else "")
        self.url, self.prefix = urlunsplit(parts._replace(netloc=host)), prefix
        attempts = max(1, int(retry_s / 2))
        self.redis = client or redis.Redis.from_url(
            self.url,
            username=username,
            password=password,
            decode_responses=True,
            health_check_interval=15,
            socket_keepalive=True,
            retry=Retry(ExponentialBackoff(cap=2.0, base=0.1), attempts),
            retry_on_error=[RedisConnectionError, RedisTimeoutError],
            **({"ssl_ca_certs": str(ca)} if ca and self.url.startswith("rediss://") else {}),
        )
        self._groups: set[tuple[str, str]] = set()

    def _name(self, stream: str) -> str:
        return self.prefix + stream

    def _message(self, key: str, entry_id: str, fields: dict) -> Message:
        return Message(
            stream=key.removeprefix(self.prefix),
            entry_id=entry_id,
            type=fields["type"],
            v=int(fields["v"]),
            msg_id=fields["msg_id"],
            at=fields["at"],
            sender=fields["from"],
            body=json.loads(fields["body"]),
        )

    def _group(self, key: str, group: str, *, again: bool = False) -> None:
        """Make the group at the stream's start, once; `again` after Redis lost it."""
        if (key, group) in self._groups and not again:
            return
        try:
            self.redis.xgroup_create(key, group, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise
        self._groups.add((key, group))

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
    ) -> str:
        fields = {
            "type": type,
            "v": v,
            "msg_id": msg_id or uuid.uuid4().hex,
            "at": _now(),
            "from": sender,
            "body": json.dumps(body, sort_keys=True),
        }
        return self.redis.xadd(self._name(stream), fields)

    def read(
        self, group: str, consumer: str, streams: list[str], *, block_s: float = 0, count: int = 100
    ) -> list[Message]:
        keys = [self._name(s) for s in streams]
        for key in keys:
            self._group(key, group)
        block = int(block_s * 1000) if block_s > 0 else None  # BLOCK 0 would wait for ever
        try:
            found = self.redis.xreadgroup(
                group, consumer, {k: ">" for k in keys}, count=count, block=block
            )
        except ResponseError as error:
            if "NOGROUP" not in str(error):
                raise
            for key in keys:  # Redis lost its data: start the groups again
                self._group(key, group, again=True)
            return []
        out = []
        for key, entries in found or []:
            out += [self._message(key, entry_id, fields) for entry_id, fields in entries]
        return out

    def pending(self, group: str, stream: str) -> list[Message]:
        key = self._name(stream)
        try:
            waiting = self.redis.xpending_range(key, group, min="-", max="+", count=10_000)
        except ResponseError as error:
            if "NOGROUP" in str(error):
                return []
            raise
        out = []
        for item in waiting:
            entry_id = item["message_id"]
            for found_id, fields in self.redis.xrange(key, min=entry_id, max=entry_id):
                out.append(self._message(key, found_id, fields))
        return out

    def ack(self, group: str, stream: str, entry_id: str) -> None:
        self.redis.xack(self._name(stream), group, entry_id)

    def trim(self, stream: str, upto: str) -> int:
        return self.redis.xtrim(self._name(stream), minid=_next(upto), approximate=False)

    def trim_older(self, stream: str, age_s: float) -> int:
        """Remove entries older than `age_s` seconds (section 11, for `events`)."""
        cutoff = int((time.time() - age_s) * 1000)
        return self.redis.xtrim(self._name(stream), minid=f"{cutoff}-0", approximate=False)

    def entries(self, stream: str, after: str = "0") -> list[Message]:
        key = self._name(stream)
        start = "-" if after in ("0", "0-0") else f"({after}"
        return [self._message(key, i, f) for i, f in self.redis.xrange(key, min=start)]

    # Keys

    def set_key(self, key: str, value: str, ttl_s: float | None = None) -> None:
        px = max(1, int(ttl_s * 1000)) if ttl_s is not None else None
        self.redis.set(self.prefix + key, value, px=px)

    def get_key(self, key: str) -> str | None:
        return self.redis.get(self.prefix + key)

    def delete_key(self, key: str) -> None:
        self.redis.delete(self.prefix + key)

    def version(self) -> str:
        """The server's Redis version; Valkey gives the Redis version it matches."""
        return self.redis.info("server")["redis_version"]

    def run_id(self) -> str:
        """Redis's own id for this run of the server: it changes when Redis restarts."""
        return self.redis.info("server")["run_id"]

    def close(self) -> None:
        self.redis.close()


# Redis users and their access rules (ADR 0014)

# redis-py names itself with CLIENT SETINFO as it connects. Redis 7.2 and Valkey 7.2
# know the command; Redis 7.0 and 7.1 refuse a rule naming it, so a user is given it
# only on 7.2 or newer. Without it, redis-py carries on when the command is refused.
SETINFO = "+client|setinfo"

WORKER_COMMANDS = (
    "+ping",
    "+hello",
    "+client|setname",
    "+xreadgroup",
    "+xack",
    "+xpending",
    "+xrange",
    "+xgroup|create",
    "+xadd",
    "+set",
    "+get",
)


def knows_setinfo(version: str) -> bool:
    """Whether a server of this Redis version knows CLIENT SETINFO (7.2 or newer)."""
    major, minor = (int(part) for part in version.split(".")[:2])
    return (major, minor) >= (7, 2)


def worker_user(prefix: str, worker: str) -> str:
    """A worker's Redis user name: the installation's prefix, then the worker."""
    return prefix.replace(":", "-") + "worker-" + worker


def worker_rules(prefix: str, worker: str, setinfo: bool) -> list[str]:
    """What a worker's Redis user may touch: its own offer, control and report
    streams and its heartbeat key, with the few commands the worker uses; and, by a
    selector, deleting that key alone, as it stops. `setinfo` for Redis 7.2 or newer."""
    keys = [f"~{prefix}{name}:{worker}" for name in ("jobs", "control", "worker-events", "hb")]
    stop = f"(~{prefix}hb:{worker} +del)"
    commands = [*WORKER_COMMANDS, SETINFO] if setinfo else list(WORKER_COMMANDS)
    return ["reset", "on", "resetchannels", *keys, "-@all", *commands, stop]


def hub_rules(prefix: str) -> list[str]:
    """What the hub's Redis user may do: anything on the installation's keys, and
    make and remove workers' users. An administrator sets this user up once."""
    return [
        "on",
        "resetchannels",
        f"~{prefix}*",
        "+@all",
        "-@dangerous",
        "+info",
        "+acl|setuser",
        "+acl|deluser",
        "+acl|getuser",
    ]


def set_worker_user(bus: RedisBus, worker: str) -> tuple[str, str]:
    """Make (or renew) a worker's Redis user with a new password; its name and password."""
    password = uuid.uuid4().hex + uuid.uuid4().hex
    user = restore_worker_user(bus, worker, secret_hash(password))
    return user, password


def secret_hash(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def restore_worker_user(bus: RedisBus, worker: str, password_hash: str) -> str:
    """Make a worker's user, its password given by its sha256 (`#<hash>`)."""
    user = worker_user(bus.prefix, worker)
    rules = worker_rules(bus.prefix, worker, knows_setinfo(bus.version()))
    bus.redis.execute_command("ACL", "SETUSER", user, *rules, f"#{password_hash}")
    for stream in ("jobs", "control"):
        bus._group(bus._name(f"{stream}:{worker}"), worker, again=True)
    return user


def missing_users(bus: RedisBus, workers: dict[str, str]) -> list[str]:
    """Make again the users Redis has forgotten, as after a restart without an ACL
    file; `workers` maps each worker to its password's sha256. Those made again."""
    made = []
    for worker, password_hash in workers.items():
        if bus.redis.acl_getuser(worker_user(bus.prefix, worker)) is None:
            restore_worker_user(bus, worker, password_hash)
            made.append(worker)
    return made


def remove_worker_user(bus: RedisBus, worker: str) -> None:
    bus.redis.acl_deluser(worker_user(bus.prefix, worker))


def sender_rules(prefix: str, setinfo: bool) -> list[str]:
    """A sender's: it may add to the `signals` stream and do nothing else.
    `setinfo` for Redis 7.2 or newer."""
    rules = [
        "on",
        "resetchannels",
        f"~{prefix}signals",
        "-@all",
        "+ping",
        "+hello",
        "+client|setname",
        "+xadd",
    ]
    return [*rules, SETINFO] if setinfo else rules


def setup_text(site: str, user: str = "rapd3-hub", senders: list[str] = ()) -> str:
    """What an administrator runs once, in `redis-cli` as an admin user: the hub's
    user, with its own password, any senders' users, and the persistence rapd3 relies on."""
    prefix = f"rapd3:{site}:"
    rules = " ".join(hub_rules(prefix))
    sender_lines = "".join(
        f"#    on Redis 7.2 or newer, or Valkey:\n"
        f"ACL SETUSER {name} reset {' '.join(sender_rules(prefix, True))} >PASSWORD\n"
        f"#    or on Redis 7.0 or 7.1:\n"
        f"# ACL SETUSER {name} reset {' '.join(sender_rules(prefix, False))} >PASSWORD\n"
        for name in senders
    )
    if sender_lines:
        sender_lines = (
            "#    Each sender's user may only add signals; its password goes in the sender's\n"
            "#    site file's password_file, on its own machine. Redis before 7.2 refuses\n"
            f"#    +client|setinfo, so give it the second form:\n{sender_lines}"
        )
    return f"""# rapd3 on Redis, installation {site!r} (keys {prefix}*).
# 1. Keep an append-only file, synced every second at least, so that a restart
#    loses no message a process has not acknowledged (ADR 0014):
CONFIG SET appendonly yes
CONFIG SET appendfsync everysec
CONFIG REWRITE
# 2. The hub's user. Replace PASSWORD with a long random one, and keep it on the
#    hub's machine in ~/.config/rapd3/redis-{user}.password (chmod 600):
ACL SETUSER {user} reset {rules} >PASSWORD
{sender_lines}ACL SAVE
# (or CONFIG REWRITE if this Redis keeps its users in redis.conf, not an aclfile)
# 3. Then start the hub with: rapd3 start --redis redis://{user}@HOST:6379/0 --site {site}
#    Workers' users are made by the hub as each worker is added.
"""
