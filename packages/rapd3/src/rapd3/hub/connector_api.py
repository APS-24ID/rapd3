"""The HTTP interface to connectors (`connectors.py`, ADR 0021).

Three parts. Under `/connector`, what a connector uses, with the token it was given as
`Authorization: Bearer`: this is published, so that a site can write its own in any
language (`docs/connector.md`). Under `/connectors`, the staff's: which there are.
Under `/change-requests`, what became of the changes people asked for.
"""

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from rapd3.hub.connectors import Description
from rapd3.hub.models import PEOPLE, ChangeRequest, Connector

INTERFACE = 1  # goes up when a connector written before would no longer work
LOOK_EVERY_S = 0.5
KINDS = Literal["user", "group", "membership", "session", "project", "sample"]


class RequestOut(BaseModel):
    """A change asked of the system a record lives in, and what it said."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    change_id: str
    system: str = Field(description="the connector it was asked of")
    record: str = Field(description="the record's kind")
    record_id: str
    group_id: str | None
    action: Literal["make", "change", "retire", "restore", "fetch"]
    name: str | None = Field(description="what the record is called")
    fields: list[str] = Field(description="the fields asked for")
    by: dict
    at: str
    state: Literal["waiting", "accepted", "refused", "withdrawn"]
    reason: str | None = Field(description="why it was refused")
    answered: str | None


class ConnectorOut(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    name: str
    said: str = Field(description="the system's name, for people")
    added: str
    heard: str | None = Field(description="when it last asked for changes")
    kinds: list[str] = Field(description="the kinds of record it is home to")
    waiting: int = Field(description="how many changes wait for it")


class NewConnector(ConnectorOut):
    token: str = Field(description="shown only here")


class About(BaseModel):
    name: str
    interface: int = Field(description="this interface's version")
    kinds: dict[str, dict] = Field(description="kind: a JSON Schema of its fields")


class HomeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict = Field(description="the fields the home keeps, links by the home's own ids")


class Taken(BaseModel):
    record_id: str = Field(description="its id in rapd3")


class ManyRecords(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: dict[str, dict] = Field(
        max_length=1000, description="source id: the fields the home keeps"
    )


class ManyTaken(BaseModel):
    refused: dict[str, str] = Field(description="source id: why it was not taken")


class Present(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_ids: list[str] = Field(description="every record of the kind the home has now")


class Compared(BaseModel):
    retired: list[str] = Field(description="the ids, in rapd3, of those no longer there")


class Handed(BaseModel):
    """A change for the connector to carry out, and then to answer."""

    change_id: str
    kind: str
    action: Literal["make", "change", "retire", "restore", "fetch"] = Field(
        description="fetch: a record rapd3 lacks and a dataset names"
    )
    source_id: str = Field(description="the home's id; for a record to be made, the one to use")
    values: dict = Field(description="the fields to set; links by the home's own ids")
    was: dict = Field(description="of a change: the fields as rapd3 had them when it was asked")
    by: dict = Field(description="who asked: `id` is their user id")
    at: str


class Changes(BaseModel):
    changes: list[Handed] = Field(description="in the order they were asked for")


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepted: bool
    reason: str | None = Field(None, description="of a refusal: why, in words for the person")
    source_id: str | None = Field(None, description="the home's own id, if not the one given")
    values: dict | None = Field(
        None, description="the record as the home now has it; if left out, as was asked"
    )


def request_dict(r: ChangeRequest) -> dict:
    return {
        "change_id": r.id,
        "system": r.connector,
        "record": r.record,
        "record_id": r.record_id,
        "group_id": r.group_id,
        "action": r.action,
        "name": r.name,
        "fields": sorted(r.values),
        "by": {k: v for k, v in r.by.items() if k in ("kind", "id", "name")},
        "at": r.at,
        "state": r.state,
        "reason": r.reason,
        "answered": r.answered,
    }


def connector_dict(c: Connector, waiting: int) -> dict:
    return {
        "name": c.name,
        "said": c.description.get("said") or c.name,
        "added": c.added,
        "heard": c.heard,
        "kinds": sorted(c.description.get("kinds", {})),
        "waiting": waiting,
    }


def add_connectors(api: APIRouter, hub, found) -> None:
    def ours(request: Request) -> str:
        """The connector whose token this is."""
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        known = hub.connectors.by_token(token) if scheme.lower() == "bearer" and token else None
        if known is None:
            raise HTTPException(
                401, "a connector's token is needed", headers={"WWW-Authenticate": "Bearer"}
            )
        return known.name

    Ours = Annotated[str, Depends(ours)]

    @api.get("/connector", response_model=About)
    def about(name: Ours) -> dict:
        """Which connector this token is, and the fields of each kind of record."""
        kinds = {k: c.fields_model.model_json_schema() for k, c in PEOPLE.items()}
        return {"name": name, "interface": INTERFACE, "kinds": kinds}

    @api.put("/connector/description", status_code=204, response_class=Response)
    def describe(said: Description, name: Ours) -> Response:
        """What the system behind it keeps, and what may be asked of it. Sent at every
        start, before anything else."""
        found(hub.connectors.describe, name, said)
        return Response(status_code=204)

    @api.put("/connector/records/{kind}/{source_id}", response_model=Taken)
    def put_record(kind: KINDS, source_id: str, record: HomeRecord, name: Ours) -> dict:
        """A record as it now is in the home. The same again changes nothing."""
        return {"record_id": found(hub.records.feed, name, kind, source_id, record.values).id}

    @api.put("/connector/records/{kind}", response_model=ManyTaken)
    def put_records(kind: KINDS, many: ManyRecords, name: Ours) -> dict:
        """Many records of a kind at once, as at a start. Each stands by itself: one that
        is refused keeps none of the others from being taken."""
        refused = {}
        for source_id, values in many.records.items():
            try:
                found(hub.records.feed, name, kind, source_id, values)
            except HTTPException as error:
                refused[source_id] = str(error.detail)
        return {"refused": refused}

    @api.delete("/connector/records/{kind}/{source_id}", status_code=204, response_class=Response)
    def remove_record(kind: KINDS, source_id: str, name: Ours) -> Response:
        """The home no longer has it: rapd3 retires its copy."""
        found(hub.records.feed_removed, name, kind, source_id)
        return Response(status_code=204)

    @api.post("/connector/records/{kind}/compare", response_model=Compared)
    def compare(kind: KINDS, present: Present, name: Ours) -> dict:
        """After every record of a kind has been sent: the full list, so that rapd3
        retires what is no longer there. An empty list is refused (409) if rapd3 has any,
        as a failed read."""
        return {"retired": found(hub.records.feed_compared, name, kind, present.source_ids)}

    @api.get("/connector/changes", response_model=Changes)
    async def changes(
        request: Request,
        name: Ours,
        wait: float = Query(0, ge=0, le=60, description="seconds to wait for one"),
        limit: int = Query(100, ge=1, le=500),
    ) -> dict:
        """What people asked to be changed, oldest first. Each is given again until it
        is answered, so carrying one out must be safe to repeat."""
        await run_in_threadpool(hub.connectors.heard, name)
        until = asyncio.get_running_loop().time() + wait
        while True:
            waiting = await run_in_threadpool(hub.connectors.changes, name, limit)
            left = until - asyncio.get_running_loop().time()
            if waiting or left <= 0 or await request.is_disconnected():
                return {"changes": waiting}
            await asyncio.sleep(min(LOOK_EVERY_S, left))

    @api.post("/connector/changes/{change_id}/answer", response_model=RequestOut)
    def answer(change_id: str, said: Answer, name: Ours) -> dict:
        """The home did it, or would not and why. The same answer again changes nothing;
        another one is refused (409)."""
        return request_dict(
            found(
                hub.connectors.answer,
                name,
                change_id,
                accepted=said.accepted,
                reason=said.reason,
                source_id=said.source_id,
                values=said.values,
            )
        )

    # The staff's

    @api.get("/connectors", response_model=list[ConnectorOut])
    def list_connectors() -> list[dict]:
        """The systems records come from, when each last asked for changes, and what
        waits for it."""
        return [connector_dict(c, n) for c, n in hub.connectors.all()]

    @api.post("/connectors/{name}", response_model=NewConnector, status_code=201)
    def add_connector(name: str) -> dict:
        """Add a connector, or give the one of this name a new token."""
        token = found(hub.connectors.add, name)
        connector, waiting = next(c for c in hub.connectors.all() if c[0].name == name)
        return connector_dict(connector, waiting) | {"token": token}

    @api.delete("/connectors/{name}", status_code=204, response_class=Response)
    def remove_connector(name: str) -> Response:
        """Its token stops working and what waits for it is refused; its records stay."""
        found(hub.connectors.remove, name)
        return Response(status_code=204)

    # For whoever asked

    @api.get("/change-requests", response_model=list[RequestOut])
    def list_requests(
        request: Request,
        group_id: str | None = None,
        record_id: str | None = None,
        answered: bool = Query(False, description="with those accepted, withdrawn or dismissed"),
        limit: int = Query(200, ge=1, le=500),
    ) -> list[dict]:
        """Changes asked of other systems, newest first: those still waiting, and those
        refused until someone dismisses them."""
        viewer = getattr(request.state, "viewer", None)
        asked = found(
            hub.connectors.requests,
            groups=viewer.only if viewer else None,
            group_id=group_id,
            record_id=record_id,
            open_only=not answered,
            limit=limit,
        )
        return [request_dict(r) for r in asked]

    @api.post("/change-requests/{change_id}/withdraw", response_model=RequestOut)
    def withdraw(change_id: str) -> dict:
        """Ask for it no more. If the system had already done it, it stays done."""
        return request_dict(found(hub.connectors.withdraw, change_id))

    @api.post("/change-requests/{change_id}/dismiss", response_model=RequestOut)
    def dismiss(change_id: str) -> dict:
        """A refusal that has been read: it is no longer listed."""
        return request_dict(found(hub.connectors.dismiss, change_id))
