"""Who may see and do what (web design, section 7; people and samples, section 6).

Staff see everything. A member sees what belongs to their groups: the groups
themselves, their sessions, projects and samples, and the datasets collected in
their sessions with the jobs and results on them. A dataset with no session is for
staff only. A member may change projects and samples, by themselves or by sample
sheet, and keep project files; sessions and groups are staff's to change. Members of a
group see who else is in it. Those with the role `admin` add and remove its members
and set their roles, within limits (`members.py`), and may correct a few of its details.
Everyone may correct their own name. Users as such, and their emails, are staff's.

`RULES` names every address a member may use. One that is not there is refused, so
a new address is for staff until it is given a rule. Lists and streams, whose
answers depend on the asker, take the `Viewer` themselves.

A person's staff flag and memberships are read again for each request, so a change
to either is felt at once. The hub applies this only where it is told who is asking
by `make_app(view_as=...)`, for now; signing in will use it once users are fed.
"""

from collections.abc import Callable
from dataclasses import dataclass

from starlette.routing import compile_path

from rapd3.hub.errors import HubError, NotFound
from rapd3.hub.models import (
    PEOPLE,
    ChangeRequest,
    Dataset,
    Group,
    Job,
    Membership,
    Picture,
    Result,
    User,
)
from rapd3.hub.models import Session as BeamSession
from rapd3.hub.store import Tx


class Forbidden(HubError):
    """The person asking may not see or do this."""


@dataclass(frozen=True)
class Viewer:
    """Someone asking, and what decides what they may see."""

    id: str
    name: str
    staff: bool
    groups: frozenset[str] = frozenset()
    admin: frozenset[str] = frozenset()  # those of them whose members they look after

    def manages(self, group_id: str) -> bool:
        return self.staff or group_id in self.admin

    @property
    def only(self) -> frozenset[str] | None:
        """The groups a list is limited to; None for no limit."""
        return None if self.staff else self.groups


def _record(kind: str) -> Callable:
    def check(access: "Access", tx: Tx, viewer: Viewer, record_id: str, **_) -> None:
        record = tx.get(PEOPLE[kind], record_id)
        if record is None:
            raise NotFound(f"no {kind} {record_id}")
        group = record.id if kind == "group" else record.values.get("group_id")
        access.need(group in viewer.groups, kind)

    return check


def _admin(access: "Access", tx: Tx, viewer: Viewer, record_id: str, **_) -> None:
    if tx.get(Group, record_id) is None:
        raise NotFound(f"no group {record_id}")
    access.need(record_id in viewer.groups, "group")
    if not viewer.manages(record_id):
        raise Forbidden("this is for the group's admins and beamline staff")


def _self(access: "Access", tx: Tx, viewer: Viewer, record_id: str, **_) -> None:
    access.need(record_id == viewer.id, "user")


def _asked(access: "Access", tx: Tx, viewer: Viewer, change_id: str, **_) -> None:
    """A change asked for: whoever could have asked it."""
    try:
        request = tx.get(ChangeRequest, change_id)
    except ValueError:
        request = None
    if request is None:
        raise NotFound(f"no change {change_id}")
    if request.record in ("project", "sample"):
        access.need(request.group_id in viewer.groups, "change")
    else:
        own = request.record == "user" and request.record_id == viewer.id
        access.need(own or viewer.manages(request.group_id), "change")


def _dataset(access: "Access", tx: Tx, viewer: Viewer, dataset_id: str, **_) -> None:
    if tx.get(Dataset, dataset_id) is None:
        raise NotFound(f"no dataset {dataset_id}")
    access.need(access.has_dataset(tx, viewer, dataset_id), "dataset")


def _made(cls: type[Job] | type[Result], what: str) -> Callable:
    """A job or a result: whoever sees its dataset sees it."""

    def check(access: "Access", tx: Tx, viewer: Viewer, made_id: str, **_) -> None:
        made = tx.get(cls, made_id)
        if made is None:
            raise NotFound(f"no {what} {made_id}")
        access.need(access.has_dataset(tx, viewer, made.dataset_id), what)

    return check


