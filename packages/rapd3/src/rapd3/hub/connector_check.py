"""`rapd3 connector check`: a stand-in for the hub that tries a connector out.

It serves the connector's interface (`connector_api.py`) from memory, needs no MongoDB,
and asks for changes as people would. What it looks for is what the hub relies on: that
records arrive in the form described, that a change asked twice is made once, that ids
given are kept or replaced for good, and that a refusal says why.
"""

import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

from rapd3.hub.connectors import Description
from rapd3.hub.models import PEOPLE
from rapd3.hub.people import fed_id
from rapd3.ids import new_id

QUIET_S = 2.0  # no record for this long: the first sending is over


class Failed(Exception):
    pass


class StandIn:
    """The hub as a connector sees it: what it said, and what it is asked."""

    def __init__(self):
        self.lock = threading.Condition()
        self.description: Description | None = None
        self.records: dict[tuple[str, str], dict] = {}
        self.faults: list[str] = []
        self.compared: set[str] = set()
        self.last = time.monotonic()
        self.waiting: dict[str, dict] = {}
        self.answers: dict[str, dict] = {}
        self.over = False

    def fault(self, text: str) -> None:
        if text not in self.faults:
            self.faults.append(text)

    def put(self, kind: str, source_id: str, values: dict) -> str:
        with self.lock:
            if self.description is None:
                self.fault("it sent records before its description")
            elif kind not in self.description.kinds:
                self.fault(f"it sent a {kind}, which it has not described")
            else:
                known = self.description.kinds[kind].fields
                if beyond := sorted(set(values) - set(known)):
                    self.fault(f"a {kind} has fields not described: {', '.join(beyond)}")
            links = PEOPLE[kind].fields_model.links
            ours = dict(values)
            for field, linked in links.items():
                got = ours.get(field)
                if isinstance(got, list):
                    ours[field] = [fed_id(linked, "check", str(i)) for i in got]
                elif got:
                    ours[field] = fed_id(linked, "check", str(got))
            PEOPLE[kind].fields_model.model_validate(ours)
            self.records[kind, source_id] = values
            self.last = time.monotonic()
            self.lock.notify_all()
        return fed_id(kind, "check", source_id)

    def answer(self, change_id: str, said: dict) -> dict:
        with self.lock:
            change = self.waiting.pop(change_id, None)
            if change is None:
                if change_id not in self.answers:
                    raise KeyError(change_id)
                return self.answers[change_id]
            self.answers[change_id] = said
            if said["accepted"] and change["action"] != "retire":
                source_id = said.get("source_id") or change["source_id"]
                values = said.get("values") or (
                    self.records.get((change["kind"], source_id), {}) | change["values"]
                )
                self.put(change["kind"], source_id, values)
            self.lock.notify_all()
            return said


