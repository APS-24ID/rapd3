"""Display blocks: a small fixed set of presentation types (rapd3-result-summary.md 7).

Blocks are presentation only. Anything a later step, a ranking rule or a search
needs is in the summary or a file role. A new type is a contract release. A
reader that meets a type it does not know shows the title and "cannot display
this block", and carries on.
"""

from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, model_validator

from rapd3.contract.base import Model, canonical_json

BLOCKS_LIMIT = 256 * 1024  # all blocks of one result, as canonical JSON; a site may set it
TEXT_LIMIT = 16 * 1024
POINTS_LIMIT = 5000  # marked on one image, in all its groups

Scalar = str | int | float | bool | None


class Block(Model):
    title: str = Field(min_length=1)
    version: Literal[1] = 1


class Item(Model):
    label: str = Field(min_length=1)
    value: Scalar
    unit: str | None = None


class KeyValue(Block):
    type: Literal["keyvalue"] = "keyvalue"
    items: list[Item]


class Column(Model):
    label: str = Field(min_length=1)
    unit: str | None = None


class Table(Block):
    type: Literal["table"] = "table"
    columns: list[Column] = Field(min_length=1)
    rows: list[list[Scalar]]

    @model_validator(mode="after")
    def _widths(self):
        width = len(self.columns)
        bad = [i for i, row in enumerate(self.rows) if len(row) != width]
        if bad:
            raise ValueError(f"rows {bad[:5]} do not have {width} cells")
        return self


_SCRIPT_MARKS = ("<script", "javascript:")


def _scripts(value: Any) -> bool:
    if isinstance(value, str):
        lowered = value.lower()
        return any(m in lowered for m in _SCRIPT_MARKS)
    if isinstance(value, dict):
        return any(_scripts(k) or _scripts(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_scripts(v) for v in value)
    return False


class Figure(Model):
    """A Plotly figure as a plain object: data and layout, no scripts."""

    data: list[dict[str, Any]]
    layout: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _no_scripts(self):
        if _scripts(self.data) or _scripts(self.layout):
            raise ValueError("a plot holds no scripts")
        return self


class Plot(Block):
    type: Literal["plot"] = "plot"
    figure: Figure


# A place on a picture: x and y from its top left corner, as fractions of its width and height
Fraction = Annotated[float, Field(ge=0, le=1)]
Finite = Annotated[float, Field(allow_inf_nan=False)]


class Marks(Model):
    """Places on a picture under one name, such as the spots a program found."""

    label: str = Field(min_length=1)
    points: list[tuple[Fraction, Fraction]]


class Ring(Model):
    """A circle on a picture. Its centre may lie outside; its radius is a fraction of the
    picture's width."""

    label: str = Field(min_length=1)
    centre: tuple[Finite, Finite]
    radius: float = Field(gt=0, allow_inf_nan=False)


class Image(Block):
    """A file of the result, by role, or an `other` file by its label.

    `marks` and `rings` are drawn over the picture by the page, not into it, so a person
    can switch them off. Both came after version 1 was in use and may be left out: a
    reader that does not know them shows the picture alone.
    """

    type: Literal["image"] = "image"
    role: str = Field(min_length=1)
    label: str | None = None
    caption: str | None = None
    marks: list[Marks] = Field(default_factory=list)
    rings: list[Ring] = Field(default_factory=list)

    @model_validator(mode="after")
    def _label(self):
        if self.role == "other" and not self.label:
            raise ValueError("an image of an `other` file names its label")
        if (n := sum(len(m.points) for m in self.marks)) > POINTS_LIMIT:
            raise ValueError(f"{n} points are marked, over the limit of {POINTS_LIMIT}")
        return self


class Text(Block):
    """Short plain text: a log tail, a warning."""

    type: Literal["text"] = "text"
    text: str = Field(max_length=TEXT_LIMIT)


class Viewer3d(Block):
    type: Literal["viewer3d"] = "viewer3d"
    model_role: Literal["model"] = "model"
    map_role: Literal["map_coefficients"] = "map_coefficients"


DisplayBlock = Annotated[
    KeyValue | Table | Plot | Image | Text | Viewer3d, Field(discriminator="type")
]
_BLOCKS = TypeAdapter(list[DisplayBlock])
TYPES = frozenset({"keyvalue", "table", "plot", "image", "text", "viewer3d"})


def validate_blocks(blocks: list[dict], *, limit: int = BLOCKS_LIMIT) -> list[Block]:
    """Check a result's blocks: each against its type, and all of them against the limit."""
    checked = _BLOCKS.validate_python(blocks)
    size = len(canonical_json([b.to_json() for b in checked]))
    if size > limit:
        raise ValueError(f"display blocks take {size} bytes, over the limit of {limit}")
    return checked
