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
    "crystal",
    "group_name",
    "expected_frames",
    "frames_written",
    "expected_start",
    "reason",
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
class SenderConfig:
    beamline: str | None  # the default for streams that name none
    redis_url: str
    streams: tuple[StreamConfig, ...]
    log_directory: Path
    storage_name: str
    storage_root: Path | None = None
    stat_files: bool = False
    redis_username: str | None = None
    password_file: Path | None = None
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

    def password(self) -> str | None:
        """Read the Redis password, refusing a file others can read."""
        if self.password_file is None:
            return None
        mode = self.password_file.stat().st_mode
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise ConfigError(f"{self.password_file} can be read by others; run chmod 600 on it")
        return self.password_file.read_text().strip()


def _path(value: str) -> Path:
    return Path(os.path.expanduser(value))


def _mapping(table: dict, name: str, allowed: tuple[str, ...]) -> dict[str, str]:
    out = {}
    for key, value in table.get(name, {}).items():
        if value not in allowed:
            raise ConfigError(f"[{name}] {key!r} maps to {value!r}, not one of {allowed}")
        out[str(key)] = value
    return out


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

    password_file = redis.get("password_file")
    root = storage.get("root")
    return SenderConfig(
        beamline=default_beamline,
        redis_url=redis["url"],
        redis_username=redis.get("username"),
        password_file=_path(password_file) if password_file else None,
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
        states=_mapping(site, "states", STATES),
        kinds=_mapping(site, "kinds", KINDS),
    )