def make_stand_in(stand: StandIn, token: str):
    """The app: the same addresses, models and answers as the hub's."""
    from fastapi import Depends, FastAPI, HTTPException, Request, Response
    from pydantic import ValidationError

    from rapd3.contract.result import first_error
    from rapd3.hub import connector_api as api

    def ours(request: Request) -> None:
        if request.headers.get("authorization") != f"Bearer {token}":
            raise HTTPException(401, "a connector's token is needed")

    app = FastAPI(dependencies=[Depends(ours)], openapi_url=None)
    base = "/api/v1/connector"

    @app.get(base)
    def about() -> dict:
        kinds = {k: c.fields_model.model_json_schema() for k, c in PEOPLE.items()}
        return {"name": "check", "interface": api.INTERFACE, "kinds": kinds}

    @app.put(f"{base}/description", status_code=204, response_class=Response)
    def describe(said: Description) -> Response:
        with stand.lock:
            stand.description = said
            stand.last = time.monotonic()
            stand.lock.notify_all()
        return Response(status_code=204)

    @app.put(f"{base}/records/{{kind}}/{{source_id}}")
    def put(kind: api.KINDS, source_id: str, record: api.HomeRecord) -> dict:
        try:
            return {"record_id": stand.put(kind, source_id, record.values)}
        except ValidationError as error:
            stand.fault(f"{kind} {source_id}: {first_error(error)}")
            raise HTTPException(422, f"{kind}: {first_error(error)}") from None

    @app.put(f"{base}/records/{{kind}}")
    def put_many(kind: api.KINDS, many: api.ManyRecords) -> dict:
        refused = {}
        for source_id, values in many.records.items():
            try:
                stand.put(kind, source_id, values)
            except ValidationError as error:
                refused[source_id] = first_error(error)
                stand.fault(f"{kind} {source_id}: {first_error(error)}")
        return {"refused": refused}

    @app.delete(f"{base}/records/{{kind}}/{{source_id}}", status_code=204)
    def remove(kind: api.KINDS, source_id: str) -> Response:
        with stand.lock:
            stand.records.pop((kind, source_id), None)
        return Response(status_code=204)

    @app.post(f"{base}/records/{{kind}}/compare")
    def compare(kind: api.KINDS, present: api.Present) -> dict:
        with stand.lock:
            here = {i for k, i in stand.records if k == kind}
            if here and not present.source_ids:
                raise HTTPException(409, f"no {kind} at all, and {len(here)} were sent")
            if unsent := sorted(set(present.source_ids) - here):
                stand.fault(f"its list of every {kind} names {unsent[0]}, which it never sent")
            stand.compared.add(kind)
            gone = here - set(present.source_ids)
            for source_id in gone:
                del stand.records[kind, source_id]
            stand.last = time.monotonic()
        return {"retired": sorted(fed_id(kind, "check", i) for i in gone)}

    @app.get(f"{base}/changes")
    def changes(wait: float = 0, limit: int = 100) -> dict:
        until = time.monotonic() + min(wait, 60)
        with stand.lock:
            while not (stand.waiting or stand.over) and (left := until - time.monotonic()) > 0:
                stand.lock.wait(left)
            return {"changes": list(stand.waiting.values())[:limit]}

    @app.post(f"{base}/changes/{{change_id}}/answer")
    def answer(change_id: str, said: api.Answer) -> dict:
        if not said.accepted and not (said.reason or "").strip():
            stand.fault("it refused a change without a reason")
            raise HTTPException(422, "a refusal needs its reason, in words")
        try:
            stand.answer(change_id, said.model_dump())
        except KeyError:
            raise HTTPException(404, f"no change {change_id}") from None
        except ValidationError as error:
            stand.fault(f"its answer's values: {first_error(error)}")
            raise HTTPException(422, first_error(error)) from None
        return {"change_id": change_id}

    return app


