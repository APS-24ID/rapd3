"""An example connector: its home system is a folder of files.

    python folder_connector.py FOLDER --hub http://127.0.0.1:8730 --token-file TOKEN

A record is a JSON file of its fields, `FOLDER/<kind>/<id>.json`, such as
`FOLDER/project/6b2bed07c23580ac221d35bb.json`. The files are the originals: what is
changed in them is sent to rapd3, and what people change in rapd3 is written to them.

It needs only Python, and none of rapd3's code, to show what a connector does. To write
one for your own system, replace `Home`. The interface is described in rapd3's
`docs/connector.md`; `rapd3 connector check` tries one out.
"""

import argparse
import contextlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# Parents before what names them, though rapd3 takes them in any order
KINDS = ("user", "group", "membership", "session", "project", "sample")
NAME = {"required": True, "pattern": "[A-Za-z0-9_-]+", "said": "letters, digits, _ and - only"}
LINK = {"required": True, "change": False}
DESCRIPTION = {
    "said": "Example home",
    "kinds": {
        "user": {
            "make": True,
            "retire": True,
            "fields": {"user_name": {"required": True}, "email": {}, "staff": {}, "status": {}},
        },
        "group": {
            "make": True,
            "retire": True,
            "fields": {
                "group_name": {"required": True},
                "short_name": {},
                "institution": {},
                "inst_short": {},
                "status": {},
            },
        },
        "membership": {
            "make": True,
            "retire": True,
            "fields": {"user_id": LINK, "group_id": LINK, "roles": {}},
        },
        "session": {  # read only: none may be made here or changed
            "fields": {
                field: {"change": False}
                for field in ("group_id", "session_number", "beamline", "start_time", "end_time")
            },
        },
        "project": {
            "make": True,
            "fields": {
                "group_id": LINK,
                "project_name": {"required": True, "most": 40},
                "spacegroup": {},
                "unit_cell": {},
                "collection_type": {},
                "collection_strategy": {},
                "collection_energy": {},
                "protein_seq": {},
                "pdbs": {},
            },
        },
        "sample": {
            "make": True,
            "retire": True,
            "fields": {
                "group_id": LINK,
                "project_id": {},
                "sample_name": NAME | {"most": 40},
                "puck_name": {},
                "puck_pos": {},
                "current": {},
                "experiment_mode": {},
                "conditions": {},
                "comments": {},
                "session_ids": {},
            },
        },
    },
}


class Refused(Exception):
    """The home will not do it, and why, in words for the person who asked."""


class Home:
    """The system behind the connector. This one is a folder."""

    def __init__(self, folder: Path):
        self.folder = folder
        for kind in KINDS:
            (folder / kind).mkdir(parents=True, exist_ok=True)

    def _file(self, kind: str, source_id: str) -> Path:
        # An id may hold characters a file name may not
        return self.folder / kind / (urllib.parse.quote(source_id, safe=":") + ".json")

    def ids(self, kind: str) -> list[str]:
        return [urllib.parse.unquote(f.stem) for f in sorted((self.folder / kind).glob("*.json"))]

    def read(self, kind: str, source_id: str) -> dict | None:
        try:
            return json.loads(self._file(kind, source_id).read_text())
        except FileNotFoundError:
            return None

    def write(self, kind: str, source_id: str, values: dict) -> None:
        file = self._file(kind, source_id)
        part = file.with_suffix(".part")
        part.write_text(json.dumps(values, indent=2, ensure_ascii=False) + "\n")
        part.replace(file)  # so that no one reads half a file

    def carry_out(self, change: dict) -> tuple[str, dict | None]:
        """Do what was asked. Returns the record's id and its fields as they now are;
        raises `Refused`. It may be asked twice, if an answer was lost."""
        kind, action, source_id = change["kind"], change["action"], change["source_id"]
        here = self.read(kind, source_id)
        if action == "fetch":
            if here is None:
                raise Refused(f"no {kind} {source_id}")
            return source_id, here
        if action == "retire":
            self._file(kind, source_id).unlink(missing_ok=True)
            return source_id, None
        if action == "change" and here is None:
            raise Refused(f"this {kind} is no longer in the example home")
        # A membership is known by its group and user, so that a person is in a group once
        if kind == "membership" and action == "make":
            source_id = f"{change['values']['group_id']}:{change['values']['user_id']}"
        values = (here or {}) | change["values"]
        if action == "restore":  # its file went when it was retired
            if kind != "membership":
                raise Refused(f"a retired {kind} cannot be brought back in the example home")
            group_id, _, user_id = source_id.partition(":")
            values |= {"group_id": group_id, "user_id": user_id}
        self._check(kind, source_id, values)
        self.write(kind, source_id, values)
        return source_id, values

    def _check(self, kind: str, source_id: str, values: dict) -> None:
        """This home's own rule: a group's projects have different names, and so do its
        current samples."""
        named = {"project": "project_name", "sample": "sample_name"}.get(kind)
        if named is None or values.get("current") is False:
            return
        for other_id in self.ids(kind):
            other = self.read(kind, other_id)
            if other_id == source_id or not other or other.get("current") is False:
                continue
            if all(other.get(f) == values.get(f) for f in ("group_id", named)):
                raise Refused(f"the group has another {kind} named {values[named]}")


