"""Entering projects and pucks of samples together: checking a draft, and saving it
(sample sheet note, section 6).

A `Draft` (`sheet.py`) comes from an uploaded sheet or from the website's grid. `check`
says what saving it would change, record by record, and what is wrong with it, and
writes nothing. `save` does that much and no more: it works the plan out again inside
its transaction and refuses if it is no longer the one that was checked.

Rows are matched to records by id where they have one, and otherwise by name within
the group; a person sees each match before it is saved. A puck is the group's current
samples with one puck name. A field left out of a draft is not given. A blank one is
not given either, unless the draft's values were taken from rapd3 (`taken`): then the
person has cleared it. Nothing is retired for being absent, except a sample whose
position in a puck being corrected is now empty, and never one that has data.
"""

import difflib
import hashlib
import json
import re
from collections import Counter
from typing import Literal

import gemmi
from pydantic import BaseModel, ConfigDict, Field
from pymongo import ASCENDING, DESCENDING

from rapd3.hub import sheet
from rapd3.hub.errors import BadSettings, Conflict, NotFound
from rapd3.hub.models import (
    Change,
    ChangeRequest,
    Dataset,
    Group,
    PeopleRecord,
    Project,
    ProjectFile,
    Sample,
    SheetUpload,
)
from rapd3.hub.models import Session as BeamSession
from rapd3.hub.people import _time, element, space_group
from rapd3.hub.sheet import CELL, Draft, Puck, Row, SampleRow, Spoilt
from rapd3.hub.store import Tx
from rapd3.ids import new_id

COLLECTED = frozenset({"SCREENED", "COLLECTED"})
ANGLES = ("alpha", "beta", "gamma")
FIXED_ANGLES = {
    "monoclinic": {"alpha": 90.0, "gamma": 90.0},
    "orthorhombic": dict.fromkeys(ANGLES, 90.0),
    "tetragonal": dict.fromkeys(ANGLES, 90.0),
    "trigonal": {"alpha": 90.0, "beta": 90.0, "gamma": 120.0},
    "hexagonal": {"alpha": 90.0, "beta": 90.0, "gamma": 120.0},
    "cubic": dict.fromkeys(ANGLES, 90.0),
}
EQUAL_EDGES = {"tetragonal": "ab", "trigonal": "ab", "hexagonal": "ab", "cubic": "abc"}
TYPES = {"NATIVE", "ANOMALOUS", "SAD", "MAD", "SERIAL"}
SOLUTIONS = {"MR", "SAD", "MAD"}
MODES = {"manual": "manual", "auto": "auto", "automated": "auto", "automatic": "auto"}
# As the sheet's lists spell what the records keep in upper case
SPELT = {c.upper(): c for names in sheet.CHOICES.values() for c in names}
TOO_LONG = 20_000


class Rules(BaseModel):
    """What a site asks of names and energies; as given here, NE-CAT's."""

    sample_name: str = r"[A-Za-z0-9_]+"
    sample_name_said: str = "letters, digits and _ only"
    puck_name: str = r"[A-Z0-9_-]+"
    puck_name_said: str = "letters, digits, _ and - only"
    positions: int = sheet.POSITIONS
    energy: tuple[float, float] = (6000, 20000)

    def puck(self, name) -> str:
        """A puck's name as it is kept, so that it is what is printed on the puck."""
        text = re.sub("[​-‍⁠﻿]", "", str(name or "")).replace(" ", " ")
        text = re.sub("[‐-―−﹘﹣－]", "-", text).strip()
        return re.sub(r"\s+", "_", text).upper()


class Problem(BaseModel):
    level: Literal["error", "warning", "note"] = Field(
        description="an error leaves its row out; the others do not"
    )
    where: str = Field(
        description="`projects/0`, `pucks/1`, `pucks/1/4` or `sheet`: places in the draft"
    )
    field: str | None = None
    tab: str | None = None
    cell: str | None = Field(None, description="such as `C7`, for a draft read from a sheet")
    read: str | None = Field(None, description="the value as given")
    message: str
    suggest: str | None = Field(None, description="a value that may be what was meant")
    both: list[str] | None = Field(
        None,
        description="changed on both sides: rapd3's value and the draft's, to choose between "
        "in the row's `take`",
    )


class Item(BaseModel):
    """What saving would do to one record."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    where: str | None = Field(None, description="its row in the draft; none if it has none")
    kind: Literal["project", "sample"]
    id: str | None = Field(None, description="none for a record still to be made")
    name: str
    action: Literal["create", "change", "same", "retire", "set_aside"] = Field(
        description="set_aside: an earlier filling's sample, kept but no longer current"
    )
    changes: dict[str, list] = Field({}, description="field: [before, after]")


class PuckPlan(BaseModel):
    where: str
    name: str
    filling: Literal["same", "new"]
    suggested: Literal["same", "new"]
    present: int = Field(description="its samples in rapd3 now")
    with_data: int = Field(description="and how many of them have data")


class Plan(BaseModel):
    fingerprint: str = Field(description="give this back to save exactly this")
    items: list[Item]
    pucks: list[PuckPlan]
    problems: list[Problem]
    errors: int
    left_out: int = Field(description="rows that would not be saved, for their errors")
    system: str | None = Field(
        None, description="the system these records live in, which is asked to make the changes"
    )
    waiting: int = Field(
        0, description="earlier changes to the group's projects and samples it has not answered"
    )
    names: dict[str, str] = Field(
        description="project id: its name, for the changes; `new:` and a row is one to be made"
    )


class Saved(BaseModel):
    plan: Plan
    asked: int = Field(0, description="changes now waiting for the system they live in")
    upload_id: str | None = Field(description="the kept sheet, if one changed anything")


class Unplaced(BaseModel):
    """A current sample that has no place in a sheet or grid."""

    sample_id: str
    sample_name: str
    project_name: str | None
    puck_name: str | None
    puck_pos: str | None


class Now(BaseModel):
    """A group's projects and current pucks as a draft, to be changed and saved."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    draft: Draft
    kept: dict[str, list[str]] = Field(
        description="id: its values that another system keeps, so a change here is not saved"
    )
    keepers: dict[str, str] = Field(description="id: the system that keeps them")
    unplaced: list[Unplaced]
    choices: dict[str, list[str]] = Field(description="field: what a sheet offers for it")
    positions: int = Field(description="in a puck")
    waiting: int = Field(0, description="changes asked of the system they live in, not answered")


