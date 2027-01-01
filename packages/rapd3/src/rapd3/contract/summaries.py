"""Each question's summary, as a versioned model (rapd3-result-summary.md 1 to 4).

Adding an optional field keeps a version. Renaming or removing a field, changing
its meaning or units, or adding a required field makes a new one. Old results
are never rewritten, so readers read every version they meet.

The same model checks a summary sent in progress (`job.progress`): there any
part may be missing, and only what is present is checked. The final summary
gets the full check, which on success needs every part.
"""

from typing import ClassVar, Literal

from pydantic import Field, ValidationInfo, model_validator

from rapd3.contract.base import Extras, Model, Sha256
from rapd3.contract.parts import (
    Cell,
    CellSymmetry,
    Negative,
    Processing,
    Resolution,
    Statistics,
    Treatment,
)

PARTIAL = {"partial": True}


def _is_partial(info: ValidationInfo) -> bool:
    return bool(info.context and info.context.get("partial"))


class Summary(Model):
    """What every summary has: a negative answer, if any, and program extras."""

    question: ClassVar[str]
    version: ClassVar[int]
    negative_reasons: ClassVar[frozenset[str]]
    required_on_success: ClassVar[tuple[str, ...]]

    negative: Negative | None = None
    extras: Extras = Field(default_factory=dict)

    @model_validator(mode="after")
    def _complete(self, info: ValidationInfo):
        if self.negative is not None and self.negative.reason not in self.negative_reasons:
            known = ", ".join(sorted(self.negative_reasons))
            raise ValueError(f"negative reason {self.negative.reason!r} is not one of {known}")
        if self.negative is None and not _is_partial(info):
            missing = [f for f in self.required_on_success if getattr(self, f) is None]
            if missing:
                raise ValueError(f"a successful summary has {', '.join(missing)}")
        return self

    @classmethod
    def name(cls) -> str:
        return f"{cls.question}/{cls.version}"


class Reduce1(Summary):
    """`reduce/1`: a reduction, ending with merged data (mxi, then mxi merge).

    A negative summary is filled as far as the job got: a dataset that indexed
    but would not integrate still has its cell.
    """

    question: ClassVar[str] = "reduce"
    version: ClassVar[int] = 1
    negative_reasons: ClassVar[frozenset[str]] = frozenset(
        {
            "no_diffraction",
            "too_few_spots",
            "could_not_index",
            "could_not_integrate",
            "too_few_reflections",
            "scaling_failed",
            "no_signal",
            "merge_failed",
        }
    )
    required_on_success: ClassVar[tuple[str, ...]] = (
        "statistics",
        "resolution",
        "cell_symmetry",
        "processing",
    )

    statistics: Statistics | None = None
    resolution: Resolution | None = None
    cell_symmetry: CellSymmetry | None = None
    processing: Processing | None = None
    anisotropic: Treatment | None = Field(
        None,
        description="the data cut by an anisotropic limit, beside the ordinary result above, "
        "whose figures the merged file has",
    )


class ModelUsed(Model):
    """The model placed, and how: a project's file, or the one another job's result gave,
    as a known structure found for the crystal (`assess/1`)."""

    sha256: Sha256
    project_id: str | None = Field(None, min_length=1, description="whose file it is")
    job_id: str | None = Field(None, min_length=1, description="or the job that gave it")
    file_name: str = Field(min_length=1)
    placement: Literal["rigid_body", "molecular_replacement"]
    program: str = Field(min_length=1)

    @model_validator(mode="after")
    def _one_source(self):
        if (self.project_id is None) == (self.job_id is None):
            raise ValueError("a model is a project's file or a job's, one of them")
        return self


class BeforeAfter(Model):
    before: float | None = None
    after: float | None = None


class Refinement(Model):
    r_work: BeforeAfter
    r_free: BeforeAfter
    rmsd_bonds: float | None = Field(None, ge=0, description="Å")
    rmsd_angles: float | None = Field(None, ge=0, description="degrees")
    d_high: float | None = Field(None, gt=0, description="Å")
    cycles: int | None = Field(None, ge=0)
    program: str = Field(min_length=1)
    version: str | None = None


