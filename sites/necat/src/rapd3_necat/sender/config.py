"""The sender's part of the site file.

The site file is TOML. NE-CAT's real one lives in the private configuration
repository (ADR 0012); `examples/sender.toml` shows every setting with placeholders.
"""

from __future__ import annotations

import os
import socket
import stat
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

STATES = ("anticipated", "withdrawn", "started", "progress", "complete", "aborted")
KINDS = ("snapshot", "run")

# Where each value of a would-be signal is found in a beamline entry.
FIELD_KEYS = (
    "state",
    "kind",
    "master_file",
    "modified",
    "record_id",
    "run_number",
    "puck",
    "sample_position",
    "session_id",
    "sample_id",
    "mount_seq",
    "crystal",
    "group_name",
    "expected_frames",
    "frames_written",
    "expected_start",
    "reason",
    "series_unique_id",
    "point",
    "wedge_start",
    "wedge_width",
    "wedge_offset",
    "exposure",
    "transmission",
)


class ConfigError(ValueError):
    """The site file is missing a setting or has a wrong one."""


@dataclass(frozen=True)
class StreamConfig:
    name: str
    beamline: str = ""  # whose stream it is; the site file's default if not given
    kind: str | None = None  # every entry is this kind
    state: str | None = None  # every entry is this state


@dataclass(frozen=True)
class SeriesConfig:
    """Actions whose record holds several detector series, one per point (ADR 0017).

    Each series is its own dataset, known by its series id under `system`. Until
    the beamline names each series' master file, the sender finds it with `search`:
    a glob made from the record's values, whose files are opened for the series id.
    """

    actions: frozenset[str] = frozenset()
    system: str = "detector"
    search: str | None = None
    search_for_s: float = 120.0


@dataclass(frozen=True)
class FilesConfig:
    """The statuses of the entry that says what became of a series' files.

    The beamline writes one for each series some time after its scan ends, naming its
    master file. A collection's `complete` is held for it, for up to `wait_s`; after
    that, or if the beamline gives the files up as late, it is sent as it would be
    without one. With no `ready` status nothing is held.
    """

    ready: str | None = None
    timeout: str | None = None
    error: str | None = None
    wait_s: float = 180.0

    def outcome(self, status: object) -> str | None:
        """`ready`, `timeout` or `error`, or None for any other status."""
        names = {self.ready: "ready", self.timeout: "timeout", self.error: "error"}
        return None if status is None else names.get(str(status))


# What an entry says of a picture, by the name it has there unless the site file gives
# another in [pictures.fields]. What [fields] names (the record, session, sample, mount,
# point and series) is found as in any other entry.
PICTURE_KEYS = (
    "image_file",
    "taken_at",
    "action",
    "omega",
    "kappa",
    "phi",
    "zoom",
    "um_per_px_x",
    "um_per_px_y",
    "beam_x_px",
    "beam_y_px",
    "sample_x_um",
    "sample_y_um",
    "sample_z_um",
    "dark",
)


@dataclass(frozen=True)
class PicturesConfig:
    """The status of the entry that says a picture of the crystal is written (ADR 0024).
    With none, no picture is sent. One that cannot be read is tried `tries` times in all,
    `every_s` apart."""

    ready: str | None = None
    tries: int = 5
    every_s: float = 30.0
    fields: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Rapd3Target:
    """rapd3's Redis, where the sender adds its signals (decision 39): one server, or
    Sentinels and the master's name, `redis+sentinel://S1,S2,S3/MASTER/0`."""

    url: str
    site: str
    username: str | None = None
    password_file: Path | None = None
    ca: Path | None = None
    sentinel_password_file: Path | None = None  # if the Sentinels ask for a password
    cert: Path | None = None  # its own certificate, for a Redis asking clients for one
    key: Path | None = None  # its key, if not in cert

    def password(self) -> str | None:
        return _secret(self.password_file)

    def sentinel_password(self) -> str | None:
        return _secret(self.sentinel_password_file)


