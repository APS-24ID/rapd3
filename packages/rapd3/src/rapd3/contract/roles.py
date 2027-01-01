"""File roles and their hand-over formats (rapd3-result-summary.md 3.6, 4 and 5; ADR 0008).

One format per role. Each role's definition includes its required columns and
labels, and the hub checks them when the job finishes: a required role that is
missing, or a file that is not in its role's format, makes the job `failed`.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import gemmi

# When a role is required: on every finished job, only on success, or never.
ALWAYS, ON_SUCCESS, NEVER = "always", "on_success", "never"


@dataclass(frozen=True)
class Role:
    name: str
    required: str
    format: str
    check: Callable[[Path], str | None] | None = None


def _mtz(path: Path) -> tuple[gemmi.Mtz | None, str | None]:
    try:
        return gemmi.read_mtz_file(str(path)), None
    except (RuntimeError, OSError, ValueError) as error:
        return None, f"not an MTZ file: {error}"


def _columns(mtz: gemmi.Mtz) -> dict[str, str]:
    return {c.label: c.type for c in mtz.columns}


def _missing(columns: dict[str, str], wanted: dict[str, str]) -> str | None:
    gone = [f"{label} ({kind})" for label, kind in wanted.items() if columns.get(label) != kind]
    return f"lacks column {', '.join(gone)}" if gone else None


def check_merged(path: Path) -> str | None:
    """Merged MTZ with a FreeR_flag column."""
    mtz, error = _mtz(path)
    if error:
        return error
    columns = _columns(mtz)
    if "M/ISYM" in columns or len(mtz.batches) > 0:
        return "is unmerged; the merged role takes merged data"
    return _missing(columns, {"FreeR_flag": "I"})


def check_unmerged(path: Path) -> str | None:
    """Unmerged, scaled, multi-record MTZ with batches."""
    mtz, error = _mtz(path)
    if error:
        return error
    if len(mtz.batches) == 0:
        return "has no batch headers; the unmerged role takes multi-record data"
    return _missing(_columns(mtz), {"M/ISYM": "Y", "BATCH": "B", "I": "J", "SIGI": "Q"})


def check_map_coefficients(path: Path) -> str | None:
    """MTZ with 2mFo–DFc (FWT, PHWT) and mFo–DFc (DELFWT, PHDELWT), as REFMAC writes them."""
    mtz, error = _mtz(path)
    if error:
        return error
    wanted = {"FWT": "F", "PHWT": "P", "DELFWT": "F", "PHDELWT": "P"}
    return _missing(_columns(mtz), wanted)


def check_model(path: Path) -> str | None:
    """mmCIF with atoms."""
    try:
        document = gemmi.cif.read(str(path))
    except (RuntimeError, OSError, ValueError) as error:
        return f"not mmCIF: {error}"
    if not any(block.find_mmcif_category("_atom_site.") for block in document):
        return "mmCIF with no _atom_site atoms"
    return None


def _text(path: Path) -> tuple[str | None, str | None]:
    try:
        return path.read_bytes().decode("utf-8"), None
    except UnicodeDecodeError as error:
        return None, f"not UTF-8 text: {error.reason} at byte {error.start}"


def check_log(path: Path) -> str | None:
    """UTF-8 text."""
    return _text(path)[1]


# A tag that fetches something from elsewhere: a self-contained page has none.
_FETCHES = re.compile(
    r"<(script|link|img|iframe)\b[^>]*\b(src|href)\s*=\s*[\"']?\s*(https?:)?//", re.I
)


def check_report(path: Path) -> str | None:
    """Self-contained HTML: UTF-8, and nothing fetched from elsewhere."""
    text, error = _text(path)
    if error:
        return error
    if "<html" not in text.lower():
        return "not HTML: no <html> element"
    found = _FETCHES.search(text)
    if found:
        return f"not self-contained: fetches {found.group(0)!r}"
    return None


def _roles(*roles: Role) -> dict[str, Role]:
    return {r.name: r for r in roles}


_COMMON = (
    Role("log", ALWAYS, "UTF-8 text", check_log),
    Role("report", NEVER, "self-contained HTML", check_report),
    Role("other", NEVER, "any, with a label"),
)

ROLES: dict[str, dict[str, Role]] = {
    "reduce": _roles(
        Role("merged", ON_SUCCESS, "MTZ with FreeR_flag", check_merged),
        Role("unmerged", ON_SUCCESS, "unmerged scaled multi-record MTZ", check_unmerged),
        Role("integrated", NEVER, "the program's integrated reflections"),
        *_COMMON,
    ),
    "fit-ligand": _roles(
        Role("model", ON_SUCCESS, "mmCIF", check_model),
        Role(
            "map_coefficients", ON_SUCCESS, "MTZ with 2mFo-DFc and mFo-DFc", check_map_coefficients
        ),
        *_COMMON,
    ),
    "characterise": _roles(*_COMMON),
    # A known structure's model, ready to be placed; other assessments have none.
    "assess": _roles(Role("model", NEVER, "mmCIF", check_model), *_COMMON),
    "picture-fit": _roles(*_COMMON),
}


def roles_for(question: str) -> dict[str, Role]:
    try:
        return ROLES[question]
    except KeyError:
        raise ValueError(f"no file roles for question {question!r}") from None


def missing_roles(question: str, outcome: str, present: set[str]) -> list[str]:
    """The required roles a finished job's result lacks."""
    wanted = {ALWAYS} | ({ON_SUCCESS} if outcome == "succeeded" else set())
    return sorted(
        r.name
        for r in roles_for(question).values()
        if r.required in wanted and r.name not in present
    )


def check_file(question: str, role: str, path: Path) -> str | None:
    """Whether a file is in its role's hand-over format; None if it is."""
    roles = roles_for(question)
    if role not in roles:
        return f"{question} has no file role {role!r}"
    check = roles[role].check
    return check(path) if check else None