class Trial:
    """The steps, in order; `say(passed, what)` is told of each."""

    def __init__(self, stand: StandIn, patience: float, say: Callable[[bool | None, str], None]):
        self.stand, self.patience, self.say = stand, patience, say

    def until(self, ready: Callable[[], bool], what: str) -> None:
        end = time.monotonic() + self.patience
        with self.stand.lock:
            while not ready():
                left = end - time.monotonic()
                if left <= 0:
                    raise Failed(f"{what}: nothing after {self.patience:g} s")
                self.stand.lock.wait(min(left, 0.5))

    def ask(self, action: str, kind: str, source_id: str, values: dict, was=None) -> dict:
        change = {
            "change_id": new_id(),
            "kind": kind,
            "action": action,
            "source_id": source_id,
            "values": values,
            "was": was or {},
            "by": {"kind": "person", "id": "check", "name": "rapd3 connector check"},
            "at": "2026-01-01T00:00:00.000+00:00",
        }
        with self.stand.lock:
            self.stand.waiting[change["change_id"]] = change
            self.stand.lock.notify_all()
        self.until(lambda: change["change_id"] in self.stand.answers, f"to {action} a {kind}")
        return self.stand.answers[change["change_id"]]

    def run(self) -> None:
        stand = self.stand
        self.until(lambda: stand.description is not None, "its description")
        kinds = stand.description.kinds
        self.say(True, f"described itself: home to {', '.join(kinds)}")
        self.until(
            lambda: bool(stand.records) and time.monotonic() - stand.last > QUIET_S,
            "its records",
        )
        self.say(True, f"sent {len(stand.records)} records")
        self.links()
        if missing := [k for k in kinds if any(r == k for r, _ in stand.records)]:
            missing = [k for k in missing if k not in stand.compared]
            self.say(not missing, f"listed every record of a kind {self._but(missing)}")
        groups = [i for k, i in stand.records if k == "group"]
        project = None
        if "project" in kinds and groups:
            project = self.makes("project", {"group_id": groups[0]}, "project_name")
        if "sample" in kinds and groups:
            given = {"group_id": groups[0]} | ({"project_id": project} if project else {})
            self.makes("sample", given, "sample_name")
        if not any(kinds[k].make for k in ("project", "sample") if k in kinds):
            self.say(None, "takes no new projects or samples, so none were asked for")

    def _but(self, missing: list[str]) -> str:
        return f"but not {', '.join(missing)}" if missing else "at the start"

    def links(self) -> None:
        loose = []
        for (kind, source_id), values in self.stand.records.items():
            for field, linked in PEOPLE[kind].fields_model.links.items():
                got = values.get(field)
                for one in got if isinstance(got, list) else [got] if got else []:
                    known = linked in self.stand.description.kinds
                    if known and (linked, one) not in self.stand.records:
                        loose.append(f"{kind} {source_id}: no {linked} {one}")
        if loose:
            self.say(None, f"{len(loose)} links name records it did not send, as {loose[0]}")
        else:
            self.say(True, "every link names a record it sent")

    def makes(self, kind: str, given: dict, named: str) -> str | None:
        """Make one, ask again, change it, spoil it, and retire it. Returns its id."""
        home, records = self.stand.description.kinds[kind], self.stand.records
        if not home.make:
            return None
        given = {f: v for f, v in given.items() if f in home.fields}
        name = f"rapd3_{secrets.token_hex(3)}"
        extra = {"puck_name": f"CHECK_{secrets.token_hex(2).upper()}", "puck_pos": "1"}
        if kind == "sample":
            given |= {f: v for f, v in extra.items() if f in home.fields}
        promised = new_id()
        asked = given | {named: name}
        first = self.ask("make", kind, promised, asked)
        if not first["accepted"]:
            self.say(False, f"would not make a {kind}: {first['reason']}")
            return None
        source_id = first.get("source_id") or promised
        kept = "with the id given" if source_id == promised else "with an id of its own"
        self.say(True, f"made a {kind} {kept}")
        count = sum(k == kind for k, _ in records)
        again = self.ask("make", kind, promised, asked)
        same = again["accepted"] and (again.get("source_id") or promised) == source_id
        same = same and sum(k == kind for k, _ in records) == count
        self.say(same, f"asked again, as after a lost answer, it made no second {kind}")
        if home.fields[named].change:
            now = f"{name}_b"
            changed = self.ask("change", kind, source_id, {named: now}, {named: name})
            good = changed["accepted"] and records[kind, source_id].get(named) == now
            why = "" if changed["accepted"] else f": {changed['reason']}"
            self.say(good, f"changed the {kind}'s name{why}")
            others = {f: v for f, v in given.items() if f != "roles"}
            left = all(records[kind, source_id].get(f) == v for f, v in others.items())
            self.say(left, f"left the rest of the {kind} as it was")
        gone = self.ask("change", kind, new_id(), {named: "nothing"}, {named: "none"})
        self.say(not gone["accepted"], f"refused to change a {kind} that is not there")
        if home.retire:
            retired = self.ask("retire", kind, source_id, {})
            why = "" if retired["accepted"] else f": {retired['reason']}"
            self.say(retired["accepted"], f"retired the {kind}{why}")
        return source_id


def run(listen: str, token_file: Path, patience: float) -> int:
    import uvicorn

    from rapd3.hub.connector_command import write_token

    host, _, port = listen.rpartition(":")
    token = secrets.token_urlsafe(32)
    write_token(token_file, token)
    stand = StandIn()
    config = uvicorn.Config(
        make_stand_in(stand, token),
        host=host or "127.0.0.1",
        port=int(port),
        log_level="warning",
        timeout_graceful_shutdown=1,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    failures = 0

    def say(passed: bool | None, what: str) -> None:
        nonlocal failures
        failures += passed is False
        print(f"{ {True: 'ok   ', False: 'WRONG', None: 'note '}[passed] } {what}", flush=True)

    print(f"start the connector on a TEST COPY: hub http://{listen}, token in {token_file}")
    try:
        Trial(stand, patience, say).run()
    except Failed as why:
        say(False, str(why))
    except KeyboardInterrupt:
        return 130
    finally:
        with stand.lock:  # let go of a connector waiting for changes
            stand.over = True
            stand.lock.notify_all()
        server.should_exit = True
        thread.join(5)
    for fault in stand.faults:
        say(False, fault)
    print("nothing wrong" if not failures else f"{failures} things wrong")
    return 1 if failures else 0