class _Meant(ValueError):
    """A value that is wrong, and what may have been meant."""

    def __init__(self, message: str, suggest: str | None):
        super().__init__(message)
        self.suggest = suggest


# Records as rows of a sheet


def project_row(values: dict) -> dict:
    cell = values.get("unit_cell") or {}
    row = {f: values.get(f) for f in sheet.PROJECT_FIELDS if f not in CELL}
    row |= {f"unit_cell.{k}": cell.get(k) for k in ("a", "b", "c", *ANGLES)}
    row["pdbs"] = ", ".join(values.get("pdbs") or []) or None
    row["protein_seq"] = ", ".join(values.get("protein_seq") or []) or None
    for f in ("collection_type", "collection_strategy"):
        row[f] = SPELT.get(row[f], row[f])
    return row


def sample_row(values: dict, project_name: str | None) -> dict:
    row = {f: values.get(f) for f in sheet.SAMPLE_FIELDS}
    row["project_name"] = project_name
    row["comments"] = "\n".join(values.get("comments") or []) or None
    return row


# Reading values


def _choice(allowed: set[str]):
    def check(text: str) -> str:
        if text.upper() not in allowed:
            shown = " or ".join(SPELT.get(a, a) for a in sorted(allowed) if a in SPELT)
            raise ValueError(f"not one of the choices: {shown}")
        return text.upper()

    return check


def _long(text: str) -> str:
    if len(text) > TOO_LONG:
        raise ValueError(f"longer than {TOO_LONG:,} characters")
    return text


def _short(text: str) -> str:
    if len(text) > 200:
        raise ValueError("longer than 200 characters")
    return text


def _resolution(text: str) -> float:
    value = _float(text)
    if not 0.1 <= value <= 100:
        raise ValueError("not a resolution in Å")
    return value


