"""The Redis back end: the same streams, groups and keys as `LocalBus`, in Redis or Valkey.

Every key carries the installation's prefix, `rapd3:<site>:` (signalling note,
section 14). Entry ids are Redis's own, `<ms>-<seq>`. A group is made at the
start of its stream the first time it is read, and made again if Redis lost it.

The address is one server, or the Sentinels in front of a master and its replicas
(`rapd3.bus.address`): through Sentinel, every operation goes to the master, and
after a failover the client asks the Sentinels again and carries on with the new
master. TLS is used if the address says `rediss`.

Each process connects as its own Redis user (ADR 0014): the hub with rights over
the installation's keys, each worker only to its own streams and heartbeat key
(`worker_rules`). Users are made by an administrator, on every server, from the
commands rapd3 prints (`rapd3 redis`, `rapd3 pool add-worker`): `ACL SETUSER` is not
replicated, so the hub is given no right to make users, and only checks that each
server knows them (`missing_users`). Passwords never go on a command line: they come
from a file under `~/.config/rapd3/`, readable by its owner alone, or from the
environment.

While Redis restarts or fails over, every operation waits and retries for up to a
minute (`RETRY_S`), so the hub and the workers ride through it (`Patient`). Each try
takes its connection afresh, so through Sentinel each try asks where the master is
now. A restarted server keeps what its append-only file kept; a failover may lose the
last writes, since replication is asynchronous. Neither loses a result: the hub
records a result in its own store before confirming it, and a worker sends
`job.finished` again until it is confirmed (ADR 0014).

A read whose connection failed may have been answered with entries that never
arrived: they are pending for the reader, and no later read would give them. So
after such a read the reader's pending entries are read again (`read`); every
handler is safe to repeat.
"""

import hashlib
import json
import logging
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime

import redis
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ReadOnlyError, ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry
from redis.sentinel import Sentinel

from rapd3.bus.address import parse
from rapd3.bus.message import Message

log = logging.getLogger(__name__)

RETRY_S = 60.0
# Longer than any blocking read rapd3 makes (at most a second), so that a master that
# vanished without closing its connections is noticed, and the Sentinels asked again.
SOCKET_TIMEOUT_S = 10.0
# The waits between tries of one operation: doubling from the first to the last.
RETRY_WAITS_S = (0.1, 2.0)
PAGE = 1000  # pending entries read again at a time
FIELDS = ("type", "v", "msg_id", "at", "from", "body")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _next(entry_id: str) -> str:
    ms, seq = entry_id.split("-")
    return f"{ms}-{int(seq) + 1}"


def _worth_another_try(error: Exception) -> bool:
    """Whether an operation failed for want of a master to answer it: no connection,
    no answer in time, a server that is now a replica (`READONLY`), or a blocking read
    ended by the master's demotion (`UNBLOCKED`)."""
    if isinstance(error, (RedisConnectionError, RedisTimeoutError, ReadOnlyError)):
        return True
    return isinstance(error, ResponseError) and str(error).startswith("UNBLOCKED")


