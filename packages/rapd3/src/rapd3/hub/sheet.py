"""The sample sheet: NE-CAT's workbook of projects, pucks and samples, read into a
draft and written from records (sample sheet note, `docs/research/rapd3-sample-sheet.md`).

A `Draft` is what someone means to save: rows of projects, and pucks with their
samples. A sheet gives one and so does the website's grid; `entry.py` checks and
saves it. Reading a sheet judges nothing but the file itself. Three versions of the
sheet are read, 1.0.0, 1.2 and 1.3: columns are found by their headings, so an
older sheet is one without the newer columns, whose fields are then not given.

A cell Excel has changed by itself, such as a name turned into a date, is kept as a
`Spoilt` value, so that it is reported rather than saved or taken as blank.
"""

import io
import re
import zipfile
from datetime import date, datetime, time
from typing import Literal

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill, Protection
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, ConfigDict, Field

from rapd3.hub.errors import BadSettings
from rapd3.ids import is_id

VERSION = "1.3"
READS = ("1.0.0", "1.2", "1.3")
TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

LARGEST = 5_000_000  # bytes of a sheet
UNPACKED = 60_000_000  # and of its parts, unpacked
ROWS, COLUMNS = 2000, 60  # as far as a tab is read
POSITIONS = 16  # in a puck

CELL = tuple(f"unit_cell.{k}" for k in ("a", "b", "c", "alpha", "beta", "gamma"))
PROJECT = (
    ("project_name", 24),
    ("collection_type", 14),
    ("structure_solution_type", 21),
    ("collection_strategy", 21),
    ("collection_energy", 16),
    ("element", 8),
    ("min_res", 8),
    ("required_res", 12),
    (None, 4),
    ("spacegroup", 11),
    *((k, 14) for k in CELL),
    ("ligand", 8),
    ("pdbs", 30),
    ("protein_seq", 40),
    ("comments", 50),
)
SAMPLE = (
    ("puck_name", 14),
    ("puck_pos", 9),
    ("sample_name", 20),
    ("experiment_mode", 16),
    ("project_name", 24),
    ("ligand", 12),
    ("group_label", 14),
    ("sample_priority", 14),
    ("conditions", 30),
    ("comments", 30),
)
PROJECT_FIELDS = tuple(name for name, _ in PROJECT if name)
SAMPLE_FIELDS = tuple(name for name, _ in SAMPLE if name not in ("puck_name", "puck_pos"))
# Typed as text, so that Excel leaves 1E10, 3-4 and 004 alone
TEXT = {"project_name", "puck_name", "sample_name", "ligand", "pdbs", "group_label"}
TEXT |= {"protein_seq", "conditions", "comments"}

LISTS = "Sheet2"  # the hidden tab of choices, where the version is, in A3
GUIDE = "Help"
ABOUT = "rapd3"  # the hidden tab of a sheet downloaded from rapd3
ID_COLUMN = 27  # AA: a project's id, out of sight of the columns people fill in
CHOICES = {
    "collection_type": ("Native", "Anomalous"),
    "collection_strategy": ("Single point", "Multiple point"),
    "experiment_mode": ("manual", "auto"),
    "structure_solution_type": ("MR", "SAD"),
}
_GROUPS = """P1 C2 P2 P21 F222 I222 I212121 C222 C2221 P222 P2221 P21212 P212121
    I4 I41 I422 I4122 P4 P41 P42 P43 P422 P4212 P4122 P4322 P42212 P4222 P41212 P43212
    P3 P31 P32 P312 P3112 P3212 P321 P3121 P3221 P6 P61 P65 P62 P64 P63
    P622 P6122 P6522 P6222 P6422 P6322 R3 R32
    F23 F432 F4132 I23 I213 I432 I4132 P23 P213 P432 P4232 P4332 P4132"""
SPACE_GROUPS = _GROUPS.split()

