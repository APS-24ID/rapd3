"""The connector's settings, a TOML file of its own.

NE-CAT's real one lives in the private configuration repository (ADR 0012);
`examples/connector.toml` shows every setting with placeholders. What is secret is in
files of mode 600 that the settings name.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from rapd3_necat.sender.config import ConfigError, _secret


@dataclass(frozen=True)
class Service:
    """Something reached over HTTP, with what it knows the connector by."""

    url: str
    secret_file: Path
    ca: str | None = None  # the authority of its certificate, if not a public one

    def secret(self) -> str:
        return _secret(self.secret_file)


@dataclass(frozen=True)
class ConnectorConfig:
    rapd3: Service
    authenticator: Service | None  # without it nothing can be changed from rapd3
    database_url_file: Path  # the whole mongodb:// address, as it holds the password
    database: str
    compare_every_h: float = 24.0

    def database_url(self) -> str:
        return _secret(self.database_url_file)


def _service(table: dict, name: str, secret: str) -> Service:
    unknown = set(table) - {"url", secret, "ca"}
    if unknown:
        raise ConfigError(f"[{name}] has unknown keys {sorted(unknown)}")
    if not str(table["url"]).startswith(("http://", "https://")):
        raise ConfigError(f"[{name}] url is not an http address")
    ca = table.get("ca")
    return Service(
        url=table["url"].rstrip("/"),
        secret_file=Path(os.path.expanduser(table[secret])),
        ca=os.path.expanduser(ca) if ca else None,
    )


def load(path: Path) -> ConnectorConfig:
    with open(path, "rb") as f:
        site = tomllib.load(f)
    try:
        return parse(site)
    except KeyError as e:
        raise ConfigError(f"{path}: missing setting {e}") from None


def parse(site: dict) -> ConnectorConfig:
    if unknown := set(site) - {"rapd3", "authenticator", "database"}:
        raise ConfigError(f"unknown sections {sorted(unknown)}")
    database = site["database"]
    if unknown := set(database) - {"url_file", "name", "compare_every_h"}:
        raise ConfigError(f"[database] has unknown keys {sorted(unknown)}")
    return ConnectorConfig(
        rapd3=_service(site["rapd3"], "rapd3", "token_file"),
        authenticator=(
            _service(site["authenticator"], "authenticator", "key_file")
            if "authenticator" in site
            else None
        ),
        database_url_file=Path(os.path.expanduser(database["url_file"])),
        database=database["name"],
        compare_every_h=float(database.get("compare_every_h", 24)),
    )
