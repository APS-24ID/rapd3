"""What rapd3 keeps of people and samples: users, groups, memberships, sessions,
projects and samples (people and samples note, section 4.1).

Each kind's fields are defined once, here, by a pydantic model: the hub checks every
change against it, the store keeps its fields at the top of the record's document,
and the HTTP interface describes itself with it. Field names are the
Authenticator's. A link is kept at one end only, on the child, and by id, never by
name: a group's projects are found by asking for projects with its id.

Blank text means "not given", so it is kept as no value.

A few fields must also make sense, such as a space group (`SENSE`). That is asked
of what a person gives, not of a feed: a feed's odd value is still what its own
system holds, and refusing it would lose the whole record.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated, Any, ClassVar, Literal

import gemmi
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from rapd3.ids import is_id


def _id(value: str) -> str:
    if not is_id(value):
        raise ValueError("not a record id (24 hex digits)")
    return value


def _time(value: str) -> str:
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("not an ISO 8601 time") from None
    if when.tzinfo is None:
        raise ValueError("a time needs its zone, such as 2026-12-22T09:00:00-06:00")
    return when.astimezone(UTC).isoformat(timespec="milliseconds")


Id = Annotated[str, AfterValidator(_id)]
Time = Annotated[str, AfterValidator(_time)]
Text = Annotated[str, StringConstraints(min_length=1, max_length=20_000)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Upper = Annotated[str, StringConstraints(min_length=1, max_length=40, to_upper=True)]
Length = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Angle = Annotated[float, Field(gt=0, lt=180, allow_inf_nan=False)]


class Given(BaseModel):
    """What someone, or a feed, gives: no unknown fields, and blank text is no value."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, coerce_numbers_to_str=True)

    @model_validator(mode="before")
    @classmethod
    def _blank_is_none(cls, given: Any) -> Any:
        if not isinstance(given, dict):
            return given
        return {k: None if isinstance(v, str) and not v.strip() else v for k, v in given.items()}


class Fields(Given):
    """The fields of one kind of record."""

    # field: the kind of record whose id, or ids, it holds
    links: ClassVar[dict[str, str]] = {}


class UserFields(Fields):
    """Someone who may sign in. No passwords, phone numbers or sign-in counts."""

    user_name: Name
    short_name: Name | None = None
    email: Name | None = None
    staff: bool = False
    status: Upper = "ACTIVE"
    subject: Name | None = Field(None, description="who the sign-in provider says they are")


class GroupFields(Fields):
    """A research group: it owns sessions, projects and samples, and decides who sees them."""

    group_name: Name
    short_name: Name | None = None
    institution: Name | None = None
    inst_short: Name | None = None
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"


class MembershipFields(Fields):
    """That a user belongs to a group, and as what. An `admin` looks after the group's
    members (`access.py`)."""

    links = {"user_id": "user", "group_id": "group"}
    user_id: Id
    group_id: Id
    roles: list[Literal["member", "pi", "contact", "admin"]] = Field(["member"], min_length=1)


class SessionFields(Fields):
    """A group's block of time at a beamline."""

    links = {"group_id": "group", "support_id": "user"}
    group_id: Id
    session_number: int | None = None
    beamline: Name | None = None
    start_time: Time | None = None
    end_time: Time | None = None
    status: Upper = "CREATED"
    proprietary: bool = False
    filespace: Text | None = Field(None, description="where its data are written")
    support_id: Id | None = Field(None, description="the staff member supporting it")

    @model_validator(mode="after")
    def _ends_after_it_starts(self):
        if self.start_time and self.end_time and self.end_time < self.start_time:
            raise ValueError("end_time is before start_time")
        return self


class UnitCell(BaseModel):
    model_config = ConfigDict(extra="forbid")
    a: Length
    b: Length
    c: Length
    alpha: Angle
    beta: Angle
    gamma: Angle


class ProjectFields(Fields):
    """A group's study of one target, and what is known about it."""

    links = {"group_id": "group", "session_ids": "session"}
    group_id: Id
    project_name: Name
    status: Upper = "CREATED"
    comments: Text | None = None
    project_priority: int | None = None
    protein_seq: list[Text] = Field([], description="the target's sequences")
    pdbs: list[Name] = Field([], description="PDB codes of related structures")
    ligand: Name | None = None
    element: Name | None = Field(None, description="the anomalous scatterer")
    spacegroup: Name | None = None
    unit_cell: UnitCell | None = None
    min_res: Length | None = None
    required_res: Length | None = None
    collection_type: Upper | None = None
    structure_solution_type: Upper | None = None
    collection_strategy: Upper | None = Field(None, description="how it is to be collected")
    collection_energy: Length | None = Field(None, description="eV, for its collection")
    processingToggle: bool = Field(True, description="whether its data are processed")
    structureSolutionToggle: bool = Field(True, description="whether structures are solved")
    session_ids: list[Id] = Field([], description="the sessions it was planned for")


class SampleFields(Fields):
    """One holder position of a group's material, such as a loop in a puck."""

    links = {"group_id": "group", "project_id": "project", "session_ids": "session"}
    group_id: Id
    project_id: Id | None = None
    sample_name: Name
    puck_name: Name | None = None
    puck_pos: Name | None = None
    status: Literal["CREATED", "LOADED", "QUEUED", "SKIPPED", "SCREENED", "COLLECTED"] = "CREATED"
    current: bool = True
    conditions: Text | None = None
    comments: list[Text] = []
    experiment_mode: Name | None = None
    sample_priority: int | None = None
    session_ids: list[Id] = Field([], description="the sessions it was planned or shipped for")
    ligand: Name | None = None
    group_label: Name | None = Field(None, description="samples whose datasets belong together")


def fed_id(kind: str, source: str, source_id: str) -> str:
    """The record id of a feed's record: the feed's own id where that is an object id
    (ADR 0001). Otherwise one worked out from it, always the same, so a link to a
    record that has not arrived yet already names it."""
    if is_id(source_id):
        return source_id
    return sha256(f"{source}\0{kind}\0{source_id}".encode()).hexdigest()[:24]


def space_group(name: str) -> str:
    """A space group's short name, such as P212121; hexagonal R3 is R3, never H3."""
    found = gemmi.find_spacegroup_by_name(name)
    if found is None:
        raise ValueError(f"{name!r} is not a space group")
    if found.ext == "R":  # on rhombohedral axes
        return f"{found.short_name()}:R"
    return found.short_name().replace("H", "R", 1)


def element(symbol: str) -> str:
    """An element's symbol, such as Se."""
    found = gemmi.Element(symbol)
    if found.atomic_number == 0 or found.name.upper() != symbol.upper():
        raise ValueError(f"{symbol!r} is not an element's symbol")
    return found.name


# kind: field: what checks a person's value for it, and gives it as it is kept
SENSE: dict[str, dict[str, Callable]] = {
    "project": {"spacegroup": space_group, "element": element},
}