HELP = """Fill in the Projects tab first, then a tab for each puck.
Projects: only project_name is needed. Give each project a name of its own.
Energy is in eV, from 6000 to 20000; resolutions and cell lengths are in Å.
min_res: the poorest diffraction worth collecting automatically.
required_res: once a sample reaches it, the project's remaining samples are skipped.
ligand: its 3 letter code, as in the PDB. pdbs: PDB codes, with commas between.
protein_seq: one letter codes, with a comma between chains.
Puck tabs: type the puck's name in A2; the rest of the column fills itself in.
For a position with nothing in it, leave sample_name blank or type empty.
Every sample needs a name of its own (letters, digits and _), a project and a mode.
A sample's ligand, if given, is taken instead of its project's.
group_label: samples with the same label have data that belong together.
sample_priority: lower numbers come first and a blank counts as 0, so number all or none."""


class Spoilt(BaseModel):
    """A cell whose value is not what was typed, or cannot be read."""

    model_config = ConfigDict(extra="forbid")
    spoilt: str = Field(max_length=500, description="what is wrong with it")
    read: str = Field("", max_length=500, description="what it holds")


Cell = str | int | float | Spoilt | None


class Row(BaseModel):
    """One project or sample as given: a field left out is not given, and one that is
    None is blank."""

    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(None, description="the record it is, if known")
    row: int | None = Field(None, description="its row in the sheet, from 1")
    values: dict[str, Cell] = {}
    # field: whose value to take, where the sheet and rapd3 both changed it
    take: dict[str, Literal["mine", "theirs"]] = {}


class SampleRow(Row):
    position: int | None = Field(None, ge=1, description="in the puck")


class Puck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Cell = None
    tab: str | None = None
    filling: Literal["same", "new"] | None = Field(
        None,
        description="`same`: these are corrections to the puck's present samples; "
        "`new`: it has been filled again; none: as rapd3 suggests",
    )
    samples: list[SampleRow] = []
    keep: list[str] = Field([], description="ids of samples not to retire though not listed")


class Draft(BaseModel):
    """Projects, and pucks of samples, that someone means to save."""

    model_config = ConfigDict(extra="forbid")
    version: str | None = Field(None, description="of the sheet it was read from")
    taken: str | None = Field(
        None, description="when its values were taken from rapd3: a blank then means cleared"
    )
    group_id: str | None = Field(None, description="the group a downloaded sheet was for")
    session_id: str | None = Field(None, description="the session its samples are for")
    projects: list[Row] = Field([], max_length=ROWS)
    pucks: list[Puck] = Field([], max_length=200)
    columns: dict[str, dict[str, str]] = Field(
        {}, description="tab: field: its column, to name the cell of a problem"
    )
    ignored: list[str] = Field([], description="headings and tabs that rapd3 does not keep")


# Reading


def read(content: bytes) -> Draft:
    """The draft in a sheet. Refused (`BadSettings`) if it is not one rapd3 can read."""
    book = _open(content)
    names = [n for n in book.sheetnames if n not in (LISTS, GUIDE, ABOUT)]
    version = _version(book)
    draft = Draft(version=version)
    if ABOUT in book.sheetnames:
        about = {r[0].value: r[1].value for r in book[ABOUT].iter_rows(max_row=10, max_col=2) if r}
        draft.taken = _text(about.get("taken"))
        draft.group_id = _text(about.get("group_id"))
    for name in names:
        grid = _grid(book[name])
        head = _heading(grid)
        if head is None:
            draft.ignored.append(f"tab {name}")
            continue
        at, columns, unknown = head
        draft.columns[name] = {f: get_column_letter(i + 1) for i, f in columns.items()}
        draft.ignored += [f"{name}: {u}" for u in unknown]
        if "puck_pos" in columns.values():
            draft.pucks.append(_puck(name, grid[at + 1 :], columns, at + 2))
        else:
            draft.projects += _projects(grid[at + 1 :], columns, at + 2)
    if draft.taken is None:  # filled in elsewhere: its ids, if any, are not rapd3's
        for row in (*draft.projects, *(s for p in draft.pucks for s in p.samples)):
            row.id = None
    if not draft.columns:
        raise BadSettings("this is not a sample sheet: no tab has its headings")
    return draft


