"""Talking to a hub over HTTP: what `rapd3 process` and the worker use."""

import base64
import json
from collections.abc import Iterator
from pathlib import Path

import httpx

API = "/api/v1"


def _ssl_context(ca):
    import ssl

    return ssl.create_default_context(cafile=str(ca))


class HubError(Exception):
    """The hub refused a request; the message is the hub's own."""


class HubClient:
    def __init__(
        self,
        url: str,
        *,
        token: str | None = None,
        timeout_s: float = 30.0,
        ca: str | Path | None = None,
    ):
        """`ca`: the certificate authority to check an `https://` hub against, if
        not one the system trusts."""
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.url = url.rstrip("/")
        verify = _ssl_context(ca) if ca else True
        # Paths below, and the file addresses the hub gives (`jobs/.../files/...`),
        # are relative to the API's root.
        self.http = httpx.Client(
            base_url=self.url + API, headers=headers, timeout=timeout_s, verify=verify
        )

    def _call(self, method: str, path: str, **kw) -> dict | list | None:
        response = self.http.request(method, path, **kw)
        if response.is_error:
            try:
                detail = response.json().get("detail")
            except (ValueError, AttributeError):
                detail = response.text
            raise HubError(f"{response.status_code}: {detail}")
        return response.json() if response.content else None

    def health(self) -> dict:
        return self._call("GET", "/health")

    def add_dataset(self, **dataset) -> dict:
        return self._call("POST", "/datasets", json=dataset)

    def queue_job(self, **job) -> dict:
        return self._call("POST", "/jobs", json=job)

    def job(self, job_id: str) -> dict:
        return self._call("GET", f"/jobs/{job_id}")

    def cancel(self, job_id: str, reason: str, by: str = "local") -> dict:
        return self._call("POST", f"/jobs/{job_id}/cancel", json={"reason": reason, "by": by})

    def result(self, result_id: str) -> dict:
        return self._call("GET", f"/results/{result_id}")

    def join(self, token: str) -> dict:
        """Join with a one-time token: the worker's name, HTTP token and message layer."""
        return self._call("POST", "/join", json={"token": token})

    def join_token(self, name: str) -> dict:
        return self._call("POST", f"/pool/workers/{name}/join")

    def remove_worker(self, name: str) -> dict:
        return self._call("DELETE", f"/pool/workers/{name}")

    def workers(self) -> list[dict]:
        return self._call("GET", "/pool/workers")

    def add_worker(self, name: str) -> dict:
        return self._call("POST", f"/pool/workers/{name}")

    def connectors(self) -> list[dict]:
        return self._call("GET", "/connectors")

    def add_connector(self, name: str) -> dict:
        """With its token, which is given only here."""
        return self._call("POST", f"/connectors/{name}")

    def remove_connector(self, name: str) -> None:
        self._call("DELETE", f"/connectors/{name}")

    def upload(self, url: str, path: Path) -> dict:
        """Send one file to where a result's `{"kind": "hub", "url": ...}` names it."""
        with open(path, "rb") as f:
            return self._call("PUT", f"/{url}", content=f, timeout=600)

    def fetch(self, url: str, dest: Path) -> Path:
        """Fetch a file the hub serves, such as a job's input (`fetch` in its offer)."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.http.stream("GET", f"/{url}", timeout=600) as r:
            if r.is_error:
                raise HubError(f"{r.status_code}: {r.read().decode()}")
            with open(dest, "wb") as out:
                for chunk in r.iter_bytes():
                    out.write(chunk)
        return dest

    def add_project_file(
        self,
        project_id: str,
        path: Path,
        *,
        name: str | None = None,
        kind: str = "other",
        goes_with: str | None = None,
    ) -> dict:
        params = {"kind": kind} | ({"goes_with": goes_with} if goes_with else {})
        with open(path, "rb") as f:
            return self._call(
                "PUT",
                f"/projects/{project_id}/files/{name or path.name}",
                params=params,
                content=f,
                timeout=600,
            )

    def project_files(self, project_id: str) -> list[dict]:
        return self._call("GET", f"/projects/{project_id}/files")

    def read_sheet(self, group_id: str, content: bytes) -> dict:
        """The draft in a sample sheet."""
        return self._call("POST", f"/groups/{group_id}/sample-sheet/read", content=content)

    def check_samples(self, group_id: str, draft: dict) -> dict:
        """What saving a draft of projects and samples would change."""
        return self._call("POST", f"/groups/{group_id}/sample-sheet/check", json=draft)

    def save_samples(
        self,
        group_id: str,
        draft: dict,
        fingerprint: str,
        *,
        name: str,
        content: bytes,
        leave_out: bool = False,
    ) -> dict:
        """Save what was checked, keeping the sheet it was read from."""
        file = {"name": name, "content": base64.b64encode(content).decode()}
        body = {"draft": draft, "fingerprint": fingerprint, "leave_out": leave_out, "file": file}
        return self._call("POST", f"/groups/{group_id}/sample-sheet/save", json=body)

    def download_sheet(
        self, group_id: str, *, blank: bool = False, pucks: list[str] | None = None
    ) -> bytes:
        """A group's projects and pucks as a sheet, or a blank one."""
        params = {"blank": blank, "puck": pucks or []}
        path = f"/groups/{group_id}/sample-sheet/download"
        response = self.http.request("GET", path, params=params)
        if response.is_error:
            raise HubError(f"{response.status_code}: {response.text}")
        return response.content

    def datasets(self, **filters) -> dict:
        """A page of datasets, newest first: `{"datasets": [...], "next": ...}`."""
        return self._call("GET", "/datasets", params={k: v for k, v in filters.items() if v})

    def dataset_processing(self, dataset_id: str) -> dict:
        return self._call("GET", f"/datasets/{dataset_id}/processing")

    def jobs(self, **filters) -> list[dict]:
        return self._call("GET", "/jobs", params={k: v for k, v in filters.items() if v})

    def events(
        self, *, after: int = 0, job_id: str | None = None, dataset_id: str | None = None
    ) -> Iterator[dict]:
        """Events as they are recorded, from after `after`, until the caller stops."""
        params = {
            k: v for k, v in (("after", after), ("job_id", job_id), ("dataset_id", dataset_id)) if v
        }
        with self.http.stream("GET", "/events/stream", params=params, timeout=None) as r:
            if r.is_error:
                raise HubError(f"{r.status_code}: {r.read().decode()}")
            data: list[str] = []
            for line in r.iter_lines():
                if line.startswith("data:"):
                    data.append(line[5:].strip())
                elif line == "" and data:
                    yield json.loads("\n".join(data))
                    data = []

    def close(self) -> None:
        self.http.close()