@dataclass(frozen=True)
class SenderConfig:
    beamline: str | None  # the default for streams that name none
    redis_url: str | None  # one Redis server; or sentinels and a service, not both
    streams: tuple[StreamConfig, ...]
    log_directory: Path
    storage_name: str
    storage_root: Path | None = None
    stat_files: bool = False
    redis_username: str | None = None
    password_file: Path | None = None
    sentinels: tuple[tuple[str, int], ...] = ()  # Sentinel's (host, port) for each
    service: str | None = None  # the name the sentinels know the master by
    sentinel_username: str | None = None
    sentinel_password_file: Path | None = None
    group: str = "rapd3-sender"
    consumer: str = field(default_factory=socket.gethostname)
    start: str = "new"
    block_ms: int = 5000
    count: int = 100
    payload: str | None = None
    master_file_template: str | None = None
    record_system: str = "controls"
    fields: dict[str, str] = field(default_factory=dict)
    states: dict[str, str] = field(default_factory=dict)
    kinds: dict[str, str] = field(default_factory=dict)
    series: SeriesConfig = field(default_factory=SeriesConfig)
    files: FilesConfig = field(default_factory=FilesConfig)
    pictures: PicturesConfig = field(default_factory=PicturesConfig)
    rapd3: Rapd3Target | None = None  # where signals go; without it the sender only logs

    def password(self) -> str | None:
        """Read the Redis password, refusing a file others can read."""
        return _secret(self.password_file)

    def sentinel_password(self) -> str | None:
        """Read the sentinels' password, if they need one."""
        return _secret(self.sentinel_password_file)


def _secret(path: Path | None) -> str | None:
    if path is None:
        return None
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ConfigError(f"{path} can be read by others; run chmod 600 on it")
    return path.read_text().strip()


def _address(text: str) -> tuple[str, int]:
    host, sep, port = str(text).rpartition(":")
    if not sep or not host or not port.isdigit():
        raise ConfigError(f"sentinel {text!r} is not host:port")
    return host, int(port)


def _path(value: str) -> Path:
    return Path(os.path.expanduser(value))


def _mapping(table: dict, name: str, allowed: tuple[str, ...]) -> dict[str, str]:
    out = {}
    for key, value in table.get(name, {}).items():
        if value not in allowed:
            raise ConfigError(f"[{name}] {key!r} maps to {value!r}, not one of {allowed}")
        out[str(key)] = value
    return out


def _series(table: dict, fields_table: dict) -> SeriesConfig:
    actions = table.get("actions", [])
    if not isinstance(actions, list) or not all(isinstance(a, str) for a in actions):
        raise ConfigError("[series] actions must be a list of action names")
    unknown = set(table) - {"actions", "system", "search", "search_for_s"}
    if unknown:
        raise ConfigError(f"[series] has unknown keys {sorted(unknown)}")
    if actions and "series_unique_id" not in fields_table:
        raise ConfigError(
            "[series] actions need [fields] series_unique_id, to tell the series apart"
        )
    return SeriesConfig(
        actions=frozenset(actions),
        system=str(table.get("system", "detector")),
        search=table.get("search"),
        search_for_s=float(table.get("search_for_s", 120)),
    )


def _files(table: dict, fields_table: dict) -> FilesConfig:
    unknown = set(table) - {"ready", "timeout", "error", "wait_s"}
    if unknown:
        raise ConfigError(f"[files] has unknown keys {sorted(unknown)}")
    if not table:
        return FilesConfig()
    if not table.get("ready"):
        raise ConfigError("[files] needs ready, the status that names a series' master file")
    missing = {"state", "series_unique_id", "master_file"} - set(fields_table)
    if missing:
        raise ConfigError(f"[files] needs [fields] {', '.join(sorted(missing))}")
    names = [table[k] for k in ("ready", "timeout", "error") if table.get(k)]
    if len(set(names)) != len(names):
        raise ConfigError("[files] ready, timeout and error must be different statuses")
    return FilesConfig(
        ready=table["ready"],
        timeout=table.get("timeout"),
        error=table.get("error"),
        wait_s=float(table.get("wait_s", 180)),
    )


def _pictures(table: dict, fields_table: dict, files: FilesConfig, root: object) -> PicturesConfig:
    unknown = set(table) - {"ready", "tries", "every_s", "fields"}
    if unknown:
        raise ConfigError(f"[pictures] has unknown keys {sorted(unknown)}")
    if not table:
        return PicturesConfig()
    if not table.get("ready"):
        raise ConfigError("[pictures] needs ready, the status that names a picture's file")
    if files.outcome(table["ready"]):
        raise ConfigError("[pictures] ready is a status [files] uses")
    if not root:
        raise ConfigError("[pictures] needs [storage] root: only files under it are read")
    missing = {"state", "record_id"} - set(fields_table)
    if missing:
        raise ConfigError(f"[pictures] needs [fields] {', '.join(sorted(missing))}")
    names = table.get("fields", {})
    if unknown := set(names) - set(PICTURE_KEYS):
        raise ConfigError(f"[pictures.fields] has unknown keys {sorted(unknown)}")
    return PicturesConfig(
        ready=str(table["ready"]),
        tries=max(1, int(table.get("tries", 5))),
        every_s=float(table.get("every_s", 30)),
        fields={k: str(v) for k, v in names.items()},
    )