def _open(content: bytes):
    if len(content) > LARGEST:
        raise BadSettings(f"the sheet is larger than {LARGEST // 1_000_000} MB")
    if content[:4] == b"\xd0\xcf\x11\xe0":
        raise BadSettings("an old .xls file, or one with a password: save it as .xlsx without one")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if sum(i.file_size for i in z.infolist()) > UNPACKED or len(z.infolist()) > 2000:
                raise BadSettings("the sheet is too large once unpacked")
        # defusedxml, once installed, is what openpyxl reads with
        return load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
    except BadSettings:
        raise
    except Exception as error:  # whatever a broken file makes openpyxl raise
        raise BadSettings(f"not an .xlsx file that can be read: {error}") from None


def _version(book) -> str | None:
    if LISTS not in book.sheetnames:
        return None
    rows = list(book[LISTS].iter_rows(min_row=1, max_row=3, max_col=1, values_only=True))
    if len(rows) < 3 or not rows[1] or rows[1][0] != "version" or not rows[2]:
        return None
    found = _text(rows[2][0])
    if found not in READS and _number(found) > _number(VERSION):
        raise BadSettings(f"the sheet is version {found}; this rapd3 reads up to {VERSION}")
    return found


def _number(version: str | None) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version or "")[:2])


def _grid(tab) -> list[tuple]:
    try:
        tab.reset_dimensions()  # what the file says of its size may be wrong
        return [tuple(row) for row in tab.iter_rows(max_row=ROWS, max_col=COLUMNS)]
    except Exception as error:
        raise BadSettings(f"the tab {tab.title} cannot be read: {error}") from None


def _heading(grid) -> tuple[int, dict[int, str], list[str]] | None:
    """The row of headings: its place, the field of each column, and those unknown."""
    for at, row in enumerate(grid[:5]):
        found = {i: str(c.value).strip().lower() for i, c in enumerate(row) if _text(c.value)}
        said = set(found.values())
        if {"puck_pos", "sample_name"} <= said:
            known = {name for name, _ in SAMPLE} | {"sample_id"}
        elif "project_name" in said and "sample_name" not in said:
            known = set(PROJECT_FIELDS)
        else:
            continue
        columns, unknown = {}, []
        for i, name in found.items():
            if name in known and name not in columns.values():
                columns[i] = name
            elif i < ID_COLUMN - 2:  # what remote's downloads hide lies beyond
                unknown.append(str(row[i].value))
        return at, columns, unknown
    return None


def _projects(rows, columns, first: int) -> list[Row]:
    out = []
    for n, row in enumerate(rows, first):
        values = _values(row, columns)
        if not any(v is not None for v in values.values()):
            continue
        # Below the projects of a sheet that remote filled in, a checksum of them
        if values.get("project_name") == "SHA1 Hash":
            continue
        known = _text(_at(row, ID_COLUMN - 1))
        out.append(Row(row=n, values=values, id=known if known and is_id(known) else None))
    return out


def _puck(tab: str, rows, columns, first: int) -> Puck:
    where = {f: i for i, f in columns.items()}
    puck = Puck(tab=tab)
    if rows and "puck_name" in where:  # only the first: the others repeat it by formula
        puck.name = _read("puck_name", _cell(rows[0], where["puck_name"]))
    for n, row in enumerate(rows[: 4 * POSITIONS], first):
        position = _position(_at(row, where["puck_pos"]))
        values = _values(row, {i: f for i, f in columns.items() if f in SAMPLE_FIELDS})
        if position is None and not values.get("sample_name"):
            continue
        if values.get("project_name") == "0":  # what a formula makes of an empty cell
            values["project_name"] = None
        known = _text(_at(row, where["sample_id"])) if "sample_id" in where else None
        puck.samples.append(
            SampleRow(
                row=n,
                position=position,
                values=values,
                id=known if known and is_id(known) else None,
            )
        )
    return puck


def _position(value) -> int | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number >= 1 and number.is_integer() else None


def _cell(row, i: int):
    return row[i] if i < len(row) else None


def _at(row, i: int):
    cell = _cell(row, i)
    return None if cell is None else cell.value


def _values(row, columns: dict[int, str]) -> dict[str, Cell]:
    return {f: _read(f, _cell(row, i)) for i, f in columns.items()}


