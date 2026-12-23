"""The copier's site file (TOML). NE-CAT's real one is in the private configuration
repository (ADR 0012); `examples/copier.toml` shows every setting with placeholders."""

from __future__ import annotations

import socket
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from rapd3_necat.sender.config import ConfigError, Rapd3Target, _path, _secret

QUESTIONS = ("reduce", "fit-ligand")  # what is copied unless the site file says


@dataclass(frozen=True)
class Storage:
    """A storage location rapd3 names, and how a session is laid out in it."""

    name: str
    root: Path
    # The folder of raw data in a session, by its place under the root: one pattern for
    # each folder on the way, the last being the data folder itself.
    data: tuple[str, ...]
    results: str  # the folder beside it for results, which must already be there


@dataclass(frozen=True)
class CopierConfig:
    enabled: bool
    state: Path  # the folder of the copier's own state, on a local disk
    hub_url: str
    rapd3: Rapd3Target
    storages: dict[str, Storage]
    questions: frozenset[str] = frozenset(QUESTIONS)
    under: tuple[str, ...] = ("rapd",)  # folders between a run's and its results'
    hub_ca: Path | None = None
    token_file: Path | None = None
    group: str = "rapd3-copier"
    consumer: str = field(default_factory=socket.gethostname)
    give_up_days: float = 30.0

    def token(self) -> str | None:
        """The hub's token, refusing a file others can read."""
        return _secret(self.token_file)


def load(path: Path) -> CopierConfig:
    with open(path, "rb") as f:
        site = tomllib.load(f)
    try:
        return parse(site)
    except KeyError as e:
        raise ConfigError(f"{path}: missing setting {e}") from None


def _table(site: dict, name: str, known: set[str]) -> dict:
    table = site[name]
    if unknown := set(table) - known:
        raise ConfigError(f"[{name}] has unknown keys {sorted(unknown)}")
    return table


def _folders(text: str, what: str) -> tuple[str, ...]:
    parts = tuple(str(text).split("/"))
    if any(p in ("", ".", "..") for p in parts):
        raise ConfigError(f"{what} {text!r} is not a plain relative path")
    return parts


def _storage(table: dict) -> Storage:
    if unknown := set(table) - {"name", "root", "data", "results"}:
        raise ConfigError(f"[[storage]] has unknown keys {sorted(unknown)}")
    root = _path(table["root"])
    if not root.is_absolute() or root == Path("/"):
        raise ConfigError(f"[[storage]] root {str(root)!r} must be an absolute path, and not /")
    results = _folders(table["results"], "[[storage]] results")
    if len(results) != 1:
        raise ConfigError("[[storage]] results must be one folder's name")
    data = _folders(table["data"], "[[storage]] data")
    return Storage(name=table["name"], root=root, data=data, results=results[0])


def parse(site: dict) -> CopierConfig:
    if unknown := set(site) - {"copier", "hub", "rapd3", "storage"}:
        raise ConfigError(f"unknown tables {sorted(unknown)}")
    copier = _table(
        site,
        "copier",
        {"enabled", "state", "questions", "under", "group", "consumer", "give_up_days"},
    )
    hub = _table(site, "hub", {"url", "ca", "token_file"})
    paths = {"password_file", "sentinel_password_file", "ca", "cert", "key"}
    redis = _table(site, "rapd3", {"url", "site", "username"} | paths)
    enabled = copier.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("[copier] enabled must be true or false")
    storages = [_storage(s) for s in site["storage"]]
    if len({s.name for s in storages}) != len(storages):
        raise ConfigError("two [[storage]] tables have the same name")
    target = Rapd3Target(
        url=redis["url"],
        site=redis["site"],
        username=redis.get("username"),
        **{k: _path(redis[k]) for k in paths if redis.get(k)},
    )
    try:
        from rapd3.bus.address import parse as parse_address

        parse_address(target.url)
    except ValueError as e:
        raise ConfigError(f"[rapd3] url: {e}") from None
    return CopierConfig(
        enabled=enabled,
        state=_path(copier["state"]),
        questions=frozenset(copier.get("questions", QUESTIONS)),
        under=_folders(copier.get("under", "rapd"), "[copier] under"),
        group=copier.get("group", "rapd3-copier"),
        consumer=copier.get("consumer") or socket.gethostname(),
        give_up_days=float(copier.get("give_up_days", 30)),
        hub_url=hub["url"],
        hub_ca=_path(hub["ca"]) if hub.get("ca") else None,
        token_file=_path(hub["token_file"]) if hub.get("token_file") else None,
        rapd3=target,
        storages={s.name: s for s in storages},
    )
