"""The HTTP interface to users, groups, sessions, projects and samples, and to a
group's members.

Every kind has the same addresses: list, make, read, change, retire, restore, and
its history. Memberships are reached through their group (`/groups/{id}/members`), by
the user's id; a user's groups are at `/users/{id}/groups`.

What says who people are is refused unless the hub knows who asks: a hub without
sign-in answers anyone who reaches it, and names and emails are not for anyone.

Where a record lives in another system, a change is asked of it (`connectors.py`): the
answer is then 202, with the change that waits.
"""

import inspect

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, create_model

from rapd3.hub.connector_api import RequestOut, request_dict
from rapd3.hub.models import PEOPLE, Change, ChangeRequest, PeopleRecord
from rapd3.hub.people import Given
from rapd3.hub.records import SOUGHT

# kind: its address, and what its list may be filtered by: the name asked for, and the field
SERVED = {
    "user": ("users", {}),
    "group": ("groups", {}),
    "session": ("sessions", {"group_id": "group_id", "beamline": "beamline"}),
    "project": ("projects", {"group_id": "group_id"}),
    "sample": (
        "samples",
        {"group_id": "group_id", "project_id": "project_id", "session_id": "session_ids"},
    ),
}
ASKED = {202: {"model": RequestOut, "description": "Asked of the system it lives in; waiting"}}
Roles = PEOPLE["membership"].fields_model.model_fields["roles"].annotation


class MemberOut(BaseModel):
    """Someone in a group."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    user_id: str
    user_name: str
    email: str | None = Field(description="for the group's admins, staff and themselves")
    status: str | None = Field(description="such as ACTIVE or PROBATION; as their email")
    roles: Roles


class NewMember(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str | None = Field(None, max_length=200)
    user_id: str | None = Field(None, description="instead of an email, for staff")
    user_name: str | None = Field(
        None, max_length=200, description="for someone rapd3 does not know: makes them a user"
    )
    roles: Roles = Field(["member"], min_length=1)


class NewRoles(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roles: Roles = Field(min_length=1)


class Added(BaseModel):
    waiting: list[RequestOut] = Field(description="what was asked of another system; none if done")


class MembershipsOf(BaseModel):
    """One of a user's groups."""

    group_id: str
    group_name: str
    roles: Roles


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


def _viewer(request: Request):
    return getattr(request.state, "viewer", None)


def _known(request: Request) -> None:
    """Refuse one the hub cannot tell from anyone else."""
    if _viewer(request) is None and getattr(request.state, "person", None) is None:
        raise HTTPException(403, "people are shown only where rapd3 knows who asks: sign in")


def answered(done: PeopleRecord | ChangeRequest):
    """A record as it now is, or the change asked of the system it lives in."""
    if isinstance(done, ChangeRequest):
        return JSONResponse(request_dict(done), status_code=202)
    return record_dict(done)


def add_records(api: APIRouter, hub, found, access) -> None:
    """Each kind's addresses. `found` calls the hub, giving its refusals as HTTP errors."""
    for kind, (address, filters) in SERVED.items():
        _add_kind(api, hub, found, access, kind, address, filters)
    _add_members(api, hub, found)


def _add_members(api: APIRouter, hub, found) -> None:
    base = "/groups/{group_id}/members"

    @api.get(base, response_model=list[MemberOut])
    def list_members(group_id: str, request: Request) -> list[dict]:
        """Who is in a group, and as what."""
        _known(request)
        return found(hub.members.of, group_id, _viewer(request))

    @api.post(base, response_model=Added, status_code=201)
    def add_member(group_id: str, new: NewMember, request: Request) -> dict:
        """Add someone by their email. 404 if rapd3 knows no one by it: with a name too,
        they are made a user."""
        _known(request)
        asked = new.model_dump()
        done = found(hub.members.add, group_id, **asked, by=_by(request), viewer=_viewer(request))
        return {"waiting": [request_dict(d) for d in done if isinstance(d, ChangeRequest)]}

    @api.patch(f"{base}/{{user_id}}", response_model=Added)
    def change_member(group_id: str, user_id: str, new: NewRoles, request: Request) -> dict:
        """Set what someone is in the group."""
        _known(request)
        who = {"by": _by(request), "viewer": _viewer(request)}
        done = found(hub.members.set_roles, group_id, user_id, new.roles, **who)
        return {"waiting": [request_dict(done)] if isinstance(done, ChangeRequest) else []}

    @api.delete(f"{base}/{{user_id}}", response_model=Added)
    def remove_member(group_id: str, user_id: str, request: Request) -> dict:
        """Take someone out of the group. They stay a user, in their other groups."""
        _known(request)
        who = {"by": _by(request), "viewer": _viewer(request)}
        done = found(hub.members.remove, group_id, user_id, **who)
        return {"waiting": [request_dict(done)] if isinstance(done, ChangeRequest) else []}

    @api.get("/users/{user_id}/groups", response_model=list[MembershipsOf])
    def groups_of(user_id: str, request: Request) -> list[dict]:
        """The groups a user is in, and as what."""
        _known(request)
        return found(hub.members.groups_of, user_id)


