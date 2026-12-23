"""The Authenticator's documents, as rapd3's records; and what may be changed of them.

Field names are the same at both ends. Placeholders its forms leave behind (`none`, an
empty text, a cell of zeros) are no value here. What rapd3 could not take is left out of
the record rather than losing the whole of it, and is noted.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

KINDS = ("user", "group", "membership", "session", "project", "sample")
COLLECTIONS = {
    "user": "users",
    "group": "groups",
    "session": "sessions",
    "project": "projects",
    "sample": "samples",
}
GONE = "DELETED"  # the status of a group, project or sample the Authenticator has deleted

NAMED = {
    # As the Authenticator checks it; one named "empty" is how remote empties a position
    "pattern": "(?!(?i:empty)$)[A-Za-z0-9_]+",
    "said": "letters, digits and _ only, and not 'empty'",
    "required": True,
}
PUCK = {"pattern": "[A-Za-z0-9_-]+", "said": "letters, digits, _ and - only"}
READ = {"change": False}
PARENT = {"required": True, "change": False}
NEEDED = {"required": True}

FIELDS: dict[str, dict[str, dict]] = {
    "user": {
        "user_name": NEEDED,
        "short_name": {},
        "email": NEEDED,
        "staff": {},
        "status": {"choices": ["ACTIVE", "PROBATION"]},
    },
    "group": {
        "group_name": NEEDED,
        # The group's POSIX name is made from these two once, and never changes
        "short_name": NEEDED,
        "inst_short": NEEDED,
        "institution": NEEDED,
        "status": {"choices": ["ACTIVE", "INACTIVE"]},
    },
    "membership": {"user_id": PARENT, "group_id": PARENT, "roles": {}},
    "session": dict.fromkeys(
        (
            "group_id",
            "session_number",
            "beamline",
            "start_time",
            "end_time",
            "status",
            "proprietary",
            "filespace",
            "support_id",
        ),
        READ,
    ),
    "project": {
        "group_id": PARENT,
        "project_name": NEEDED,
        "status": READ,
        **dict.fromkeys(
            (
                "comments",
                "project_priority",
                "protein_seq",
                "pdbs",
                "ligand",
                "element",
                "spacegroup",
                "unit_cell",
                "min_res",
                "required_res",
                "collection_type",
                "structure_solution_type",
                "collection_strategy",
                "collection_energy",
                "processingToggle",
                "structureSolutionToggle",
                "session_ids",
            ),
            {},
        ),
    },
    "sample": {
        "group_id": PARENT,
        "project_id": {},
        "sample_name": NAMED,
        "puck_name": PUCK,
        "puck_pos": {"choices": [str(n) for n in range(1, 17)]},
        "status": READ,
        "current": {},
        "conditions": {},
        "comments": {},
        "experiment_mode": {},
        "sample_priority": {},
        "session_ids": {},
    },
}
MAKE = {"user", "group", "membership", "project", "sample"}
# The Authenticator erases a project it deletes and takes a deleted group's members away
# for good, and a user it deletes cannot be brought back, so those are left to remote
RETIRE = {"membership", "sample"}

UPPER = {"status", "collection_type", "structure_solution_type", "collection_strategy"}
IDS = {"group_id", "project_id", "support_id"}
LISTS = {"protein_seq", "pdbs", "session_ids"}  # and a sample's comments
POSITIVE = {"min_res", "required_res", "collection_energy"}
STATUS = {
    "group": {"ACTIVE", "INACTIVE"},
    "sample": {"CREATED", "LOADED", "QUEUED", "SKIPPED", "SCREENED", "COLLECTED"},
}


def description(changes: bool) -> dict:
    """What rapd3 is told of the Authenticator. Without `changes` it is only read."""
    return {
        "said": "the Authenticator",
        "kinds": {
            kind: {
                "make": changes and kind in MAKE,
                "retire": changes and kind in RETIRE,
                "fields": {
                    f: dict(rule) if changes else dict(rule) | READ for f, rule in fields.items()
                },
            }
            for kind, fields in FIELDS.items()
        },
    }


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in ("", "none"))


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _cell(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    cell = {k: _number(value.get(k)) for k in ("a", "b", "c", "alpha", "beta", "gamma")}
    good = all(cell[k] and cell[k] > 0 for k in cell)
    return cell if good and all(cell[k] < 180 for k in ("alpha", "beta", "gamma")) else None


def record(
    kind: str, document: dict, *, puck_name: str | None = None, note: Callable[[str], None]
) -> dict | None:
    """A document as rapd3's fields; None for one that is deleted, or not to be taken."""
    if str(document.get("status") or "").upper() == GONE:
        return None
    if kind in ("sample", "project", "session") and not document.get("group_id"):
        # Who may see it depends on its group. A session is still the staff's to see
        if kind != "session":
            note("without a group, so not taken")
        return None
    named = {"user": "user_name", "group": "group_name", "project": "project_name"}
    named |= {"sample": "sample_name"}
    if kind in named and _blank(document.get(named[kind])):
        note(f"without a {named[kind]}, so not taken")
        return None
    out = {}
    for field in FIELDS[kind]:
        value = puck_name if field == "puck_name" else document.get(field)
        if field in LISTS or (kind, field) == ("sample", "comments"):
            if isinstance(value, str):
                value = [value]
            value = [str(v) for v in value or [] if not _blank(v)]
        elif field == "unit_cell":
            given, value = value, _cell(value)
            if value is None and given and any(_number(v) for v in given.values()):
                note("a unit cell that is not one, left out")
        elif _blank(value):
            continue
        elif field in POSITIVE:
            value = _number(value)
            if value is None or value <= 0:
                continue
        elif field in IDS or field == "puck_pos":
            value = str(value)
        elif field in UPPER:
            value = str(value).strip().upper()
            if field == "status" and value not in STATUS.get(kind, {value}):
                note(f"a status rapd3 does not know, {value}, left out")
                continue
        elif isinstance(value, datetime):
            when = value if value.tzinfo else value.replace(tzinfo=UTC)
            value = when.isoformat(timespec="milliseconds")
        elif isinstance(value, float) and value.is_integer():
            value = int(value)
        if value is not None:
            out[field] = value
    return out


def membership_id(group_id, user_id) -> str:
    return f"{group_id}:{user_id}"


def membership(group: dict, user: dict | None) -> dict | None:
    """Someone's place in a group; None unless both the group and the user say so."""
    if user is None or str(group.get("status") or "").upper() == GONE:
        return None
    members = {str(i) for i in group.get("user_ids") or []}
    groups = {str(i) for i in user.get("group_ids") or []}
    if str(user["_id"]) not in members or str(group["_id"]) not in groups:
        return None
    return {
        "user_id": str(user["_id"]),
        "group_id": str(group["_id"]),
        "roles": roles(group, user["_id"]),
    }


def roles(group: dict, user_id) -> list[str]:
    who = str(user_id)
    out = ["member"]
    out += ["pi"] if str(group.get("pi_id")) == who else []
    out += ["contact"] if str(group.get("contact_id")) == who else []
    out += ["admin"] if who in map(str, group.get("admin_ids") or []) else []
    return out


def same(a, b) -> bool:
    """Whether two values mean the same: text in any capitals, no value however said."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) or isinstance(b, list):
        a, b = _listed(a), _listed(b)
        return len(a) == len(b) and all(map(same, a, b))
    if _blank(a) or _blank(b):
        return _blank(a) and _blank(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-9)
    return str(a).strip().casefold() == str(b).strip().casefold()


def _listed(value) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, Iterable) and not isinstance(value, str) else [value]
