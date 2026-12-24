"""The shared parts of summaries (rapd3-result-summary.md sections 1 and 3).

A new version of a shared part is a new version of every summary that uses it.
"""

from typing import Literal

from pydantic import Field, model_validator

from rapd3.contract.base import Model


class Shell(Model):
    """One resolution shell, or the overall, inner or outer figures.

    Named after PDBx/mmCIF `reflns` and `reflns_shell`.
    """

    d_res_low: float = Field(gt=0, description="Å")
    d_res_high: float = Field(gt=0, description="Å")
    number_obs: int | None = Field(None, ge=0)
    number_unique: int | None = Field(None, ge=0)
    percent_possible: float | None = Field(None, ge=0, le=100)
    percent_possible_ellipsoidal: float | None = Field(
        None, ge=0, le=100, description="of the reflections within an anisotropic limit"
    )
    multiplicity: float | None = Field(None, ge=0)
    mean_i_over_sigma: float | None = Field(None, description="after merging")
    r_merge: float | None = Field(None, ge=0, description="fraction")
    r_meas: float | None = Field(None, ge=0, description="fraction")
    r_pim: float | None = Field(None, ge=0, description="fraction")
    cc_half: float | None = Field(None, ge=-1, le=1)
    anom_percent_possible: float | None = Field(None, ge=0, le=100)
    anom_multiplicity: float | None = Field(None, ge=0)
    cc_anom: float | None = Field(None, ge=-1, le=1)
    anom_slope: float | None = None

    @model_validator(mode="after")
    def _limits(self):
        if self.d_res_low < self.d_res_high:
            raise ValueError("d_res_low is the lower resolution: it must be the larger number")
        return self


class Statistics(Model):
    overall: Shell
    inner: Shell
    outer: Shell
    shells: list[Shell] = Field(default_factory=list, description="low to high resolution")
    isa: float | None = Field(
        None,
        gt=0,
        description="ISa: the I/σ(I) the error model allows strong reflections, as "
        "intensity grows (Diederichs 2010); for σ'² = a²[σ² + (bI)²], 1/(a·b)",
    )

    @model_validator(mode="after")
    def _order(self):
        highs = [s.d_res_high for s in self.shells]
        if highs != sorted(highs, reverse=True):
            raise ValueError("shells run from low to high resolution")
        return self


class Rule(Model):
    """What set the resolution limit."""

    kind: Literal["cc_half", "i_over_sigma", "detector_edge", "requested", "program_default"]
    threshold: float | None = None
    program: str | None = None

    @model_validator(mode="after")
    def _complete(self):
        if self.kind in ("cc_half", "i_over_sigma") and self.threshold is None:
            raise ValueError(f"a {self.kind} rule gives its threshold")
        if self.kind == "program_default" and not self.program:
            raise ValueError("a program_default rule names the program")
        return self


class Estimate(Model):
    """Where a criterion falls to its threshold, e.g. CC½ to 0.3."""

    criterion: str
    threshold: float | None = None
    d: float | None = Field(None, gt=0, description="Å")


class AnisotropicLimit(Model):
    direction: tuple[float, float, float]
    d: float = Field(gt=0, description="Å")


class Resolution(Model):
    d_high: float = Field(gt=0, description="the limit used, Å")
    rule: Rule
    estimates: list[Estimate] = Field(default_factory=list)
    anisotropic: list[AnisotropicLimit] | None = None


class Treatment(Model):
    """The same integrated data, merged another way: its own cut and figures."""

    program: str = Field(min_length=1, description="e.g. STARANISO")
    version: str | None = None
    statistics: Statistics
    resolution: Resolution


class Value(Model):
    """A figure with its standard uncertainty."""

    value: float
    su: float | None = Field(None, ge=0)


class Cell(Model):
    a: Value
    b: Value
    c: Value
    alpha: Value
    beta: Value
    gamma: Value


class SpaceGroup(Model):
    number: int = Field(ge=1, le=230)
    symbol: str = Field(min_length=1, description="Hermann–Mauguin")


class Alternative(Model):
    space_group: SpaceGroup
    score: float | None = None


class CellSymmetry(Model):
    cell: Cell
    space_group: SpaceGroup = Field(description="in the setting of the merged file")
    reindex: str | None = None
    laue_group: str | None = None
    laue_confidence: float | None = Field(None, description="the program's own; not ranked")
    ambiguous_screw_axes: list[str] = Field(default_factory=list)
    alternatives: list[Alternative] = Field(default_factory=list, description="best first")
    pseudo_symmetry: str | None = None


class ImageRange(Model):
    first: int = Field(ge=1)
    last: int = Field(ge=1)
    count: int | None = Field(None, ge=0)

    @model_validator(mode="after")
    def _order(self):
        if self.last < self.first:
            raise ValueError("an image range runs from first to last")
        return self


class Rejected(Model):
    first: int = Field(ge=1)
    last: int = Field(ge=1)
    reason: str | None = None


class Mosaicity(Model):
    """Shown, never compared across programs: `definition` names its meaning."""

    value: float
    unit: str
    definition: str = Field(description="e.g. xds.reflecting_range_esd, dials.sigma_m")


class Refined(Model):
    refined: float
    header: float | None = None


class RefinedXY(Model):
    refined: tuple[float, float]
    header: tuple[float, float] | None = None


class Geometry(Model):
    """Each refined value beside the header value it started from."""

    distance: Refined | None = Field(None, description="mm")
    beam_centre: RefinedXY | None = Field(None, description="mm, NXmx frame")
    wavelength: Refined | None = Field(None, description="Å")


class Processing(Model):
    images_used: ImageRange | None = None
    images_rejected: list[Rejected] = Field(default_factory=list)
    fraction_indexed: float | None = Field(None, ge=0, le=1)
    mosaicity: Mosaicity | None = None
    geometry: Geometry | None = None
    wilson_b: float | None = Field(None, description="Å²")
    timing: dict[str, float] = Field(default_factory=dict, description="seconds for each step")


class Negative(Model):
    """The crystal said no. Each question lists its own reasons."""

    reason: str = Field(min_length=1)
    message: str = Field(min_length=1, description="a sentence for a person")


def shown_reason(reason: str, known: frozenset[str]) -> str:
    """A reason a reader does not know is shown as "other", with the message."""
    return reason if reason in known else "other"