def _add_kind(api: APIRouter, hub, found, access, kind: str, address: str, filters: dict) -> None:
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
    guard = _known if kind == "user" else lambda request: None

    def read_all(
        request: Request,
        include_retired: bool = False,
        before: str | None = None,
        limit: int = Query(100, ge=1, le=500),
        **asked: str | None,
    ) -> dict:
        guard(request)
        page = found(
            hub.records.find,
            kind,
            include_retired=include_retired,
            before=before,
            limit=limit,
            groups=only(request),
            **{k if k == "search" else filters[k]: v for k, v in asked.items()},
        )
        return {
            address: [record_dict(r) for r in page],
            "next": page[-1].id if len(page) == limit else None,
        }

    # Its filters are named one by one, so that only they are taken and described
    searched = ["search"] if kind in SOUGHT else []
    own = inspect.signature(read_all)
    given = [p for p in own.parameters.values() if p.kind is not p.VAR_KEYWORD]
    named = [
        inspect.Parameter(k, inspect.Parameter.KEYWORD_ONLY, default=None, annotation=str | None)
        for k in [*filters, *searched]
    ]
    read_all.__signature__ = own.replace(parameters=given + named)

    def make(new: New, request: Request):
        guard(request)
        theirs = only(request)
        if theirs is not None and new.group_id not in theirs:
            raise HTTPException(403, "you do not have access to this group")
        return answered(
            found(hub.records.create, kind, new.model_dump(exclude_unset=True), by=_by(request))
        )

    def read(record_id: str, request: Request) -> dict:
        guard(request)
        return record_dict(found(hub.records.get, kind, record_id))

    def edit(record_id: str, changes: Edit, request: Request):
        guard(request)
        asked = changes.model_dump(exclude_unset=True)
        found(access.limit, _viewer(request), kind, record_id, asked)
        return answered(found(hub.records.edit, kind, record_id, asked, by=_by(request)))

    def retire(record_id: str, request: Request):
        guard(request)
        if kind == "user" and _by(request)["id"] == record_id:
            raise HTTPException(403, "another member of staff has to retire you")
        return answered(found(hub.records.retire, kind, record_id, by=_by(request)))

    def restore(record_id: str, request: Request):
        guard(request)
        return answered(found(hub.records.restore, kind, record_id, by=_by(request)))

    def history(record_id: str, request: Request) -> list[dict]:
        guard(request)
        return [change_dict(c) for c in found(hub.records.history, kind, record_id)]

    def add(method: str, path: str, call, what: str, **kw) -> None:
        api.add_api_route(
            path, call, methods=[method], name=f"{call.__name__}_{kind}", description=what, **kw
        )

    add("GET", f"/{address}", read_all, f"{name}s, newest first.", response_model=Page)
    add(
        "POST",
        f"/{address}",
        make,
        f"Make a {kind}.",
        response_model=Out,
        status_code=201,
        responses=ASKED,
    )
    add("GET", one, read, f"One {kind}.", response_model=Out)
    add(
        "PATCH",
        one,
        edit,
        "Change the fields given; one given as null goes back to its default. The "
        "fields its feed keeps (`fed`) are asked of the system they live in (202), or "
        "refused (409) if none is there to ask or it does not take changes.",
        response_model=Out,
        responses=ASKED,
    )
    add(
        "POST",
        f"{one}/retire",
        retire,
        "Offer it for no new work.",
        response_model=Out,
        responses=ASKED,
    )
    add(
        "POST",
        f"{one}/restore",
        restore,
        "Bring it back into use.",
        response_model=Out,
        responses=ASKED,
    )
    add(
        "GET",
        f"{one}/history",
        history,
        "Every change to it, oldest first.",
        response_model=list[ChangeOut],
    )