def _picture(access: "Access", tx: Tx, viewer: Viewer, picture_id: str, **_) -> None:
    """A picture: whoever sees the session it was taken in."""
    picture = tx.get(Picture, picture_id)
    if picture is None:
        raise NotFound(f"no picture {picture_id}")
    session = access.hub.pictures.session_of(tx, picture)
    access.need(bool(session) and access._in_groups(tx, viewer, BeamSession, session), "picture")


def _anyone(access: "Access", tx: Tx, viewer: Viewer, **_) -> None:
    """The address itself limits what it gives, or takes, by the viewer."""


# (methods, address under the API, what decides). An address's id has the name its
# rule takes it by, which is not always the name the address itself gives it.
RULES: list[tuple[str, str, Callable]] = [
    ("GET", "/me", _anyone),
    ("GET", "/datasets", _anyone),
    ("GET", "/processing", _anyone),
    ("GET", "/events", _anyone),
    ("GET", "/events/stream", _anyone),
    ("GET", "/datasets/{dataset_id}", _dataset),
    ("GET", "/datasets/{dataset_id}/processing", _dataset),
    ("GET", "/datasets/{dataset_id}/pictures", _dataset),
    ("GET", "/sessions/{record_id}/timeline", _record("session")),
    ("GET", "/pictures/{picture_id}/file", _picture),
    ("GET", "/jobs/{made_id}", _made(Job, "job")),
    ("GET", "/results/{made_id}", _made(Result, "result")),
    ("GET", "/results/{made_id}/context", _made(Result, "result")),
    ("GET", "/results/{made_id}/summary", _made(Result, "result")),
    ("GET", "/results/{made_id}/files/{name}", _made(Result, "result")),
    ("GET POST", "/results/{made_id}/shares", _made(Result, "result")),
    ("POST", "/results/{made_id}/shares/{share_id}/end", _made(Result, "result")),
    ("GET", "/projects/{record_id}/files", _record("project")),
    ("GET PUT", "/projects/{record_id}/files/{name}", _record("project")),
    ("GET POST", "/groups/{record_id}/sample-sheet/{rest:path}", _record("group")),
    ("PATCH", "/groups/{record_id}", _admin),
    ("GET", "/groups/{record_id}/members", _record("group")),
    ("POST", "/groups/{record_id}/members", _admin),
    ("PATCH DELETE", "/groups/{record_id}/members/{user_id}", _admin),
    ("GET PATCH", "/users/{record_id}", _self),
    ("GET", "/change-requests", _anyone),
    ("POST", "/change-requests/{change_id}/withdraw", _asked),
    ("POST", "/change-requests/{change_id}/dismiss", _asked),
]
# Of a record that is otherwise the staff's: the fields a member allowed to change it
# may change. A user's email is who they sign in as, so it is not one of theirs.
OPEN_FIELDS = {
    "group": frozenset({"institution", "inst_short"}),
    "user": frozenset({"user_name", "short_name"}),
}
for _kind in ("group", "session", "project", "sample"):
    RULES += [
        ("GET", f"/{_kind}s", _anyone),
        ("GET", f"/{_kind}s/{{record_id}}", _record(_kind)),
        ("GET", f"/{_kind}s/{{record_id}}/history", _record(_kind)),
    ]
for _kind in ("project", "sample"):
    RULES += [
        ("POST", f"/{_kind}s", _anyone),
        ("PATCH", f"/{_kind}s/{{record_id}}", _record(_kind)),
        ("POST", f"/{_kind}s/{{record_id}}/retire", _record(_kind)),
        ("POST", f"/{_kind}s/{{record_id}}/restore", _record(_kind)),
    ]


# The kinds of record whose events a group's members are sent: which record, and which
# of its fields, but never the values
EVENT_KINDS = ("group", "membership", "session", "project", "sample")


