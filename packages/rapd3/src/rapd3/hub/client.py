"""Talking to a hub over HTTP: what `rapd3 process` and the worker use."""

import json
from collections.abc import Iterator
from pathlib import Path

import httpx


class HubError(Exception):
    """The hub refused a request; the message is the hub's own."""


class HubClient:
    def __init__(self, url: str, *, token: str | None = None, timeout_s: float = 30.0):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.url = url.rstrip("/")
        self.http = httpx.Client(base_url=self.url, headers=headers, timeout=timeout_s)

    def _call(self, method: str, path: str, **kw) -> dict | list:
        response = self.http.request(method, path, **kw)
        if response.is_error:
            try:
                detail = response.json().get("detail")
            except (ValueError, AttributeError):
                detail = response.text
            raise HubError(f"{response.status_code}: {detail}")
        return response.json()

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

    def add_worker(self, name: str) -> dict:
        return self._call("POST", f"/pool/workers/{name}")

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