class FreeSet(Model):
    """`reference`: a project's free set, copied and extended. `fresh`: the reduction's.

    With `fresh`, R-free is shown as "free set not matched to the model".
    """

    kind: Literal["reference", "fresh"]
    sha256: Sha256 | None = None
    project_id: str | None = None
    file_name: str | None = None
    copied: int | None = Field(
        None, ge=0, description="reflections whose flags were copied from the reference"
    )
    extended: int | None = Field(
        None, ge=0, description="reflections given new flags, usually beyond its resolution"
    )
    indexing: Literal["checked", "reindexed", "unchecked"] | None = Field(
        None,
        description="where the data allow another indexing: the reference's was checked "
        "against the data's intensities and kept, or changed, or could not be checked",
    )
    reindexed: str | None = Field(None, description="the reindexing applied, e.g. -h,-l,-k")

    @model_validator(mode="after")
    def _source(self):
        named = (self.sha256, self.project_id, self.file_name)
        if self.kind == "reference" and None in named:
            raise ValueError("a reference free set names its sha256, project and file")
        if self.kind == "fresh" and any(
            v is not None
            for v in (*named, self.copied, self.extended, self.indexing, self.reindexed)
        ):
            raise ValueError("a fresh free set names no file")
        return self


class Residue(Model):
    chain: str
    number: str = Field(description="sequence number with any insertion code, e.g. 42A")
    name: str
    distance: float = Field(ge=0, description="Å")


class Blob(Model):
    position: tuple[float, float, float] = Field(description="orthogonal Å")
    peak_sigma: float = Field(description="mFo–DFc")
    volume: float = Field(ge=0, description="Å³")
    score: float
    nearest: list[Residue] = Field(default_factory=list, max_length=3)


class FitLigand1(Summary):
    """`fit-ligand/1`: DIMPLE's figures and density. No verdict on binding."""

    question: ClassVar[str] = "fit-ligand"
    version: ClassVar[int] = 1
    negative_reasons: ClassVar[frozenset[str]] = frozenset(
        {"no_model", "cell_mismatch", "model_did_not_fit"}
    )
    required_on_success: ClassVar[tuple[str, ...]] = ("model", "refinement", "free_set")

    model: ModelUsed | None = None
    refinement: Refinement | None = None
    free_set: FreeSet | None = None
    blobs: list[Blob] = Field(default_factory=list, description="largest score first")

    @model_validator(mode="after")
    def _blob_order(self):
        scores = [b.score for b in self.blobs]
        if scores != sorted(scores, reverse=True):
            raise ValueError("blobs are ordered by score, largest first")
        return self


class SnapshotImage(Model):
    """One image of a snapshot: where it was taken and what it showed."""

    image: int = Field(ge=1, description="its number in the master file, from 1")
    omega: float = Field(description="the rotation at its start, degrees")
    width: float = Field(gt=0, description="its rotation, degrees")
    spots: int = Field(ge=0, description="strong spots found")
    indexed: int | None = Field(None, ge=0, description="of them, indexed by its wedge's lattice")


Bravais = Literal[
    "aP", "mP", "mC", "oP", "oC", "oI", "oF", "tP", "tI", "hP", "hR", "cP", "cI", "cF"
]


class LatticeChoice(Model):
    """A Bravais lattice the cell fits, in that lattice's conventional setting."""

    lattice: Bravais = Field(description="e.g. tP, oC, hR")
    cell: Cell
    distortion: float = Field(ge=0, description="degrees: how far the P1 cell is bent to fit it")


class Lattice(Model):
    """The crystal's lattice, from indexing: no space group, which needs intensities."""

    cell: Cell = Field(description="the refined cell, in P1 (reduced)")
    lattice: LatticeChoice = Field(description="the highest symmetry the cell fits")
    alternatives: list[LatticeChoice] = Field(
        default_factory=list, description="every other lattice it fits, highest symmetry first"
    )
    indexed_fraction: float = Field(ge=0, le=1, description="of the spots of the wedge it is from")
    from_images: list[int] = Field(
        min_length=1, description="the images indexed together to give it"
    )


