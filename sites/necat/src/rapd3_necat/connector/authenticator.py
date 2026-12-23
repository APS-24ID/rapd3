"""The Authenticator, asked for changes through its HTTP interface."""

from __future__ import annotations

import httpx


class Refused(Exception):
    """It will not be done, and why, for the person who asked."""


class Away(Exception):
    """The Authenticator cannot be asked now; what is waiting goes on waiting."""


class Authenticator:
    def __init__(self, url: str, key: str, ca: str | None = None, http: httpx.Client | None = None):
        self.http = http or httpx.Client(
            base_url=url, headers={"x-api-key": key}, timeout=30, verify=ca or True
        )

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        """The record it answers with. It says no with `status: error`, as HTTP 200."""
        try:
            response = self.http.request(method, path, json=body)
        except httpx.HTTPError as error:
            raise Away(f"{type(error).__name__}: {error}") from error
        if response.status_code in (401, 403):
            raise Away("it does not accept the connector's key")
        if response.status_code in (408, 429, 502, 503, 504):
            raise Away(f"it answered {response.status_code}")
        try:
            said = response.json()
        except ValueError:
            said = {}
        if response.is_error:
            # Waiting would not help: asked again, it would fail again
            raise Refused(f"The Authenticator failed on this ({response.status_code})")
        if not isinstance(said, dict) or said.get("status") != "success":
            error = said.get("error") if isinstance(said, dict) else None
            message = (error or {}).get("message") if isinstance(error, dict) else error
            raise Refused(str(message or "The Authenticator refused it without a reason"))
        return said.get("data") or {}

    def has_admins(self) -> bool:
        """Whether this Authenticator knows group admins: an older one has no such address."""
        try:
            response = self.http.put("/groups/x/admins/x")
        except httpx.HTTPError as error:
            raise Away(f"{type(error).__name__}: {error}") from error
        return response.status_code != 404
