"""What the copier reads from the hub, over HTTP."""

from __future__ import annotations

from collections.abc import Iterator

import httpx

from rapd3.hub.client import HubClient
from rapd3_necat.copier.folders import NotYet

SEQ_HEADER = "Rapd3-Event-Seq"  # on every read: the newest event when it was answered
EVENTS = 1000  # events asked for at a time
# Answers that would be the same whatever was asked: the hub, or the way to it.
_HUB_WIDE = {401, 502, 503, 504}


class HubAway(Exception):
    """The hub cannot be reached, or will not answer the copier at all."""


class Hub:
    def __init__(self, client: HubClient):
        self.http = client.http

    def _check(self, response: httpx.Response) -> None:
        if response.is_success:
            return
        said = f"the hub answered {response.status_code} to {response.request.url.path}"
        raise (HubAway if response.status_code in _HUB_WIDE else NotYet)(said)

    def _get(self, path: str, **params) -> httpx.Response:
        try:
            response = self.http.get(path, params=params)
        except httpx.TransportError as error:
            raise HubAway(f"the hub: {type(error).__name__}: {error}") from error
        self._check(response)
        return response

    def head(self) -> int:
        """The newest event's number, 0 if there is none."""
        return int(self._get("/health").headers[SEQ_HEADER])

    def events(self, after: int) -> list[dict]:
        return self._get("/events", after=after, limit=EVENTS).json()

    def result(self, result_id: str) -> dict:
        return self._get(f"/results/{result_id}").json()

    def dataset(self, dataset_id: str) -> dict:
        return self._get(f"/datasets/{dataset_id}").json()

    def file(self, result_id: str, name: str) -> Iterator[bytes]:
        try:
            with self.http.stream("GET", f"/results/{result_id}/files/{name}") as response:
                self._check(response)
                yield from response.iter_bytes(1 << 20)
        except httpx.TransportError as error:
            raise HubAway(f"the hub: {type(error).__name__}: {error}") from error