class ResolutionEstimate(Model):
    d: float = Field(gt=0, description="Å")
    method: str = Field(min_length=1, description="how it was found, e.g. spot extent")


class CollectionPlan(Model):
    """One collection a strategy proposes, and what it is predicted to give."""

    start: float = Field(description="the rotation it starts at, degrees")
    range: float = Field(gt=0, description="degrees in all")
    oscillation: float = Field(gt=0, description="degrees an image")
    images: int = Field(ge=1)
    exposure: float = Field(gt=0, description="seconds an image")
    transmission: float = Field(ge=0, le=100, description="percent")
    distance: float = Field(gt=0, description="mm")
    time: float = Field(ge=0, description="seconds in all")
    d_cc_half: float | None = Field(None, gt=0, description="Å, where CC½ falls to 0.3")
    d_i_over_sigma: float | None = Field(None, gt=0, description="Å, where ⟨I/σ⟩ falls to 2")
    completeness: float | None = Field(None, ge=0, le=100, description="percent")
    anom_completeness: float | None = Field(None, ge=0, le=100, description="percent of pairs")
    multiplicity: float | None = Field(None, ge=0)
    limited_by: list[str] = Field(default_factory=list, description="what set it")
    notes: list[str] = Field(default_factory=list)


class Strategy(Model):
    """How to collect from the crystal, planned from the snapshot (ADR 0025)."""

    native: CollectionPlan
    anomalous: CollectionPlan
    point_group: str = Field(min_length=1, description="the symmetry the range is planned for")
    lattice: Bravais = Field(description="the lattice the images were integrated in")
    from_images: list[int] = Field(min_length=1, description="the images it was planned from")
    assumed_limits: list[str] = Field(
        default_factory=list,
        description="the beamline's limits that are guesses, not given by the site or given as "
        "guesses: with any, the plan is not one to collect by",
    )
    notes: list[str] = Field(default_factory=list)


class Characterise1(Summary):
    """`characterise/1`: what a snapshot shows of a crystal, before a run is collected.

    The spots and the lattice, and a strategy where one could be planned (ADR 0018,
    0025). A negative summary keeps what the job got, such as the spots.
    """

    question: ClassVar[str] = "characterise"
    version: ClassVar[int] = 1
    negative_reasons: ClassVar[frozenset[str]] = frozenset(
        {"no_diffraction", "too_few_spots", "could_not_index"}
    )
    required_on_success: ClassVar[tuple[str, ...]] = ("lattice",)

    images: list[SnapshotImage] = Field(default_factory=list, description="in the file's order")
    lattice: Lattice | None = None
    resolution_estimate: ResolutionEstimate | None = None
    mosaicity: float | None = Field(None, ge=0, description="degrees")
    angles_from: Literal["signal", "master"] | None = Field(
        None,
        description="signal: the collection's wedges as the sender gave them; master: the "
        "master file's angles, a two-image master read as a pair 90° apart",
    )
    strategy: Strategy | None = None
    strategy_missing: str | None = Field(None, description="why there is none, for a person")

    @model_validator(mode="after")
    def _planned_or_not(self):
        if self.strategy and self.strategy_missing:
            raise ValueError("a strategy is given, or why it is missing, not both")
        return self