def _float(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        raise ValueError("not a number") from None


def _priority(text: str) -> int:
    value = _float(text)
    if value < 1 or not value.is_integer() or value > 1_000_000:
        raise ValueError("not a whole number from 1")
    return int(value)


def _ligand(text: str) -> str | None:
    if text.lower() == "none":
        return None
    return text.upper() if is_code(text) else _short(text)


def is_code(ligand: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9]{1,3}|[A-Za-z0-9]{5}", ligand))


def _pdbs(text: str) -> list[str]:
    codes = [c for c in re.split(r"[\s,;]+", text) if c]
    for c in codes:
        if not re.fullmatch(r"[1-9][A-Za-z0-9]{3}|(?i:pdb)_[0-9A-Za-z]{8}", c):
            raise ValueError(f"{c} is not a PDB code, such as 1ABC")
    return [c.lower() if "_" in c else c.upper() for c in codes]


def _sequences(text: str) -> list[str]:
    _long(text)
    # In FASTA, a line that begins with > names what follows
    parts = re.split(r"^\s*>.*$" if ">" in text else r"[,;\n]+", text, flags=re.M)
    chains = [re.sub(r"\s+", "", p).rstrip("*").upper() for p in parts]
    chains = [c for c in chains if c]
    for chain in chains:
        if wrong := sorted(set(re.findall(r"[^A-Z]", chain))):
            raise ValueError(f"not one letter codes: {' '.join(wrong)}")
    if not chains:
        raise ValueError("no sequence")
    return chains


def _same(a, b) -> bool:
    return (a if a not in (None, [], "") else None) == (b if b not in (None, [], "") else None)


def _said(value) -> str:
    """A cell's value as text, whole numbers without their .0."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _system(name: str) -> tuple[str, gemmi.SpaceGroup]:
    group = gemmi.find_spacegroup_by_name(name)
    return group.crystal_system_str(), group


def _named(row: SampleRow) -> bool:
    """Whether a position has a sample: a name, or a cell that was meant to be one."""
    name = row.values.get("sample_name")
    return isinstance(name, Spoilt) or _said(name).lower() not in ("", "empty")


def _plan(hub, tx: Tx, group_id: str, draft: Draft, rules: Rules) -> "tuple[Plan, _Planner]":
    planner = _Planner(hub, tx, group_id, draft, rules)
    return planner.plan(), planner


class _Planner:
    """Works out what a draft would change, reading the records it touches."""

    def __init__(self, hub, tx: Tx, group_id: str, draft: Draft, rules: Rules):
        self.tx, self.group_id, self.draft, self.rules = tx, group_id, draft, rules
        self.items: list[Item] = []
        self.pucks: list[PuckPlan] = []
        self.problems: list[Problem] = []
        self.bad: set[str] = set()  # rows with an error
        self.rows = 0
        self.taken = None
        if draft.taken:
            try:
                self.taken = _time(draft.taken)
            except ValueError as error:
                raise BadSettings(f"taken: {error}") from None
        group = tx.get(Group, group_id)
        if group is None:
            raise NotFound(f"no group {group_id}")
        if group.retired:
            raise Conflict(f"group {group_id} is retired")
        if draft.group_id and draft.group_id != group_id:
            raise BadSettings("this sheet was downloaded for another group")
        if draft.session_id:
            session = tx.get(BeamSession, draft.session_id)
            if session is None or session.values.get("group_id") != group_id:
                raise NotFound(f"this group has no session {draft.session_id}")
            if session.retired:
                raise Conflict(f"session {draft.session_id} is retired")
        # The system projects, and samples, live in, if not rapd3
        self.homes = {k: hub.connectors.home(tx, k) for k in ("project", "sample")}
        self.waiting = hub.connectors.waiting_of(tx, group_id, self.homes)
        ours = {"group_id": group_id, "retired": None}
        order = [("id", ASCENDING)]
        self.projects: list[PeopleRecord] = tx.find(Project, ours, sort=order)
        self.samples: list[PeopleRecord] = tx.find(Sample, ours | {"current": True}, sort=order)
        self.project_names = {p.id: p.values["project_name"] for p in self.projects}
        self.by_name: dict[str, str] = {}  # a project's name in the draft: its id, or its row
        self.old_names: dict[str, str] = {}  # and by the name it has in rapd3
        self.bases: dict[str, dict] = {}
        self.names: dict[str, str] = {}  # a sample's name in the draft: its row
        self.at: dict[str, tuple[str, str]] = {}  # a sample's row: its puck and position
        # Which puck of the draft lists each sample id: one listed elsewhere is moving
        self.listed = {
            row.id: i
            for i, puck in enumerate(draft.pucks)
            for row in puck.samples
            if row.id and _named(row)
        }
        self.leaving: set[str] = set()  # samples to be retired or set aside
        self.used: dict[str, str] = {}  # record id: the row that is it

    # Saying what is wrong

    def say(
        self,
        level: str,
        where: str,
        message: str,
        field: str | None = None,
        read=None,
        suggest: str | None = None,
        both: list[str] | None = None,
    ):
        tab = cell = None
        parts = where.split("/")
        if parts[0] == "pucks":
            puck = self.draft.pucks[int(parts[1])]
            tab = puck.tab
            row = puck.samples[int(parts[2])].row if len(parts) > 2 else None
            if field == "puck_name":
                row = 2
        elif parts[0] == "projects" and len(parts) > 1:
            row = self.draft.projects[int(parts[1])].row
            tab = next((t for t, c in self.draft.columns.items() if "puck_pos" not in c), None)
        if tab and field and row:
            column = self.draft.columns.get(tab, {}).get(field)
            cell = f"{column}{row}" if column else None
        if level == "error":
            self.bad.add(where)
        self.problems.append(
            Problem(
                level=level,
                where=where,
                field=field,
                tab=tab,
                cell=cell,
                read=None if read is None else str(read)[:200],
                message=message,
                suggest=suggest,
                both=both,
            )
        )

    def take(self, where: str, values: dict, field: str, check) -> tuple[bool, object]:
        """A field's value, checked: (whether it was given and is good, the value)."""
        if field not in values:
            return False, None
        given = values[field]
        if isinstance(given, Spoilt):
            self.say("error", where, given.spoilt, field, given.read)
            return False, None
        text = _said(given)
        if not text:
            return True, None
        try:
            return True, check(text)
        except ValueError as error:
            meant = error.suggest if isinstance(error, _Meant) else None
            self.say("error", where, str(error), field, text, meant)
            return False, None

    # Matching a row to what is here

    def base(self, record: PeopleRecord) -> dict:
        """A record's values when the draft's were taken: as now, with every change
        made since undone."""
        if self.taken is None:
            return record.values
        if record.id not in self.bases:
            values = dict(record.values)
            since = self.tx.find(
                Change,
                {"record_id": record.id, "record": record.kind, "at": {"$gt": self.taken}},
                sort=[("id", DESCENDING)],
            )
            for change in since:
                values |= {k: was for k, (was, _) in change.changes.items()}
            self.bases[record.id] = values
        return self.bases[record.id]

    def by_id(self, where: str, row: Row, cls) -> PeopleRecord | None:
        """The record a row names by id, if it does and no earlier row has it."""
        if row.id is None or row.id in self.used:
            return None
        record = self.tx.get(cls, row.id)
        if record is None or record.values.get("group_id") != self.group_id:
            self.say("error", where, f"this group has no {cls.kind} with the id in this row")
            return None
        if record.retired:
            self.say("error", where, f"this {cls.kind} has been retired: restore it first")
            return None
        return record

    def touched(self, row: Row, record: PeopleRecord | None, as_row) -> dict:
        """The row's values without those that are just what rapd3 wrote, or has: they
        were not entered, so they are not judged."""
        if record is None:
            return dict(row.values)
        known = self.known(row, record)
        written = as_row(self.base(record) if known else record.values)
        out = {
            f: v
            for f, v in row.values.items()
            if isinstance(v, Spoilt) or _said(v) != _said(written.get(f)) or f not in written
        }
        if any(f in out for f in CELL):  # one field in six columns
            out |= {f: v for f, v in row.values.items() if f in CELL}
        return out

    def known(self, row: Row, record: PeopleRecord) -> bool:
        """Whether the row's values were taken from the record, so that a blank clears."""
        return row.id == record.id and self.taken is not None

    def merge(self, where: str, row: Row, record: PeopleRecord, given: dict) -> dict:
        """What the values given change of a record, as field: [before, after]."""
        changes = {}
        known = self.known(row, record)
        for field, value in given.items():
            now = record.values.get(field)
            if _same(now, value):
                continue
            if known:
                was = self.base(record).get(field)
                if _same(was, value):
                    continue
                if not _same(was, now):
                    choice = row.take.get(field)
                    if choice is None:
                        theirs, mine = self.shown(field, now), self.shown(field, value)
                        said = f"changed both here and in rapd3 since: rapd3 has {theirs}, "
                        said += f"this has {mine}. Choose one"
                        self.say("error", where, said, field, mine, both=[theirs, mine])
                    if choice != "mine":
                        continue
            elif _same(value, None):
                continue
            if self.locked(record, field):
                self.say(
                    "warning",
                    where,
                    f"kept by {self.keeper(record)}, so not changed here from {_shown(now)}",
                    field,
                    _shown(value),
                )
                continue
            changes[field] = [now, value]
        return changes

    def locked(self, record: PeopleRecord, field: str) -> bool:
        """Whether a field is another system's, which takes no change of it from here."""
        home = self.homes[record.kind]
        if home is None or home.source != record.source:
            return field in record.fed
        return field in home.keeps(record) and not home.may_change(field)

    def keeper(self, record: PeopleRecord) -> str:
        home = self.homes[record.kind]
        return home.said if home and home.source == record.source else record.source

    def allowed(self, where: str, kind: str, record: PeopleRecord | None, changes: dict) -> None:
        """Say what the system a record lives in would refuse."""
        home = self.homes[kind]
        if home is None or (record is not None and record.source != home.source):
            return
        if record is None and not home.rules.make:
            self.say("error", where, f"a new {kind} is made in {home.said}, not here")
            return
        for field, (_, value) in changes.items():
            if str(value).startswith("new:"):
                continue
            if why := home.problem(field, value):
                field = CELL[0] if field == "unit_cell" else field
                self.say("error", where, f"{why} ({home.said})", field, _shown(value))

    def shown(self, field: str, value) -> str:
        if field == "project_id" and value:
            made = str(value).partition("new:projects/")[2]
            if made:
                return _said(self.draft.projects[int(made)].values.get("project_name"))
            return self.project_names.get(value, value)
        return _shown(value)

    def put(self, where: str, cls, record: PeopleRecord | None, name: str, changes: dict) -> None:
        self.allowed(where, cls.kind, record, changes)
        self.items.append(
            Item(
                where=where,
                kind=cls.kind,
                id=record.id if record else None,
                name=name,
                action="create" if record is None else "change" if changes else "same",
                changes=changes,
            )
        )

    # Projects

    def project(self, i: int, row: Row) -> None:
        where = f"projects/{i}"
        record = self.by_id(where, row, Project)
        ok, name = self.take(where, row.values, "project_name", _short)
        if name and name in self.by_name:
            self.say("error", where, "another row has this project name", "project_name", name)
            return
        if name:
            self.by_name[name] = where
        if where in self.bad:
            return
        if record is None and name is None:
            if ok or "project_name" not in row.values:
                self.say("error", where, "a project needs a name", "project_name")
            return
        if record is None:
            named = [p for p in self.projects if p.values["project_name"] == name]
            if len(named) > 1:
                ids = ", ".join(p.id for p in named)
                message = f"the group has {len(named)} projects of this name; give one's id: {ids}"
                self.say("error", where, message, "project_name", name)
                return
            record = named[0] if named else None
            if record is not None and record.id in self.used:
                self.say("error", where, "another row is this project", "project_name", name)
                return
        if record is None:
            near = [
                p.values["project_name"]
                for p in self.projects
                if p.values["project_name"].lower() == name.lower()
            ]
            if near:
                said = f"a new project, though there is one called {near[0]}"
                self.say("warning", where, said, "project_name", name)
        else:
            self.used[record.id] = where
            self.old_names.setdefault(record.values["project_name"], where)
        given = self.project_values(where, self.touched(row, record, project_row), record)
        if record is not None:
            if "project_name" in given and given["project_name"] is None:
                del given["project_name"]
            changes = self.merge(where, row, record, given)
        else:
            changes = {f: [None, v] for f, v in given.items() if not _same(v, None)}
        if where in self.bad:
            return
        self.put(where, Project, record, name or record.values["project_name"], changes)
        if record is None or not self.tx.exists(
            ProjectFile, {"project_id": record.id, "kind": "model"}
        ):
            self.say("note", where, "no model file, so DIMPLE will not run for it")

    def project_values(self, where: str, values: dict, record) -> dict:
        low, high = self.rules.energy

        def energy(text: str) -> float:
            value = _float(text)
            if not low <= value <= high:
                hint = ". Was a wavelength given?" if value < 10 else ""
                raise ValueError(f"outside {low:,.0f} to {high:,.0f} eV{hint}")
            return value

        checks = {
            "project_name": _short,
            "collection_type": _choice(TYPES),
            "structure_solution_type": _choice(SOLUTIONS),
            "collection_strategy": _choice({"SINGLE POINT", "MULTIPLE POINT"}),
            "collection_energy": energy,
            "element": element,
            "min_res": _resolution,
            "required_res": _resolution,
            "spacegroup": space_group,
            "ligand": _ligand,
            "pdbs": _pdbs,
            "protein_seq": _sequences,
            "comments": _long,
        }
        given = {}
        for field, check in checks.items():
            good, value = self.take(where, values, field, check)
            if good:
                given[field] = value
        for field in ("pdbs", "protein_seq"):
            if field in given and given[field] is None:
                given[field] = []
        self.unusual_ligand(where, given)
        if any(f in values for f in CELL):
            name = given.get("spacegroup")
            if "spacegroup" not in values and record is not None:
                name = record.values.get("spacegroup")
            if (cell := self.unit_cell(where, values, name)) is not False:
                given["unit_cell"] = cell
        return given

    def unusual_ligand(self, where: str, given: dict) -> None:
        if given.get("ligand") and not is_code(given["ligand"]):
            self.say(
                "warning",
                where,
                "not a PDB ligand code; kept as given",
                "ligand",
                given["ligand"],
            )

    def unit_cell(self, where: str, values: dict, name: str | None) -> dict | None | bool:
        """The cell in six columns; False if it cannot be used."""
        found = {}
        good = True
        for field in CELL:
            ok, value = self.take(where, values, field, _float)
            good = good and (ok or field not in values)
            if value is not None:
                key = field.partition(".")[2]
                top = 180 if key in ANGLES else 10_000
                if not 0 < value < top:
                    self.say("error", where, f"not between 0 and {top}", field, value)
                    good = False
                found[key] = value
        if not good:
            return False
        if not found or set(found.values()) == {0}:
            return None
        system = group = None
        if name and gemmi.find_spacegroup_by_name(name):
            system, group = _system(name)
        fixed = FIXED_ANGLES.get(system, {})
        if group is not None and (group.ext == "R" or not _usual_axis(system, group)):
            fixed = {}
        filled = [k for k in fixed if k not in found]
        for key, angle in fixed.items():
            if abs(found.setdefault(key, angle) - angle) > 0.5:
                self.say(
                    "error",
                    where,
                    f"the space group {name} needs {angle:g}",
                    f"unit_cell.{key}",
                    f"{found[key]:g}",
                )
                good = False
        missing = [k for k in ("a", "b", "c", *ANGLES) if k not in found]
        if missing:
            said = f"the cell also needs {', '.join(missing)}"
            self.say("error", where, said, f"unit_cell.{missing[0]}")
            return False
        if not good:
            return False
        if filled:
            said = f"taken from the space group {name}: {', '.join(filled)}"
            self.say("note", where, said, f"unit_cell.{filled[0]}")
        edges = [found[k] for k in EQUAL_EDGES.get(system, "") if fixed]
        if edges and max(edges) - min(edges) > 0.01 * max(edges):
            said = f"the space group {name} has {' = '.join(EQUAL_EDGES[system])}"
            self.say("warning", where, said, "unit_cell.b")
        return {k: float(found[k]) for k in ("a", "b", "c", *ANGLES)}

    # Pucks

    def has_data(self, sample: PeopleRecord) -> bool:
        return sample.values.get("status") in COLLECTED or self.tx.exists(
            Dataset, {"meta.sample_id": sample.id}
        )

    def puck(self, i: int, puck: Puck, names: dict[str, str]) -> None:
        where = f"pucks/{i}"
        rows = [(f"{where}/{k}", row) for k, row in enumerate(puck.samples) if _named(row)]
        for k, row in enumerate(puck.samples):
            if not _named(row):
                self.nameless(f"{where}/{k}", row)
        self.rows += len(rows)
        if isinstance(puck.name, Spoilt):
            self.say("error", where, puck.name.spoilt, "puck_name", puck.name.read)
            return
        name = self.rules.puck(_said(puck.name))
        if not name:
            if rows:
                self.say("error", where, "the puck needs a name", "puck_name")
            return
        if not re.fullmatch(self.rules.puck_name, name) or len(name) > 200:
            self.say("error", where, self.rules.puck_name_said, "puck_name", puck.name)
            return
        if name in names:
            self.say("error", where, "another puck has this name", "puck_name", name)
            return
        names[name] = where

        present = [s for s in self.samples if self.rules.puck(s.values.get("puck_name")) == name]
        data = {s.id for s in present if self.has_data(s)}
        # A puck with data has probably been filled again, unless the ids say otherwise
        known = any(row.id in {s.id for s in present} for _, row in rows)
        suggested = "same" if present and (known or not data) else "new"
        filling = (puck.filling or suggested) if present else "new"
        if puck.filling is None and filling == "new" and present:
            now = {(s.values["sample_name"], s.values.get("puck_pos")) for s in present}
            if now & {(_said(r.values.get("sample_name")), str(r.position)) for _, r in rows}:
                said = (
                    "taken as filled again, since it has data, though some of its samples "
                    "have the names they had: choose the present filling if it is the same"
                )
                self.say("warning", where, said, "puck_name", name)
        if filling == "new" and (kept := [s for s in present if self.locked(s, "current")]):
            said = f"{self.keeper(kept[0])} keeps this puck's samples: fill it again there"
            self.say("error", where, said)
            return
        self.pucks.append(
            PuckPlan(
                where=where,
                name=name,
                filling=filling,
                suggested=suggested,
                present=len(present),
                with_data=len(data),
            )
        )
        matched = self.match(i, rows, present, filling)
        positions: set[int] = set()
        for at, row in rows:
            if row.position is None:
                self.say("error", at, "a sample needs a position", "puck_pos")
                self.sample(at, row, matched.get(at), name, data)
                continue
            self.at[at] = (name, str(row.position))
            if row.position > self.rules.positions:
                self.say("error", at, f"a puck has {self.rules.positions} positions", "puck_pos")
            elif row.position in positions:
                self.say("error", at, f"position {row.position} is given twice", "puck_pos")
            positions.add(row.position)
            self.sample(at, row, matched.get(at), name, data)
        self.leave(i, where, matched, present, data, filling, puck.keep)

    def nameless(self, where: str, row: SampleRow) -> None:
        """An empty position. A project or a mode there is only the column filled down."""
        said = [f for f in ("ligand", "group_label", "sample_priority", "conditions", "comments")]
        if _said(row.values.get("sample_name")).lower() != "empty" and any(
            _said(row.values.get(f)) for f in said if not isinstance(row.values.get(f), Spoilt)
        ):
            self.say("error", where, "a sample here needs a name", "sample_name")

    def match(self, i: int, rows, present, filling) -> dict[str, PeopleRecord]:
        """Each row's sample: by its id, else by its name in this puck. In a new filling
        only a sample that comes from another puck, by its id, is one there already."""
        found: dict[str, PeopleRecord] = {}
        here = {s.id for s in present}
        for at, row in rows:
            if filling == "new" and row.id in here:
                continue
            record = self.by_id(at, row, Sample)
            if record is not None:
                found[at] = record
                self.used[record.id] = at
        if filling == "new":
            return found
        for at, row in rows:
            if at in found or at in self.bad:
                continue
            name = _said(row.values.get("sample_name"))
            for s in present:
                moving = self.listed.get(s.id, i) != i
                if s.id not in self.used and not moving and s.values["sample_name"] == name:
                    found[at] = s
                    self.used[s.id] = at
                    break
        return found

    def leave(self, i: int, where: str, matched, present, data, filling, keep) -> None:
        """What becomes of the puck's samples that no row of it is."""
        used = {s.id for s in matched.values()}
        shown = {str(n) for n in range(1, self.rules.positions + 1)}
        kept = {s.values.get("puck_pos") for s in matched.values()}  # as they were
        for s in present:
            if s.id in used or self.listed.get(s.id, i) != i:
                continue
            if filling == "new":
                self.go(s, "set_aside", {"current": [True, False]})
            elif s.id in keep:
                self.stays(where, s, "you chose to keep it")
            elif s.id in data:
                self.stays(where, s, "it has data")
            elif s.source and not self.may_retire(s):
                self.stays(where, s, f"{self.keeper(s)} keeps it")
            elif s.values.get("puck_pos") not in shown:  # so no sheet can have shown it
                self.stays(where, s, "that is not a position a sheet has")
            elif s.values.get("puck_pos") in kept:
                self.stays(where, s, "it shared it with another sample")
            else:
                self.go(s, "retire", {})

    def may_retire(self, sample: PeopleRecord) -> bool:
        home = self.homes["sample"]
        return home is not None and home.source == sample.source and home.rules.retire

    def stays(self, where: str, sample: PeopleRecord, why: str) -> None:
        name, position = sample.values["sample_name"], sample.values.get("puck_pos")
        said = f"{name} is not in this puck's list, but stays at position {position}: {why}"
        self.say("warning", where, said)

    def settle(self) -> None:
        """Leave the pucks in order when rows with errors are left out: a sample is not
        retired for a row that is not saved, and no two samples get one position."""
        pucks = {p.name: p.where for p in self.pucks}
        places = {
            s.id: (self.rules.puck(s.values.get("puck_name")), s.values.get("puck_pos"))
            for s in self.samples
        }
        again = True
        while again:
            again = False
            doubtful = {place for at, place in self.at.items() if at in self.bad}
            for item in [i for i in self.items if i.action == "retire"]:
                if places[item.id] in doubtful:
                    self.items.remove(item)
                    self.leaving.discard(item.id)
                    sample = next(s for s in self.samples if s.id == item.id)
                    puck = pucks[places[item.id][0]]
                    self.stays(puck, sample, "the row at its position has an error")
                    again = True
            good = [i for i in self.items if i.where in self.at and i.where not in self.bad]
            saved = {i.id for i in good if i.id}
            held = {
                places[s.id]: s.values["sample_name"]
                for s in self.samples
                if s.id not in self.leaving and s.id not in saved and all(places[s.id])
            }
            for item in good:
                place = self.at[item.where]
                arrives = item.action == "create" or {"puck_name", "puck_pos"} & set(item.changes)
                if arrives and place in held:
                    said = f"position {place[1]} holds {held[place]}, which stays"
                    self.say("error", item.where, said, "sample_name", item.name)
                    again = True

    def go(self, sample: PeopleRecord, action: str, changes: dict) -> None:
        self.leaving.add(sample.id)
        name = sample.values["sample_name"]
        self.items.append(
            Item(kind="sample", id=sample.id, name=name, action=action, changes=changes)
        )

    def sample(self, where, row: SampleRow, record, puck_name: str, data: set[str]) -> None:
        project = self.project_names.get(record.values.get("project_id")) if record else None
        values = self.touched(row, record, lambda v: sample_row(v, project))

        def sample_name(text: str) -> str:
            if not re.fullmatch(self.rules.sample_name, text) or len(text) > 200:
                better = re.sub(r"[^A-Za-z0-9_]+", "_", text).strip("_")
                meant = better if re.fullmatch(self.rules.sample_name, better) else None
                hint = f": {meant}?" if meant else ""
                raise _Meant(f"{self.rules.sample_name_said}{hint}", meant)
            return text

        def mode(text: str) -> str:
            if text.lower() not in MODES:
                raise ValueError("not manual or auto")
            return MODES[text.lower()]

        checks = {
            "sample_name": sample_name,
            "experiment_mode": mode,
            "ligand": _ligand,
            "group_label": _short,
            "sample_priority": _priority,
            "conditions": _long,
            "comments": _long,
        }
        given = {"puck_name": puck_name, "puck_pos": str(row.position)}
        for field, check in checks.items():
            good, value = self.take(where, values, field, check)
            if good:
                given[field] = value
        if named := given.get("sample_name") or (record and record.values["sample_name"]):
            if named in self.names:
                said = f"{self.place(self.names[named])} has this name too"
                self.say("error", where, said, "sample_name", named)
            self.names.setdefault(named, where)
        if "comments" in given:
            given["comments"] = [given["comments"]] if given["comments"] else []
        self.unusual_ligand(where, given)
        good, name = self.take(where, values, "project_name", _short)
        if good and name is not None:
            given["project_id"] = self.find_project(where, name)
        elif where not in self.bad and (record is None or (good and self.known(row, record))):
            self.say("error", where, "a sample needs a project", "project_name")
        if given.get("experiment_mode") is None and record is None and where not in self.bad:
            given["experiment_mode"] = "manual"
            self.say("note", where, "no mode given: manual", "experiment_mode")
        if self.draft.session_id:
            planned = (record.values.get("session_ids") or []) if record else []
            if self.draft.session_id not in planned:
                given["session_ids"] = [*planned, self.draft.session_id]
        changes = (
            self.merge(where, row, record, given)
            if record is not None
            else {f: [None, v] for f, v in given.items() if not _same(v, None)}
        )
        if where in self.bad:
            return
        if record is not None and record.id in data and "sample_name" in changes:
            was = record.values["sample_name"]
            self.say("warning", where, f"renames {was}, which has data", "sample_name")
        shown = given.get("sample_name") or record.values["sample_name"]
        self.put(where, Sample, record, shown, changes)

    def find_project(self, where: str, name: str) -> str | None:
        """A project's id by the name a sample gives, or its row if it is to be made."""
        at = self.by_name.get(name) or self.old_names.get(name)
        if at is not None:
            if at in self.bad:
                self.say("error", where, "its project's row has a problem", "project_name", name)
                return None
            found = next((i.id for i in self.items if i.where == at), None)
            return found or f"new:{at}"
        named = [p.id for p in self.projects if p.values["project_name"] == name]
        if len(named) == 1:
            return named[0]
        if named:
            self.say(
                "error", where, "the group has several projects of this name", "project_name", name
            )
            return None
        known = {*self.by_name, *self.project_names.values()}
        close = difflib.get_close_matches(name, known, 1)
        hint = f". Did you mean {close[0]}?" if close else ""
        meant = close[0] if close else None
        self.say("error", where, f"no such project{hint}", "project_name", name, meant)
        return None

    # All of it

    def plan(self) -> Plan:
        self.rows = len(self.draft.projects)
        if self.draft.columns and self.draft.version is None:
            self.say("warning", "sheet", "it has no version, so it was read by its headings")
        for name in self.draft.ignored:
            self.say("warning", "sheet", f"not kept: {name}")
        for i, row in enumerate(self.draft.projects):
            self.project(i, row)
        names: dict[str, str] = {}
        for i, puck in enumerate(self.draft.pucks):
            self.puck(i, puck, names)
        self.settle()
        self.elsewhere()
        items = [i for i in self.items if i.where is None or i.where not in self.bad]
        saved = sum(i.where is not None for i in items)
        mentioned = {
            v for i in items for v in i.changes.get("project_id", []) if v in self.project_names
        }
        plan = Plan(
            fingerprint="",
            items=items,
            pucks=self.pucks,
            problems=self.problems,
            errors=sum(p.level == "error" for p in self.problems),
            left_out=self.rows - saved,
            names={i: self.project_names[i] for i in sorted(mentioned)},
            system=next((h.said for h in self.homes.values() if h), None),
        )
        said = json.dumps(plan.model_dump(), sort_keys=True, default=str)
        plan.fingerprint = hashlib.sha256(said.encode()).hexdigest()
        plan.waiting = self.waiting  # which goes down by itself, so it is not in the print
        return plan

    def elsewhere(self) -> None:
        """Warn of a sample's new name that another current sample of the group has."""
        others = {
            s.values["sample_name"]: s.values.get("puck_name")
            for s in self.samples
            if s.id not in self.used and s.id not in self.leaving
        }
        for i in self.items:
            new = i.where in self.at and (i.action == "create" or "sample_name" in i.changes)
            if new and i.name in others:
                there = f" in {others[i.name]}" if others[i.name] else ""
                said = f"the group has another current sample of this name{there}"
                self.say("warning", i.where, said, "sample_name", i.name)

    def place(self, where: str) -> str:
        _, p, k = where.split("/")
        puck = self.draft.pucks[int(p)]
        row = puck.samples[int(k)]
        column = self.draft.columns.get(puck.tab or "", {}).get("sample_name")
        if column and row.row:
            return f"{puck.tab}!{column}{row.row}"
        return f"position {row.position} of {_said(puck.name)}"


def _usual_axis(system: str | None, group: gemmi.SpaceGroup) -> bool:
    """Whether a monoclinic group's unique axis is b."""
    if system != "monoclinic":
        return True
    parts = group.hm.split()[1:]
    return len(parts) == 1 or (len(parts) == 3 and parts[1] != "1")


def _shown(value) -> str:
    if value in (None, []):
        return "nothing"
    if isinstance(value, list):
        return ", ".join(map(str, value))
    if isinstance(value, dict):
        return " ".join(f"{v:g}" for v in value.values())
    return _said(value)


def _kept(record: PeopleRecord, planner: _Planner) -> list[str]:
    """A record's values, as a row has them, that cannot be changed here."""
    out = []
    for field in type(record).fields_model.model_fields:
        if not planner.locked(record, field):
            continue
        if field == "unit_cell":
            out += CELL
        else:
            out.append("project_name" if field == "project_id" else field)
    return sorted(out)


class Entry:
    """Drafts checked and saved, and records given back as a sheet."""

    def __init__(self, hub, rules: Rules | None = None):
        self.hub = hub
        self.rules = rules or Rules()

    def check(self, group_id: str, draft: Draft) -> Plan:
        return self.hub._read(lambda tx: _plan(self.hub, tx, group_id, draft, self.rules)[0])

    def save(
        self,
        group_id: str,
        draft: Draft,
        fingerprint: str,
        *,
        by: dict,
        leave_out: bool = False,
        file: tuple[str, bytes] | None = None,
    ) -> Saved:
        """Save the plan that was checked, all of it or nothing. With errors in the
        draft, only if told to leave those rows out. `file` is the sheet the draft was
        read from, kept with what it did. Where the records live in another system, what
        is saved is the asking: it answers for each record by itself."""
        records = self.hub.records

        def body(tx: Tx) -> Saved:
            plan, _ = _plan(self.hub, tx, group_id, draft, self.rules)
            if plan.fingerprint != fingerprint:
                raise Conflict("this is no longer what was checked: check it again")
            if plan.errors and not leave_out:
                raise BadSettings(f"{plan.errors} problems: correct them, or leave those rows out")
            if plan.waiting:  # what this was checked against does not have them yet
                raise Conflict(
                    f"{plan.waiting} earlier changes still wait for {plan.system}: save this "
                    "once they are answered"
                )
            counts = Counter(f"{i.kind}s {i.action}" for i in plan.items if i.action != "same")
            if not counts:
                return Saved(plan=plan, upload_id=None)
            who, upload_id = by, None
            if file is not None:
                upload_id = new_id()
                who = by | {"sheet": upload_id}
                name, content = file
                tx.insert(
                    SheetUpload(
                        id=upload_id,
                        group_id=group_id,
                        at=self.hub.clock(),
                        by=by,
                        name=name,
                        sha256=hashlib.sha256(content).hexdigest(),
                        content=content,
                        counts=dict(counts),
                    )
                )
            made: dict[str, str] = {}
            asked = 0
            # Those that leave go first, so that no two samples hold a position at once
            order = {"retire": 0, "set_aside": 0}
            for item in sorted(plan.items, key=lambda i: order.get(i.action, 1)):
                values = {f: after for f, (_, after) in item.changes.items()}
                if str(values.get("project_id")).startswith("new:"):
                    values["project_id"] = made[values["project_id"][4:]]
                if item.action == "retire":
                    done = records.retire_in(tx, item.kind, item.id, True, by=who)
                elif item.action == "create":
                    values["group_id"] = group_id
                    done = records.create_in(tx, item.kind, values, by=who)
                    waits = isinstance(done, ChangeRequest)
                    made[item.where] = done.record_id if waits else done.id
                elif item.action in ("change", "set_aside"):
                    done = records.edit_in(tx, item.kind, item.id, values, by=who)
                else:
                    continue
                asked += isinstance(done, ChangeRequest)
            return Saved(plan=plan, asked=asked, upload_id=upload_id)

        return self.hub._write(body)

    def now(self, group_id: str, *, pucks: list[str] | None = None) -> Now:
        """The group's projects, and the current pucks named (all, if none is), as a draft
        to be changed. A puck the group does not have is left out."""
        taken = self.hub.clock()  # before the read, so that no change falls between

        def body(tx: Tx) -> Now:
            planner = _Planner(self.hub, tx, group_id, Draft(), self.rules)
            names = planner.project_names
            held: dict[str, dict[int, SampleRow]] = {}
            unplaced = []
            for s in planner.samples:
                puck, at = self.rules.puck(s.values.get("puck_name")), s.values.get("puck_pos")
                row = sample_row(s.values, names.get(s.values.get("project_id")))
                position = int(at) if re.fullmatch(r"[1-9]\d{0,2}", at or "") else 0
                there = held.setdefault(puck, {}) if puck else {}
                if puck and 1 <= position <= self.rules.positions and position not in there:
                    there[position] = SampleRow(id=s.id, position=position, values=row)
                else:
                    place = {k: s.values.get(k) for k in ("sample_name", "puck_name", "puck_pos")}
                    project = row["project_name"]
                    unplaced.append(Unplaced(sample_id=s.id, project_name=project, **place))
            rows = [Row(id=p.id, values=project_row(p.values)) for p in planner.projects]
            rows.sort(key=lambda r: r.values["project_name"].lower())
            fed = {r.id: _kept(r, planner) for r in (*planner.projects, *planner.samples)}
            fed = {i: fields for i, fields in fed.items() if fields}
            wanted = {self.rules.puck(p) for p in pucks} if pucks else held
            return Now(
                draft=Draft(
                    taken=taken,
                    group_id=group_id,
                    projects=rows,
                    pucks=[
                        Puck(name=name, samples=[there[n] for n in sorted(there)])
                        for name, there in sorted(held.items())
                        if name in wanted and there
                    ],
                ),
                kept=fed,
                keepers={
                    r.id: planner.keeper(r)
                    for r in (*planner.projects, *planner.samples)
                    if r.id in fed
                },
                waiting=planner.waiting,
                unplaced=unplaced,
                choices=sheet.CHOICES | {"spacegroup": sheet.SPACE_GROUPS},
                positions=self.rules.positions,
            )

        return self.hub._read(body)

    def download(self, group_id: str, *, pucks: list[str] | None = None) -> bytes:
        """The group's projects and the current pucks named (all, if none is) as a sheet."""
        taken = self.hub.clock()

        def body(tx: Tx) -> bytes:
            planner = _Planner(self.hub, tx, group_id, Draft(), self.rules)
            names = planner.project_names
            held: dict[str, list[dict]] = {}
            for s in planner.samples:
                puck, position = s.values.get("puck_name"), s.values.get("puck_pos")
                if puck and re.fullmatch(r"[1-9]\d{0,2}", position or ""):
                    row = sample_row(s.values, names.get(s.values.get("project_id")))
                    row |= {"puck_pos": position, "sample_id": s.id}
                    held.setdefault(puck, []).append(row)
            if pucks:
                if unknown := [p for p in pucks if p not in held]:
                    raise NotFound(f"the group has no puck {', '.join(unknown)}")
                held = {p: held[p] for p in pucks}
            rows = [project_row(p.values) | {"id": p.id} for p in planner.projects]
            rows.sort(key=lambda r: r["project_name"].lower())
            blank = max(0, 7 - len(held))
            return sheet.write(
                rows, sorted(held.items()), taken=taken, group_id=group_id, blank_pucks=blank
            )

        return self.hub._read(body)

    def uploads(self, group_id: str) -> list[SheetUpload]:
        """The sheets saved for a group, newest first."""
        return self.hub._read(
            lambda tx: tx.find(SheetUpload, {"group_id": group_id}, sort=[("id", DESCENDING)])
        )

    def upload(self, group_id: str, upload_id: str) -> SheetUpload:
        found = self.hub._read(lambda tx: tx.get(SheetUpload, upload_id))
        if found is None or found.group_id != group_id:
            raise NotFound(f"this group has no uploaded sheet {upload_id}")
        return found