class Access:
    def __init__(self, hub):
        self.hub = hub
        self.rules = [(m.split(), compile_path(path)[0], check) for m, path, check in RULES]

    def viewer(self, user_id: str) -> Viewer:
        """A user as they are now: whether staff, and their groups in use."""

        def body(tx: Tx) -> Viewer:
            user = tx.get(User, user_id)
            if user is None or user.retired:
                raise Forbidden("rapd3 has no such user")
            theirs = tx.find(Membership, {"user_id": user_id, "retired": None})
            groups = [tx.get(Group, m.values["group_id"]) for m in theirs]
            in_use = frozenset(g.id for g in groups if g is not None and not g.retired)
            admin = {m.values["group_id"] for m in theirs if "admin" in m.values["roles"]}
            return Viewer(
                id=user.id,
                name=user.values["user_name"],
                staff=bool(user.values.get("staff")),
                groups=in_use,
                admin=in_use & admin,
            )

        return self.hub._read(body)

    def names(self, viewer: Viewer) -> list[dict]:
        """The viewer's groups, by name."""
        groups = self.hub._read(lambda tx: [tx.get(Group, g) for g in viewer.groups])
        said = [
            {
                "group_id": g.id,
                "group_name": g.values["group_name"],
                "admin": g.id in viewer.admin,
            }
            for g in groups
            if g
        ]
        return sorted(said, key=lambda g: g["group_name"].lower())

    def need(self, allowed: bool, what: str) -> None:
        if not allowed:
            raise Forbidden(f"you do not have access to this {what}")

    def check(self, viewer: Viewer, method: str, path: str) -> None:
        """Whether the viewer may use an address, given without the API's prefix."""
        if viewer.staff:
            return
        for methods, pattern, decide in self.rules:
            if method in methods and (match := pattern.match(path)):
                self.hub._read(lambda tx: decide(self, tx, viewer, **match.groupdict()))  # noqa: B023
                return
        raise Forbidden("this is for staff")

    def limit(self, viewer: Viewer | None, kind: str, record_id: str, changes: dict) -> None:
        """Whether someone allowed to change a record may change these fields of it."""
        if viewer is None:
            return
        beyond = set() if viewer.staff else set(changes) - OPEN_FIELDS.get(kind, set(changes))
        if beyond:
            said = ", ".join(sorted(beyond))
            raise Forbidden(f"{said} can be changed by beamline staff only")
        itself = kind == "user" and record_id == viewer.id
        if itself and viewer.staff and changes.get("staff", True) is not True:
            raise Forbidden("another member of staff has to take your staff access away")

    def has_dataset(self, tx: Tx, viewer: Viewer, dataset_id: str | None) -> bool:
        if viewer.staff:
            return True
        dataset = tx.get(Dataset, dataset_id) if dataset_id else None
        session_id = dataset.meta.get("session_id") if dataset else None
        return bool(session_id) and self._in_groups(tx, viewer, BeamSession, session_id)

    def _in_groups(self, tx: Tx, viewer: Viewer, cls, record_id: str) -> bool:
        try:
            record = tx.get(cls, record_id)
        except ValueError:  # an id of another form, from a sender rapd3 knows no records of
            return False
        if record is None:
            return False
        group = record.id if cls is Group else record.values.get("group_id")
        return group in viewer.groups

    def events(self, viewer: Viewer, events: list[dict]) -> list[dict]:
        """Those of these events the viewer may see: of their datasets and records."""
        if viewer.staff or not events:
            return events

        def body(tx: Tx) -> list[dict]:
            known: dict[tuple, bool] = {}

            def sees(event: dict) -> bool:
                if event["kind"].startswith("change."):
                    return event.get("group_id") in viewer.groups
                if dataset_id := event.get("dataset_id"):
                    key = ("dataset", dataset_id)
                    if key not in known:
                        known[key] = self.has_dataset(tx, viewer, dataset_id)
                elif event["kind"] == "picture.added":
                    if not (session := event.get("session_id")):
                        return False
                    key = ("session", session)
                    if key not in known:
                        known[key] = self._in_groups(tx, viewer, BeamSession, session)
                elif event.get("record") in EVENT_KINDS:
                    key = (event["record"], event["record_id"])
                    if key not in known:
                        known[key] = self._in_groups(tx, viewer, PEOPLE[key[0]], key[1])
                else:
                    return False
                return known[key]

            return [e for e in events if sees(e)]

        return self.hub._read(body)
