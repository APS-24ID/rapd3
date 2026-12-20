"""Where a Redis is: one server, or the Sentinels in front of a master and its replicas.

- `redis://[USER@]HOST[:PORT][/DB]`, `rediss://` for TLS: one server.
- `redis+sentinel://[USER@]HOST[:PORT][,HOST[:PORT]...]/MASTER[/DB]`, and
  `rediss+sentinel://` for TLS to the Sentinels and the servers alike: the Sentinels
  (port 26379 unless given) and the name they know the master by. A client asks them
  for the master, and asks again after a failover.

Options, as a query (`?sentinel_user=watch&sentinel_tls=no`):

- `sentinel_user=NAME`: the Sentinels' own user, if they ask for one.
- `sentinel_tls=yes|no`: whether the Sentinels are reached over TLS; by default, as
  the servers are (`rediss` for both). So Sentinels on TLS in front of servers
  without it, or the other way round, are a setting.
- `check_hostname=yes|no`: whether a server's certificate must name the host it was
  reached at (default yes). Sentinels give the master by its IP address unless they
  announce hostnames, so a certificate naming only hostnames needs this off, or the
  Sentinels set to announce hostnames; the certificate is still checked against the
  certificate authority.

The user in the address is the Redis user; passwords never go in an address.
"""

from dataclasses import dataclass, replace
from urllib.parse import parse_qs, quote, unquote, urlencode

SCHEMES = {
    "redis": (False, False),
    "rediss": (True, False),
    "redis+sentinel": (False, True),
    "rediss+sentinel": (True, True),
}
SENTINEL_PORT = 26379
REDIS_PORT = 6379


@dataclass(frozen=True)
class Address:
    hosts: tuple[tuple[str, int], ...]
    tls: bool = False
    master: str | None = None  # the name the Sentinels know the master by; None for one server
    db: int = 0
    username: str | None = None
    sentinel_user: str | None = None
    sentinel_tls: bool | None = None  # None: as the servers
    check_hostname: bool = True

    @property
    def sentinel(self) -> bool:
        return self.master is not None

    @property
    def tls_to_sentinels(self) -> bool:
        return self.tls if self.sentinel_tls is None else self.sentinel_tls

    def options(self) -> dict[str, str]:
        out = {}
        if self.sentinel_user:
            out["sentinel_user"] = self.sentinel_user
        if self.sentinel_tls is not None:
            out["sentinel_tls"] = "yes" if self.sentinel_tls else "no"
        if not self.check_hostname:
            out["check_hostname"] = "no"
        return out

    def url(self, *, user: bool = True) -> str:
        """The address as text; without its user, for telling others."""
        scheme = ("rediss" if self.tls else "redis") + ("+sentinel" if self.sentinel else "")
        who = f"{quote(self.username, safe='')}@" if user and self.username else ""
        hosts = ",".join(f"[{h}]:{p}" if ":" in h else f"{h}:{p}" for h, p in self.hosts)
        path = f"/{self.master}/{self.db}" if self.sentinel else f"/{self.db}"
        query = f"?{urlencode(self.options())}" if self.options() else ""
        return f"{scheme}://{who}{hosts}{path}{query}"

    def without_user(self) -> "Address":
        return replace(self, username=None)


def _yes(name: str, text: str) -> bool:
    if text.lower() in ("yes", "true", "1", "on"):
        return True
    if text.lower() in ("no", "false", "0", "off"):
        return False
    raise ValueError(f"{name}={text!r}: give yes or no")


def _host(text: str, default_port: int) -> tuple[str, int]:
    if text.startswith("["):  # [IPv6]:PORT
        host, _, rest = text[1:].partition("]")
        port = rest.removeprefix(":")
    else:
        host, _, port = text.partition(":")
    if not host or (port and not port.isdigit()):
        raise ValueError(f"{text!r} is not HOST or HOST:PORT")
    return host, int(port) if port else default_port


def parse(url: str) -> Address:
    scheme, sep, rest = url.partition("://")
    if not sep or scheme not in SCHEMES:
        raise ValueError(
            f"{url!r}: a Redis address starts redis://, rediss://, redis+sentinel:// "
            "or rediss+sentinel://"
        )
    tls, sentinel = SCHEMES[scheme]
    rest, _, query = rest.partition("?")
    netloc, _, path = rest.partition("/")
    username = None
    if "@" in netloc:
        who, _, netloc = netloc.rpartition("@")
        if ":" in who:
            raise ValueError("a Redis address names the user, never the password")
        username = unquote(who) or None
    port = SENTINEL_PORT if sentinel else REDIS_PORT
    hosts = tuple(_host(h, port) for h in netloc.split(",") if h)
    if not hosts:
        raise ValueError(f"{url!r} names no host")
    parts = [p for p in path.split("/") if p]
    master = None
    if sentinel:
        if not parts:
            raise ValueError(f"{url!r}: give the master's name after the Sentinels, /MASTER")
        master, parts = parts[0], parts[1:]
    elif len(hosts) > 1:
        raise ValueError(f"{url!r}: several hosts are Sentinels: use redis+sentinel://")
    if len(parts) > 1 or (parts and not parts[0].isdigit()):
        raise ValueError(f"{url!r}: the path ends with the database number")
    options = {k: v[-1] for k, v in parse_qs(query).items()}
    unknown = set(options) - {"sentinel_user", "sentinel_tls", "check_hostname"}
    if unknown:
        raise ValueError(f"{url!r}: unknown options {sorted(unknown)}")
    if "sentinel_tls" in options and not sentinel:
        raise ValueError(f"{url!r}: sentinel_tls is for an address of Sentinels")
    return Address(
        hosts=hosts,
        tls=tls,
        master=master,
        db=int(parts[0]) if parts else 0,
        username=username,
        sentinel_user=options.get("sentinel_user"),
        sentinel_tls=_yes("sentinel_tls", options["sentinel_tls"])
        if "sentinel_tls" in options
        else None,
        check_hostname=_yes("check_hostname", options.get("check_hostname", "yes")),
    )