class Patient:
    """A Redis client whose commands are each tried again while there is no master to
    answer, for up to `retry_s`; every other attribute is the client's own.

    redis-py's own retry is not used, since it sends a command again on the
    connection it already had, to the address that connection already had: a
    command in flight as the master changed, such as a blocking read, went on trying
    the old master for as long as the retries lasted, though the Sentinels named the
    new one within seconds. Here the client tries a command once and closes the
    connection if it fails; the next try takes a connection from the pool, which
    through Sentinel asks where the master is before it connects.
    """

    def __init__(self, client: redis.Redis, retry_s: float, sleep=time.sleep):
        self.client, self.retry_s, self._sleep = client, retry_s, sleep
        self.failures = 0

    def call(self, name: str, *args, failed=None, once: bool = False, **kwargs):
        """Run the command `name`. `failed` is called each time a try fails, before the
        next; `once` gives up after the first try, for what is not worth waiting for."""
        command = getattr(self.client, name)
        deadline = time.monotonic() + (0 if once else self.retry_s)
        wait, longest = RETRY_WAITS_S
        while True:
            try:
                return command(*args, **kwargs)
            except Exception as error:
                if not _worth_another_try(error):
                    raise
                self.failures += 1
                if failed is not None:
                    failed()
                # Idle connections may be to the server that just failed: close them,
                # so that each is made again, to wherever the master now is.
                self.client.connection_pool.disconnect(inuse_connections=False)
                left = deadline - time.monotonic()
                if left <= 0:
                    raise
                self._sleep(min(wait, left))
                wait = min(wait * 2, longest)

    def __getattr__(self, name: str):
        attribute = getattr(self.client, name)
        if not callable(attribute):
            return attribute

        def call(*args, **kwargs):
            return self.call(name, *args, **kwargs)

        return call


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
        sentinel_password: str | None = None,
        cert: str | None = None,
        key: str | None = None,
    ):
        """`url`: one server or the Sentinels (`rapd3.bus.address`). `username` wins over
        the address's user. `ca`: the certificate authority to check servers (and
        Sentinels) against when the address asks for TLS. `cert` and `key`: this
        process's own certificate and key (PEM), for servers and Sentinels that ask
        clients for one (`tls-auth-clients yes`). `sentinel_password`: the Sentinels'
        own, if they ask for one."""
        address = parse(url)
        self.address = replace(address, username=username or address.username)
        # The address is kept without a user: the user is the connection's.
        self.url, self.prefix = self.address.url(user=False), prefix
        self._password, self._ca, self._sentinel_password = password, ca, sentinel_password
        self._cert, self._key = cert, key
        self.sentinel: Sentinel | None = None
        options = self._options() | {
            "health_check_interval": 15,
            "socket_keepalive": True,
            "retry": Retry(NoBackoff(), 0),  # one try: `Patient` does the retrying
        }
        if client is None and self.address.sentinel:
            self.sentinel = Sentinel(
                list(self.address.hosts), sentinel_kwargs=self._sentinel_options()
            )
            client = self.sentinel.master_for(self.address.master, db=self.address.db, **options)
        elif client is None:
            host, port = self.address.hosts[0]
            client = redis.Redis(host, port, db=self.address.db, **options)
        self.redis = Patient(client, retry_s)
        self._master: tuple[str, int] | None = None  # as last asked of the Sentinels
        self._groups: set[tuple[str, str]] = set()
        # Readers (group, consumer, key) one of whose reads failed on the way: entries
        # may be pending for them that they never saw.
        self._unsure: set[tuple[str, str, str]] = set()

    def _tls(self, on: bool) -> dict:
        """The TLS settings of a connection: none without TLS; else the certificate
        authority, this process's own certificate if given, and the hostname check."""
        if not on:
            return {}
        out = {"ssl": True, "ssl_check_hostname": self.address.check_hostname}
        if self._ca:
            out["ssl_ca_certs"] = str(self._ca)
        if self._cert:
            out["ssl_certfile"] = str(self._cert)
            out["ssl_keyfile"] = str(self._key or self._cert)
        return out

    def _options(self) -> dict:
        """What every connection to a Redis server is made with."""
        return {
            "username": self.address.username,
            "password": self._password,
            "decode_responses": True,
            "socket_timeout": SOCKET_TIMEOUT_S,
            "socket_connect_timeout": 5,
        } | self._tls(self.address.tls)

    def _sentinel_options(self) -> dict:
        return {
            "username": self.address.sentinel_user,
            "password": self._sentinel_password,
            "socket_timeout": 5,
            "socket_connect_timeout": 5,
        } | self._tls(self.address.tls_to_sentinels)

    def servers(self) -> list[tuple[str, int]]:
        """Every Redis server behind the address: the master first, then the replicas
        the Sentinels know (those they think up)."""
        if self.sentinel is None:
            return [self.address.hosts[0]]
        master = self.sentinel.discover_master(self.address.master)
        return [master, *self.sentinel.discover_slaves(self.address.master)]

    def master(self) -> tuple[str, int] | None:
        """Where the Sentinels say the master is now; None for one server, which has
        no other, and when they cannot say. When it has moved, idle connections are
        closed, so that the next command goes to the new master even if the old one
        has not yet closed them itself: it may take writes for some seconds more, and
        then drop them."""
        if self.sentinel is None:
            return None
        try:
            found = tuple(self.sentinel.discover_master(self.address.master))
        except redis.RedisError:
            return None
        if self._master is not None and found != self._master:
            self.redis.connection_pool.disconnect(inuse_connections=False)
        self._master = found
        return found

    def server(self, host: str, port: int) -> redis.Redis:
        """A client of one server, as this bus's user, with redis-py's own few retries."""
        return redis.Redis(host, port, db=self.address.db, **self._options())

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
        maxlen: int | None = None,
    ) -> str:
        """Add an entry; with `maxlen`, the stream is trimmed to about that many."""
        fields = {
            "type": type,
            "v": v,
            "msg_id": msg_id or uuid.uuid4().hex,
            "at": _now(),
            "from": sender,
            "body": json.dumps(body, sort_keys=True),
        }
        if maxlen is None:
            return self.redis.xadd(self._name(stream), fields)
        return self.redis.xadd(self._name(stream), fields, maxlen=maxlen, approximate=True)

    def read(
        self, group: str, consumer: str, streams: list[str], *, block_s: float = 0, count: int = 100
    ) -> list[Message]:
        keys = [self._name(s) for s in streams]
        for key in keys:
            self._group(key, group)
        block = int(block_s * 1000) if block_s > 0 else None  # BLOCK 0 would wait for ever
        readers = {(group, consumer, key) for key in keys}
        try:
            found = self.redis.call(
                "xreadgroup",
                group,
                consumer,
                {k: ">" for k in keys},
                count=count,
                block=block,
                failed=lambda: self._unsure.update(readers),
            )
            out = []
            for key, entries in found or []:
                if (group, consumer, key) not in self._unsure:
                    out += [self._message(key, entry_id, fields) for entry_id, fields in entries]
            for key in keys:
                if (group, consumer, key) in self._unsure:
                    # What was just read is among them: it is pending too.
                    out += self._delivered(group, consumer, key)
                    self._unsure.discard((group, consumer, key))
        except ResponseError as error:
            if "NOGROUP" not in str(error):
                raise
            for key in keys:  # Redis lost its data: start the groups again
                self._group(key, group, again=True)
            self._unsure -= readers
            return []
        return out

    def _delivered(self, group: str, consumer: str, key: str) -> list[Message]:
        """Every entry pending for this consumer: delivered to it and not acknowledged,
        whether or not the answer that carried it arrived. One whose data the stream no
        longer holds is acknowledged, since nothing can be done with it."""
        out, after = [], "0"
        while True:
            found = self.redis.xreadgroup(group, consumer, {key: after}, count=PAGE)
            entries = found[0][1] if found else []
            for entry_id, fields in entries:
                if fields:
                    out.append(self._message(key, entry_id, fields))
                else:
                    self.redis.xack(key, group, entry_id)
            if len(entries) < PAGE:
                break
            after = entries[-1][0]
        if out:
            log.info("%s: read %d pending entries again after a failed read", key, len(out))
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

    def entries_from(self, stream: str, first: str) -> list[Message]:
        key = self._name(stream)
        return [self._message(key, i, f) for i, f in self.redis.xrange(key, min=first)]

    def first(self, stream: str) -> Message | None:
        key = self._name(stream)
        found = self.redis.xrange(key, count=1)
        return self._message(key, *found[0]) if found else None

    def last(self, stream: str) -> Message | None:
        key = self._name(stream)
        found = self.redis.xrevrange(key, count=1)
        return self._message(key, *found[0]) if found else None

    @property
    def failures(self) -> int:
        """How many tries of a command have failed for want of a master: it moves
        whenever a connection was lost, as it is when the master changes."""
        return self.redis.failures

    # Keys

    def set_key(
        self, key: str, value: str, ttl_s: float | None = None, *, once: bool = False
    ) -> None:
        """`once`: tried once, not for up to a minute: for a key that is only shown,
        whose writer has better to do than wait for Redis."""
        px = max(1, int(ttl_s * 1000)) if ttl_s is not None else None
        self.redis.call("set", self.prefix + key, value, px=px, once=once)

    def get_key(self, key: str) -> str | None:
        return self.redis.get(self.prefix + key)

    def delete_key(self, key: str) -> None:
        self.redis.delete(self.prefix + key)

    def version(self) -> str:
        """The server's Redis version; Valkey gives the Redis version it matches."""
        return self.redis.info("server")["redis_version"]

    def systems(self) -> dict[str, str]:
        """The operating system of each server, by its host, as Redis says it. One that
        cannot be asked is left out."""
        found = {}
        for host, port in self.servers():
            try:
                with self.server(host, port) as client:
                    found[host] = client.info("server")["os"]
            except redis.RedisError:
                continue
        return found

    def run_id(self) -> str:
        """Redis's own id for this run of the server: it changes when Redis restarts."""
        return self.redis.info("server")["run_id"]

    def close(self) -> None:
        self.redis.close()
        for client in self.sentinel.sentinels if self.sentinel else ():
            client.close()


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
    """What the hub's Redis user may do: anything on the installation's keys, and read
    users' rules, to check that every server knows the workers' users. It may not make
    users: an administrator makes them, on every server (decision 39, amended)."""
    return [
        "on",
        "resetchannels",
        f"~{prefix}*",
        "+@all",
        "-@dangerous",
        "+info",
        "+acl|getuser",
    ]