def _read(field: str, cell) -> Cell:
    value = None if cell is None else cell.value
    if value is None:
        return None
    if isinstance(value, datetime | date | time):
        shown = value.isoformat().removesuffix("T00:00:00")
        return Spoilt(spoilt="Excel turned this into a date; format the cell as text", read=shown)
    if isinstance(value, bool):
        return str(value).upper()
    if isinstance(value, int | float):
        whole = float(value).is_integer()
        shown = str(int(value)) if whole else str(value)
        if field == "pdbs":
            return Spoilt(
                spoilt="Excel turned a PDB code into a number; format the cell as text", read=shown
            )
        if field == "ligand" and not (whole and 100 <= value <= 999):
            return Spoilt(
                spoilt="Excel may have changed this ligand code; format the cell as text",
                read=shown,
            )
        return shown if field in TEXT else (int(value) if whole else value)
    text = str(value)
    if cell.data_type == "e":
        return Spoilt(spoilt="this cell holds an Excel error", read=text)
    return text if text.strip() else None


def _text(value) -> str | None:
    text = "" if value is None else str(value).strip()
    return text or None


# Writing


def write(
    projects: list[dict] = (),
    pucks: list[tuple[str, list[dict]]] = (),
    *,
    taken: str | None = None,
    group_id: str | None = None,
    blank_pucks: int = 7,
) -> bytes:
    """A sheet of version 1.3. `projects` and each puck's samples are rows of values by
    heading, with the record's `id`, and a sample's `puck_pos`."""
    book = Workbook()
    lists = _lists(book)
    _write_projects(book, projects, lists)
    names = {"projects", LISTS.lower(), ABOUT, GUIDE.lower()}
    for puck_name, samples in pucks:
        _write_puck(book, _tab_name(puck_name, names), puck_name, samples, lists)
    n = 0
    while n < blank_pucks and (n := n + 1):
        _write_puck(book, _tab_name(f"Puck{n}", names), None, [], lists)
    # A tab whose A2 is blank is passed over by the Authenticator's own importer
    guide = book.create_sheet(GUIDE, 1)
    guide["A1"] = f"Sample sheet, version {VERSION}"
    guide["A1"].font = Font(bold=True)
    for i, line in enumerate(HELP.splitlines(), 3):
        guide.cell(i, 1, line)
    guide.column_dimensions["A"].width = 100
    book.move_sheet(LISTS, len(book.sheetnames))
    book[LISTS].sheet_state = "hidden"
    if taken:
        about = book.create_sheet(ABOUT)
        for i, (key, value) in enumerate((("taken", taken), ("group_id", group_id)), 3):
            about.cell(i, 1, key)
            about.cell(i, 2, value)
        about.sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _lists(book) -> dict[str, str]:
    """The hidden tab of choices, as in the versions before; gives each one's cells."""
    import gemmi

    symbols = sorted(gemmi.Element(n).name for n in range(1, 119))
    tab = book.active
    tab.title = LISTS
    tab["A2"], tab["A3"] = "version", float(VERSION)
    where = {}
    columns = (
        ("collection_type", CHOICES["collection_type"]),
        ("collection_strategy", CHOICES["collection_strategy"]),
        ("element", symbols),
        ("experiment_mode", CHOICES["experiment_mode"]),
        ("structure_solution_type", CHOICES["structure_solution_type"]),
        ("spacegroup", SPACE_GROUPS),
    )
    for c, (name, choices) in enumerate(columns, 2):
        tab.cell(2, c, name)
        for r, choice in enumerate(choices, 3):
            tab.cell(r, c, choice)
        letter = get_column_letter(c)
        where[name] = f"{LISTS}!${letter}$3:${letter}${2 + len(choices)}"
    where["project_name"] = f"Projects!$A$3:$A${ROWS}"
    return where


def _tab_name(name: str, taken: set[str]) -> str:
    """A tab's name for a puck: one Excel allows, and no other tab has."""
    base = re.sub(r"[\[\]:*?/\\']", "_", name)[:26] or "Puck"
    found, n = base, 1
    while found.lower() in taken:
        n += 1
        found = f"{base}_{n}"
    taken.add(found.lower())
    return found