class Candidate(Model):
    """A structure whose cell and symmetry are the crystal's, and how its intensities
    compare with the data's."""

    source: Literal["pdb", "own"] = Field(
        description="pdb: a PDB entry; own: a model refined on an earlier dataset of the group's"
    )
    entry: str | None = Field(None, description="the PDB entry's id, e.g. 1THW")
    job_id: str | None = Field(None, description="the job whose refined model it is")
    origin: str | None = Field(
        None, description="the PDB entry an own model began as, where rapd3 found it"
    )
    protein: str | None = Field(None, description="what the entry calls its largest molecule")
    group: str | None = Field(None, description="entries of the same molecules share one")
    space_group: str | None = Field(None, description="its own, Hermann–Mauguin")
    cell_difference: float | None = Field(
        None, ge=0, description="of the edge that differs most, a fraction"
    )
    correlation: float | None = Field(
        None, ge=-1, le=1, description="of the intensities, 10 to 3 Å, in the best indexing"
    )
    indexing: str | None = Field(None, description="the data's index as the entry's, e.g. h,k,l")
    problem: str | None = Field(None, description="why it was not compared")

    @model_validator(mode="after")
    def _named(self):
        if (self.entry is None) == (self.job_id is None) or (self.source == "pdb") != bool(
            self.entry
        ):
            raise ValueError("a pdb candidate names its entry, an own one its job")
        return self


class KnownStructure(Model):
    """A search for a structure already solved that is this crystal's (ADR 0030)."""

    looked_in: Literal["own", "table", "search"] = Field(
        description="own: the group's earlier results; table: the site's table of PDB cells; "
        "search: the PDB's search service, when the table could not be used"
    )
    table_date: str | None = Field(None, description="the PDB's list the table was made from")
    within: float | None = Field(None, gt=0, description="how far a cell's edge might differ")
    candidates: list[Candidate] = Field(default_factory=list, description="best first")
    chosen: int | None = Field(None, ge=0, description="its place in `candidates`, from 0")
    clear: bool | None = Field(
        None, description="whether the chosen one stands clear of every other molecule"
    )
    removed: list[str] = Field(
        default_factory=list, description="taken out of the chosen model, e.g. A 301 TLA"
    )
    waters_kept: bool | None = None

    @model_validator(mode="after")
    def _chosen(self):
        if self.chosen is not None and self.chosen >= len(self.candidates):
            raise ValueError("the chosen candidate is not in the list")
        return self


class Assess1(Summary):
    """`assess/1`: what the merged data say of the crystal beyond their statistics.

    So far whether it is a known structure. Twinning and anomalous signal are to be
    optional parts beside it.
    """

    question: ClassVar[str] = "assess"
    version: ClassVar[int] = 1
    negative_reasons: ClassVar[frozenset[str]] = frozenset(
        {"no_known_structure", "too_few_reflections"}
    )
    required_on_success: ClassVar[tuple[str, ...]] = ("known_structure",)

    known_structure: KnownStructure | None = None


class DrawnPicture(Model):
    """One picture of a fit: the label its file has, and what it is of."""

    label: str = Field(min_length=1)
    site: int = Field(ge=1, description="in the order of the fit's blobs, from 1")
    view: int = Field(ge=1)


class PictureFit1(Summary):
    """`picture-fit/1`: pictures of a fit's largest sites in their maps (ADR 0028)."""

    question: ClassVar[str] = "picture-fit"
    version: ClassVar[int] = 1
    negative_reasons: ClassVar[frozenset[str]] = frozenset()
    required_on_success: ClassVar[tuple[str, ...]] = ("pictures",)

    pictures: list[DrawnPicture] | None = Field(None, min_length=1)
    not_drawn: int = Field(0, ge=0, description="how many were wanted and could not be drawn")


SUMMARIES: dict[str, type[Summary]] = {
    c.name(): c for c in (Reduce1, FitLigand1, Characterise1, Assess1, PictureFit1)
}


def summary_model(name: str) -> type[Summary]:
    """The model for a summary version such as "reduce/1"."""
    try:
        return SUMMARIES[name]
    except KeyError:
        raise ValueError(f"no summary {name!r}; known: {', '.join(sorted(SUMMARIES))}") from None


def validate_summary(name: str, data: dict, *, partial: bool = False) -> Summary:
    """Check a summary as the hub does: fully when a job finishes, by type mid-job."""
    return summary_model(name).model_validate(data, context=PARTIAL if partial else None)