def secret_hash(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def command_line(*words: str) -> str:
    """A command as `redis-cli` reads it, a word with spaces in double quotes."""
    return " ".join(f'"{w}"' if " " in w or not w else w for w in words)


def worker_acl(prefix: str, worker: str, password_hash: str, setinfo: bool) -> list[str]:
    """The commands that make (or remake) a worker's user, its password given by its
    sha256, and save it in the server's ACL file: for an administrator to run on every
    server, since `ACL SETUSER` is not replicated. `setinfo` for Redis 7.2 or newer."""
    user = worker_user(prefix, worker)
    rules = worker_rules(prefix, worker, setinfo)
    return [command_line("ACL", "SETUSER", user, *rules, f"#{password_hash}"), "ACL SAVE"]


def remove_acl(prefix: str, worker: str) -> list[str]:
    return [command_line("ACL", "DELUSER", worker_user(prefix, worker)), "ACL SAVE"]


def new_worker_password() -> str:
    return uuid.uuid4().hex + uuid.uuid4().hex


def all_know_setinfo(bus: RedisBus) -> bool:
    """Whether every server behind the bus that the hub can ask knows CLIENT SETINFO,
    so that one line serves them all; the master's version when none can be asked."""
    versions = []
    try:
        servers = bus.servers()
    except Exception:
        servers = []
    for host, port in servers:
        client = bus.server(host, port)
        try:
            versions.append(client.info("server")["redis_version"])
        except Exception:
            pass
        finally:
            client.close()
    return all(knows_setinfo(v) for v in versions or [bus.version()])


def prepare_worker(bus: RedisBus, worker: str, password_hash: str) -> list[str]:
    """Make the worker's consumer groups, which its user may not, and give the
    commands that make its user, with CLIENT SETINFO only if every server knows it."""
    for stream in ("jobs", "control"):
        bus._group(bus._name(f"{stream}:{worker}"), worker, again=True)
    return worker_acl(bus.prefix, worker, password_hash, all_know_setinfo(bus))


def missing_users(bus: RedisBus, workers: list[str]) -> dict[str, list[str] | str]:
    """For each server behind the bus (master and replicas), the workers whose users it
    does not know; or, for a server that could not be asked, why. A user missing on a
    replica matters only after a failover, when the worker can no longer log in."""
    names = {w: worker_user(bus.prefix, w) for w in workers}
    out: dict[str, list[str] | str] = {}
    try:
        servers = bus.servers()
    except Exception as error:
        return {bus.url: f"could not find the servers: {error}"}
    for host, port in servers:
        where = f"{host}:{port}"
        client = bus.server(host, port)
        try:
            out[where] = [w for w, user in names.items() if client.acl_getuser(user) is None]
        except Exception as error:
            out[where] = f"could not ask: {error}"
        finally:
            client.close()
    return out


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
    """What an administrator runs once on every Redis server rapd3 uses, in `redis-cli`
    as an admin user: the hub's user, with its own password, any senders' users, and the
    persistence rapd3 relies on."""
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
# Run this on every server: with Sentinel, on the master and on each replica, since
# users made with ACL SETUSER are not replicated. The same PASSWORD on every server.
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
# 3. Then start the hub with one of:
#      rapd3 start --redis redis://{user}@HOST:6379/0 --site {site}
#      rapd3 start --redis redis+sentinel://{user}@S1:26379,S2:26379,S3:26379/MASTER/0 --site {site}
#    (rediss:// or rediss+sentinel:// for TLS). Each worker's user is made the same
#    way, on every server, from the commands `rapd3 pool add-worker` prints.
"""


class WorkerUserNotPrepared(LookupError):
    """A worker joined, or was added, with no Redis password waiting for it."""