def _write_projects(book, projects, lists) -> None:
    tab = book.create_sheet("Projects", 0)
    title = PatternFill("solid", fgColor="D9D9D9")
    for first, last, text in ((2, 8, "Data Collection"), (10, 19, "Data Process")):
        tab.merge_cells(start_row=1, end_row=1, start_column=first, end_column=last)
        cell = tab.cell(1, first, f"{text} Related Information")
        cell.fill, cell.font = title, Font(bold=True)
        cell.alignment = Alignment(horizontal="center")
    for c, (name, width) in enumerate(PROJECT, 1):
        letter = get_column_letter(c)
        tab.column_dimensions[letter].width = width
        if name is None:
            continue
        tab.cell(2, c, name).fill = PatternFill("solid", fgColor="FFF2CC")
        cells = f"{letter}3:{letter}{ROWS}"
        if name in lists and name != "project_name":
            _validate(tab, cells, "list", lists[name], None, "Please choose one from the list.")
        elif name == "collection_energy":
            said = "Please enter an energy from 6000 to 20000 eV."
            _validate(tab, cells, "decimal", "6000", "20000", said)
        elif name in ("min_res", "required_res"):
            said = "Please enter a resolution in Å, such as 2.5."
            _validate(tab, cells, "decimal", "0.1", "100", said)
        for r in range(3, max(len(projects), 150) + 3):
            if name in TEXT:
                tab.cell(r, c).number_format = "@"
    for r, project in enumerate(projects, 3):
        _fill(tab, r, PROJECT, project)
        tab.cell(r, ID_COLUMN - 1, "record id:").font = Font(color="FFFFFF")
        tab.cell(r, ID_COLUMN, project["id"]).font = Font(color="FFFFFF")
    tab.freeze_panes = "B3"


def _write_puck(book, name: str, puck_name: str | None, samples, lists) -> None:
    tab = book.create_sheet(name)
    here = {int(s["puck_pos"]): s for s in samples}
    last = max([POSITIONS, *here]) + 1
    columns = (*SAMPLE, ("sample_id", 0))
    for c, (field, width) in enumerate(columns, 1):
        letter = get_column_letter(c)
        tab.cell(1, c, field).font = Font(bold=True)
        if width:
            tab.column_dimensions[letter].width = width
        else:
            tab.column_dimensions[letter].hidden = True
        cells = f"{letter}2:{letter}{last}"
        if field in lists:
            _validate(tab, cells, "list", lists[field], None, "Please choose one from the list.")
        elif field == "sample_priority":
            _validate(tab, cells, "whole", "1", "1000000", "Please enter a whole number from 1.")
        for r in range(2, last + 1):
            cell = tab.cell(r, c)
            cell.protection = Protection(locked=field == "puck_pos" or (c == 1 and r > 2))
            if field in TEXT and not (c == 1 and r > 2):
                cell.number_format = "@"
    _put(tab.cell(2, 1), puck_name)
    for position in range(1, last):
        r = position + 1
        if r > 2:
            tab.cell(r, 1, '=IF($A$2="","",$A$2)')
        tab.cell(r, 2, position)
        if position in here:
            _fill(tab, r, (*SAMPLE, ("sample_id", 0)), here[position], skip=2)
    tab.protection.sheet = True
    tab.protection.formatColumns = False
    tab.freeze_panes = "A2"


def _fill(tab, r: int, columns, row: dict, skip: int = 0) -> None:
    for c, (name, _) in enumerate(columns, 1):
        if c > skip and name and row.get(name) is not None:
            _put(tab.cell(r, c), row[name])


def _put(cell, value) -> None:
    """A value as it is: text that begins with = stays text, never a formula."""
    if isinstance(value, str):
        value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)
        cell.value = value
        cell.data_type = "s"
    elif value is not None:
        cell.value = value


def _validate(tab, cells: str, kind: str, first: str, second: str | None, said: str) -> None:
    rule = DataValidation(type=kind, formula1=first, formula2=second, allow_blank=True)
    if kind != "list":
        rule.operator = "between"
    rule.error, rule.errorTitle, rule.showErrorMessage = said, "Not a value for this column", True
    tab.add_data_validation(rule)
    rule.add(cells)