def load(path: Path) -> SenderConfig:
    """Read the sender's settings from a site file."""
    with open(path, "rb") as f:
        site = tomllib.load(f)
    try:
        return parse(site)
    except KeyError as e:
        raise ConfigError(f"{path}: missing setting {e}") from None


def parse(site: dict) -> SenderConfig:
    redis = site["redis"]
    reader = site.get("reader", {})
    storage = site["storage"]
    fields_table = dict(site.get("fields", {}))

    default_beamline = site.get("beamline")
    streams = []
    for entry in site["streams"]:
        beamline = entry.get("beamline", default_beamline)
        if not beamline:
            raise ConfigError(f"stream {entry['name']}: no beamline, and no default beamline")
        stream = StreamConfig(entry["name"], beamline, entry.get("kind"), entry.get("state"))
        if stream.kind is not None and stream.kind not in KINDS:
            raise ConfigError(f"stream {stream.name}: kind {stream.kind!r} not one of {KINDS}")
        if stream.state is not None and stream.state not in STATES:
            raise ConfigError(f"stream {stream.name}: state {stream.state!r} not one of {STATES}")
        streams.append(stream)
    if not streams:
        raise ConfigError("no [[streams]] to follow")

    payload = fields_table.pop("payload", None)
    master_file_template = fields_table.pop("master_file_template", None)
    record_system = fields_table.pop("record_system", "controls")
    unknown = set(fields_table) - set(FIELD_KEYS)
    if unknown:
        raise ConfigError(f"[fields] has unknown keys {sorted(unknown)}; known: {FIELD_KEYS}")

    start = reader.get("start", "new")
    if start not in ("new", "all"):
        raise ConfigError(f"[reader] start is {start!r}, not 'new' or 'all'")

    sentinels = tuple(_address(a) for a in redis.get("sentinels", []))
    url = redis.get("url")
    if bool(url) == bool(sentinels):
        raise ConfigError("[redis] needs either url, or sentinels and service, not both")
    if sentinels and not redis.get("service"):
        raise ConfigError("[redis] sentinels need the service the master is known by")

    password_file = redis.get("password_file")
    sentinel_password_file = redis.get("sentinel_password_file")
    root = storage.get("root")
    target = None
    if "rapd3" in site:
        table = site["rapd3"]
        target = Rapd3Target(
            url=table["url"],
            site=table["site"],
            username=table.get("username"),
            password_file=_path(table["password_file"]) if table.get("password_file") else None,
            ca=_path(table["ca"]) if table.get("ca") else None,
            cert=_path(table["cert"]) if table.get("cert") else None,
            key=_path(table["key"]) if table.get("key") else None,
            sentinel_password_file=(
                _path(table["sentinel_password_file"])
                if table.get("sentinel_password_file")
                else None
            ),
        )
        try:
            from rapd3.bus.address import parse as parse_address

            parse_address(target.url)
        except ValueError as e:
            raise ConfigError(f"[rapd3] url: {e}") from None
    series = _series(site.get("series", {}), fields_table)
    files = _files(site.get("files", {}), fields_table)
    return SenderConfig(
        series=series,
        files=files,
        pictures=_pictures(site.get("pictures", {}), fields_table, files, root),
        rapd3=target,
        beamline=default_beamline,
        redis_url=url,
        redis_username=redis.get("username"),
        password_file=_path(password_file) if password_file else None,
        sentinels=sentinels,
        service=redis.get("service"),
        sentinel_username=redis.get("sentinel_username"),
        sentinel_password_file=_path(sentinel_password_file) if sentinel_password_file else None,
        streams=tuple(streams),
        group=reader.get("group", "rapd3-sender"),
        consumer=reader.get("consumer") or socket.gethostname(),
        start=start,
        block_ms=int(reader.get("block_ms", 5000)),
        count=int(reader.get("count", 100)),
        log_directory=_path(site["log"]["directory"]),
        storage_name=storage["name"],
        storage_root=_path(root) if root else None,
        stat_files=bool(storage.get("stat_files", False)),
        payload=payload,
        master_file_template=master_file_template,
        record_system=record_system,
        fields={k: str(v) for k, v in fields_table.items()},
        states=_mapping(site, "states", (*STATES, "none")),
        kinds=_mapping(site, "kinds", KINDS),
    )