class Hub:
    """rapd3, as a connector reaches it."""

    def __init__(self, address: str, token: str):
        self.base = address.rstrip("/") + "/api/v1/connector"
        self.token = token

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 60):
        request = urllib.request.Request(self.base + path, method=method)
        request.add_header("Authorization", f"Bearer {self.token}")
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, data, timeout=timeout) as answer:
            text = answer.read()
        return json.loads(text) if text else None


class FolderConnector:
    def __init__(self, home: Home, hub: Hub):
        self.home, self.hub = home, hub
        self.sent: dict[tuple[str, str], dict] = {}
        self.compared: set[str] = set()

    def start(self) -> None:
        self.hub.call("PUT", "/description", DESCRIPTION)
        self.sent, self.compared = {}, set()
        self.send_records()

    def send_records(self) -> None:
        """Send what is new or changed; then the list of all, at the start and when a kind
        lost one, so that rapd3 retires what went while no one was looking."""
        for kind in KINDS:
            present = self.home.ids(kind)
            first = kind not in self.compared
            for source_id in present:
                values = self.home.read(kind, source_id)
                if values is not None and self.sent.get((kind, source_id)) != values:
                    self._send(kind, source_id, values)
            gone = [i for k, i in self.sent if k == kind and i not in present]
            if present and (gone or first):
                self.hub.call("POST", f"/records/{kind}/compare", {"source_ids": present})
                self.compared.add(kind)
            for source_id in gone:
                self.hub.call("DELETE", self._path(kind, source_id))
                del self.sent[kind, source_id]

    def carry_changes(self, wait: float) -> int:
        """Carry out what people asked for in rapd3, in order, answering each."""
        given = self.hub.call("GET", f"/changes?wait={wait}", timeout=wait + 60)["changes"]
        for change in given:
            try:
                source_id, values = self.home.carry_out(change)
            except Refused as why:
                answer = {"accepted": False, "reason": str(why)}
            else:
                answer = {"accepted": True, "source_id": source_id, "values": values}
                self.sent.pop((change["kind"], source_id), None)
                if values is not None:
                    self.sent[change["kind"], source_id] = values
            self.hub.call("POST", f"/changes/{change['change_id']}/answer", answer)
        return len(given)

    def _path(self, kind: str, source_id: str) -> str:
        return f"/records/{kind}/{urllib.parse.quote(source_id, safe='')}"

    def _send(self, kind: str, source_id: str, values: dict) -> None:
        try:
            self.hub.call("PUT", self._path(kind, source_id), {"values": values})
        except urllib.error.HTTPError as error:
            if error.code not in (409, 422):
                raise
            # One bad record must not keep the others from arriving
            print(f"{kind} {source_id}: not taken: {error.read().decode()}", file=sys.stderr)
        self.sent[kind, source_id] = values

    def run(self, stopped=lambda: False, wait: float = 5) -> None:
        """Until told to stop. When rapd3 is away, try again: it keeps what waits."""
        started = False
        while not stopped():
            try:
                if not started:
                    self.start()
                    started = True
                self.carry_changes(wait)
                self.send_records()
            except urllib.error.HTTPError as error:
                if error.code in (401, 403):
                    raise SystemExit("rapd3 does not know this token") from None
                print(f"rapd3 said {error.code}: {error.read().decode()}", file=sys.stderr)
                started = False
                time.sleep(2)
            except OSError as error:
                print(f"rapd3 cannot be reached: {error}", file=sys.stderr)
                started = False
                time.sleep(2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--hub", required=True, help="such as http://127.0.0.1:8730")
    parser.add_argument("--token-file", type=Path, required=True)
    args = parser.parse_args()
    hub = Hub(args.hub, args.token_file.read_text().strip())
    with contextlib.suppress(KeyboardInterrupt):
        FolderConnector(Home(args.folder), hub).run()


if __name__ == "__main__":
    main()
