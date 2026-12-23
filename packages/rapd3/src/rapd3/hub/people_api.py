"""The HTTP interface to groups, sessions, projects and samples.

Every kind has the same addresses: list, make, read, change, retire, restore, and
its history. Users and memberships have none yet: a hub without sign-in answers
anyone who reaches it, and people's names and emails are not for anyone.
"""

import inspect

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, create_model

from rapd3.hub.models import PEOPLE, Change, PeopleRecord
from rapd3.hub.people import Given

# kind: its address, and what its list may be filtered by: the name asked for, and the field
SERVED = {
    "group": ("groups", {}),
    "session": ("sessions", {"group_id": "group_id", "beamline": "beamline"}),
    "project": ("projects", {"group_id": "group_id"}),
    "sample": (
        "samples",
        {"group_id": "group_id", "project_id": "project_id", "session_id": "session_ids"},
    ),
}


class Kept(BaseModel):
    """What every record carries besides its own fields."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    source: str | None = Field(description="the feed it came from; none if made in rapd3")
    fed: list[str] = Field(description="the fields its feed keeps, which rapd3 cannot edit")
    retired: str | None = Field(description="when it was retired; none if in use")
    created: str
    updated: str


class ChangeOut(BaseModel):
    """One change to a record, with each field's value before and after."""

    at: str
    by: dict = Field(description="who or what made it: a person or a feed")
    action: str = Field(description="created, changed, retired or restored")
    changes: dict[str, list] = Field(description="field: [before, after]")


def record_dict(record: PeopleRecord) -> dict:
    return {
        f"{record.kind}_id": record.id,
        **record.values,
        "source": record.source,
        "fed": record.fed,
        "retired": record.retired,
        "created": record.created,
        "updated": record.updated,
    }


def change_dict(change: Change) -> dict:
    return {"at": change.at, "by": change.by, "action": change.action, "changes": change.changes}


def _by(request: Request) -> dict:
    """Who is asking: whoever signed in, or this machine when sign-in is off."""
    person = getattr(request.state, "person", None)
    if person is None:
        return {"kind": "person", "id": "local"}
    return {"kind": "person", "id": person["sub"], "name": person["name"]}


def only(request: Request) -> frozenset[str] | None:
    """The groups whoever asks is limited to (`access.py`); None for no limit."""
    viewer = getattr(request.state, "viewer", None)
    return viewer.only if viewer else None


def add_records(api: APIRouter, hub, found) -> None:
    """Each kind's addresses. `found` calls the hub, giving its refusals as HTTP errors."""
    for kind, (address, filters) in SERVED.items():
        _add_kind(api, hub, found, kind, address, filters)


def _add_kind(api: APIRouter, hub, found, kind: str, address: str, filters: dict) -> None:
    fields = PEOPLE[kind].fields_model
    name = kind.capitalize()
    New = create_model(f"New{name}", __base__=fields)
    # Every field may be left out of a change, or given as null
    Edit = create_model(
        f"{name}Edit",
        __base__=Given,
        **{k: (f.rebuild_annotation() | None, None) for k, f in fields.model_fields.items()},
    )
    Out = create_model(
        f"{name}Out",
        __base__=(Kept, fields),
        __doc__=fields.__doc__,
        **{f"{kind}_id": (str, ...)},
    )
    Page = create_model(
        f"{name}Page",
        **{
            address: (list[Out], ...),
            "next": (str | None, Field(description="the `before` that gives the next page")),
        },
    )
    one = f"/{address}/{{record_id}}"

    def read_all(
        request: Request,
        include_retired: bool = False,
        before: str | None = None,
        limit: int = Query(100, ge=1, le=500),
        **asked: str | None,
    ) -> dict:
        page = found(
            hub.records.find,
            kind,
            include_retired=include_retired,
            before=before,
            limit=limit,
            groups=only(request),
            **{filters[k]: v for k, v in asked.items()},
        )
        return {
            address: [record_dict(r) for r in page],
            "next": page[-1].id if len(page) == limit else None,
        }

    # Its filters are named one by one, so that only they are taken and described
    own = inspect.signature(read_all)
    given = [p for p in own.parameters.values() if p.kind is not p.VAR_KEYWORD]
    named = [
        inspect.Parameter(k, inspect.Parameter.KEYWORD_ONLY, default=None, annotation=str | None)
        for k in filters
    ]
    read_all.__signature__ = own.replace(parameters=given + named)

    def make(new: New, request: Request) -> dict:
        theirs = only(request)
        if theirs is not None and new.group_id not in theirs:
            raise HTTPException(403, "you do not have access to this group")
        return record_dict(
            found(hub.records.create, kind, new.model_dump(exclude_unset=True), by=_by(request))
        )

    def read(record_id: str) -> dict:
        return record_dict(found(hub.records.get, kind, record_id))

    def edit(record_id: str, changes: Edit, request: Request) -> dict:
        asked = changes.model_dump(exclude_unset=True)
        return record_dict(found(hub.records.edit, kind, record_id, asked, by=_by(request)))

    def retire(record_id: str, request: Request) -> dict:
        return record_dict(found(hub.records.retire, kind, record_id, by=_by(request)))

    def restore(record_id: str, request: Request) -> dict:
        return record_dict(found(hub.records.restore, kind, record_id, by=_by(request)))

    def history(record_id: str) -> list[dict]:
        return [change_dict(c) for c in found(hub.records.history, kind, record_id)]

    def add(method: str, path: str, call, what: str, **kw) -> None:
        api.add_api_route(
            path, call, methods=[method], name=f"{call.__name__}_{kind}", description=what, **kw
        )

    add("GET", f"/{address}", read_all, f"{name}s, newest first.", response_model=Page)
    add("POST", f"/{address}", make, f"Make a {kind}.", response_model=Out, status_code=201)
    add("GET", one, read, f"One {kind}.", response_model=Out)
    add(
        "PATCH",
        one,
        edit,
        "Change the fields given; one given as null goes back to its default. The "
        "fields its feed keeps (`fed`) are refused (409).",
        response_model=Out,
    )
    add("POST", f"{one}/retire", retire, "Offer it for no new work.", response_model=Out)
    add("POST", f"{one}/restore", restore, "Bring it back into use.", response_model=Out)
    add(
        "GET",
        f"{one}/history",
        history,
        "Every change to it, oldest first.",
        response_model=list[ChangeOut],
    )
