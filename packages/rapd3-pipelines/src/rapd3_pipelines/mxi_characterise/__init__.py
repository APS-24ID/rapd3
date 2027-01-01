"""`mxi-characterise`: what a snapshot shows of a crystal (question `characterise`).

A snapshot is one or two narrow wedges taken before a run (ADR 0018). Each wedge is
imported at the angles the collection used (`wedges`, from the sender through the
planner rule; the master's own when absent), its spots found, and indexed on its
own: on today's pairs mxi indexes the first image of each well and the two together
unreliably, so the lattice is the one of the wedge that indexes the most spots. The
lattice's Bravais type and alternatives come from the cell's metric symmetry; no
space group, which needs intensities.

With a lattice, DIALS integrates the images and rapd3-strategy plans a collection from
them (ADR 0025), where both are installed. `strategy_missing` says why there is no plan;
the lattice stands without one.

Each wedge's first image is shown as a picture, its spots and resolution rings marked
(`pictures`), also when the answer is negative: that is when seeing the image matters most.

The crystal saying no (no spots, too few, no lattice) ends the job `negative` with
the images' spots kept; mxi crashing or the images unreadable ends it `failed`.
"""

import json
import re
from pathlib import Path
from typing import ClassVar, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from rapd3.runner.pipeline import Context, Failed, Negative, OutFile, Output
from rapd3.runner.programs import ProgramError
from rapd3_pipelines import plots
from rapd3_pipelines.mxi_characterise import pictures
from rapd3_pipelines.mxi_characterise import strategy as planning
from rapd3_pipelines.mxi_characterise import summary as s
from rapd3_pipelines.mxi_characterise.wedges import (
    NoAngles,
    Wedge,
    experiment_list,
    from_master,
    image_numbers,
)
from rapd3_pipelines.mxi_reduce import GPU_BITS, frame_bits
from rapd3_pipelines.wrappers.dials import Dials, DialsError
from rapd3_pipelines.wrappers.mxi import Mxi, MxiError, read_summary

NOT_A_SCAN = re.compile(r"not a rotation scan", re.I)
UNREADABLE = re.compile(r"could(?: not)? be read|cannot be read|could not (?:open|read)", re.I)


Limit = Literal[
    "distance_limits",
    "min_exposure",
    "max_speed",
    "min_transmission",
    "min_oscillation",
    "max_time",
]


class Hardware(BaseModel):
    """The beamline's limits, which a plan keeps to. One left out is rapd3-strategy's
    own guess; one named in `guessed` is used, but is the site's guess. The summary
    names both (`assumed_limits`)."""

    model_config = ConfigDict(extra="forbid")

    distance_limits: tuple[float, float] | None = Field(None, description="mm, least and most")
    min_exposure: float | None = Field(None, gt=0, description="seconds an image")
    max_speed: float | None = Field(None, gt=0, description="the goniometer's, degrees a second")
    min_transmission: float | None = Field(None, gt=0, le=100, description="percent")
    min_oscillation: float | None = Field(None, gt=0, description="degrees an image")
    max_time: float | None = Field(None, ge=0, description="seconds a collection; 0 for no limit")
    guessed: list[Limit] = Field(
        default_factory=list, description="the limits given here that nobody has confirmed"
    )

    def confirmed(self) -> set[str]:
        """The limits given as the beamline's own."""
        return self.model_dump(exclude_none=True).keys() - {"guessed", *self.guessed}


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gpu: bool | None = Field(
        None, description="the GPU for spot finding; unset, the worker's own finding"
    )
    wedges: list[Wedge] | None = Field(
        None, description="the angles the collection used, in the file's order (ADR 0018)"
    )
    exposure: float | None = Field(None, gt=0, description="seconds an image, for the strategy")
    transmission: float | None = Field(None, ge=0, le=100, description="percent, likewise")
    cell: list[float] | None = Field(
        None, min_length=6, max_length=6, description="the known cell: a, b, c, α, β, γ"
    )
    space_group: str | None = Field(None, description="the known space group, with the cell")
    min_spots: int = Field(20, ge=1, description="the fewest spots a wedge is indexed from")
    max_cells: list[float] = Field(
        [150.0, 200.0, 300.0],
        description="longest cell edges (Å) to index again with when mxi's own guess, from "
        "the spots' spacing, indexes under good_fraction: it can fall short of the cell",
    )
    good_fraction: float = Field(0.9, gt=0, le=1, description="a fraction indexed to stop at")
    min_fraction: float = Field(
        0.5, gt=0, le=1, description="the least fraction of its wedge's spots a lattice indexes"
    )
    strategy: bool = Field(True, description="plan a collection, where DIALS can integrate")
    pictures: bool = Field(True, description="show each wedge's first image, its spots marked")
    beam_centre: tuple[float, float] | None = Field(
        None,
        description="where the beam meets the detector for the strategy, mm along its fast and "
        "slow axes; unset, the image file's, which two thin wedges need right to within 0.2 mm",
    )
    hardware: Hardware | None = Field(None, description="the beamline's limits, for the strategy")

    @staticmethod
    def hardware_names() -> list[str]:
        return list(get_args(Limit))


class MxiCharacterise:
    name: ClassVar[str] = "mxi-characterise"
    version: ClassVar[str] = "1.4.0"
    question: ClassVar[str] = "characterise"
    summary_version: ClassVar[str] = "characterise/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = (Mxi,)
    uses_gpu: ClassVar[bool] = True

    def run(self, ctx: Context) -> Output:
        st: Settings = ctx.settings
        d = ctx.dataset
        gpu = ctx.gpu if st.gpu is None else st.gpu
        if gpu and (frame_bits(d.master) or 0) > GPU_BITS:
            gpu = False
        mxi = Mxi(ctx.runner, threads=ctx.threads)
        if problem := mxi.check_version():
            raise Failed("mxi", problem)

        def log() -> list[OutFile]:
            return [OutFile("log", write_log(ctx), "text")]

        def failed(error: MxiError):
            if error.crashed or UNREADABLE.search(error.reason) or error.step != "index":
                raise Failed(f"mxi {error.step}", error.reason) from None

        try:
            imported = mxi.import_(d.master, d.first, d.last, output="imported.expt")
        except MxiError as error:
            imported = self._import_one_image(ctx, st, error)
        listed = json.loads(imported.read_text())
        wedges, angles_from = st.wedges, "signal"
        if not wedges:
            try:
                wedges = from_master(listed["scan"][0]["properties"]["oscillation"])
            except (NoAngles, KeyError, IndexError) as error:
                raise Failed("inputs", str(error)) from None
            angles_from = "master"
        count = d.last - d.first + 1
        if sum(w.images for w in wedges) != count:
            raise Failed(
                "inputs",
                f"the wedges hold {sum(w.images for w in wedges)} images, the dataset {count}",
            )
        numbers = image_numbers(wedges, d.first)

        spots: dict[int, int] = {}
        strong: list[Path] = []
        for k in range(len(wedges)):
            listing = ctx.workdir / f"wedge{k}.expt"
            listing.write_text(json.dumps(experiment_list(listed, wedges, k, d.first)))
            try:
                strong.append(mxi.find(listing, gpu=gpu, output=f"strong{k}.rflx"))
            except MxiError as error:
                raise Failed("mxi find", error.reason) from None
            spots |= s.by_image(strong[k])[0]

        def summary(indexed=None, **parts) -> dict:
            out = {"images": s.images(wedges, d.first, spots, indexed), "angles_from": angles_from}
            return out | {k: v for k, v in parts.items() if v is not None}

        settled: dict[int, Path] = {}  # by wedge, the indexing whose spots are counted

        def shown(refined: set[int]) -> tuple[list[OutFile], list[dict]]:
            if not st.pictures:
                return [], []
            return pictures.draw(
                d.master, ctx.workdir, wedges, numbers, strong, settled, refined, st.beam_centre
            )

        def negative(reason: str, message: str, indexed=None) -> Negative:
            files, blocks = shown(set())
            return Negative(
                reason,
                message,
                summary(indexed),
                files=[*log(), *files],
                blocks=plots.gather(*(lambda b=b: b for b in blocks)),
            )

        ctx.progress("find", summary())
        if sum(spots.values()) == 0:
            raise negative("no_diffraction", "mxi find found no spots on any image.")

        tried: list[tuple[int, dict, dict[int, int]]] = []  # wedge, index summary, by image
        reasons = []
        longer: dict[int, tuple[float, float, float]] = {}  # a wedge that needed longer cells
        for k, path in enumerate(strong):
            if sum(spots.get(n, 0) for n in numbers[k]) < st.min_spots:
                continue
            best, needed, fractions = None, None, {}
            for max_cell in (None, *st.max_cells):
                name = f"indexed{k}.rflx" if max_cell is None else f"indexed{k}-{max_cell:g}.rflx"
                try:
                    indexed = mxi.index(
                        path,
                        cell=st.cell,
                        space_group=st.space_group,
                        max_cell=max_cell,
                        output=name,
                    )
                except MxiError as error:
                    failed(error)
                    reasons.append(f"wedge {k + 1}: {error.reason}")
                    continue
                step = next(
                    (x for x in reversed(read_summary(indexed)) if x.get("program") == "mxi_index"),
                    {},
                )
                fractions[max_cell] = step.get("indexed_fraction") or 0
                if best is None or (step.get("indexed") or 0) > (best[1].get("indexed") or 0):
                    best, needed = (k, step, s.by_image(indexed)[1]), max_cell
                    settled[k] = indexed
                if (step.get("indexed_fraction") or 0) >= st.good_fraction or st.cell:
                    break
            if best is not None:
                tried.append(best)
                before = fractions.get(None, 0)
                if needed is not None and before < st.min_fraction <= fractions[needed]:
                    longer[k] = (needed, before, fractions[needed])
        reasons = reasons if not tried else []
        good = [t for t in tried if (t[1].get("indexed_fraction") or 0) >= st.min_fraction]
        if tried and not good:
            fraction = max(t[1].get("indexed_fraction") or 0 for t in tried)
            reasons = [
                f"the best lattice indexed {fraction:.0%} of its wedge's spots, under the "
                f"{st.min_fraction:.0%} a lattice needs"
            ]
        counted = {n: found.get(n, 0) for k, _, found in tried for n in numbers[k]}
        tried = good

        if not tried:
            if not reasons:
                raise negative(
                    "too_few_spots", f"No wedge has the {st.min_spots} spots indexing needs."
                )
            raise negative("could_not_index", "; ".join(reasons), counted)

        indexed = counted
        k, step, _ = max(tried, key=lambda t: (t[1].get("indexed") or 0, -t[0]))
        lattice = s.lattice(step, numbers[k])
        if lattice is None:
            raise negative("could_not_index", "mxi index gave no cell.", indexed)
        found = {"lattice": lattice, "resolution_estimate": s.resolution_estimate(step)}
        if st.strategy:
            ctx.progress("index", summary(indexed, **found))  # shown while the rest is made
        files, images = shown({t[0] for t in tried})
        blocks = s.blocks(strong, wedges, numbers, longer, images)
        if not st.strategy:
            return Output(summary=summary(indexed, **found), blocks=blocks, files=[*log(), *files])
        planned = planning.plan(ctx, st, wedges, spots, step["cell"])
        found |= {"strategy": planned.strategy, "strategy_missing": planned.missing}
        return Output(
            summary=summary(indexed, **found),
            blocks=blocks,
            files=[OutFile("log", write_log(ctx, planned.logs), "text"), *files],
        )

    def _import_one_image(self, ctx: Context, st: Settings, error: MxiError) -> Path:
        """mxi refuses a master of one image, which has no rotation to read. DIALS's
        import, told the rotation, writes the same list, which mxi goes on from."""
        failed = Failed("mxi import", error.reason)
        d = ctx.dataset
        if not (NOT_A_SCAN.search(error.reason) and st.wedges and d.first == d.last):
            raise failed from None
        dials = Dials(ctx.runner, folder=ctx.workdir, threads=ctx.threads)
        if dials.version is None:
            raise Failed(
                "mxi import",
                f"{error.reason}; a snapshot of one image needs DIALS, which is not installed",
            ) from None
        try:
            planning.import_wedge(dials, d.master, st.wedges[0], [d.first, d.last], "imported.expt")
        except (DialsError, ProgramError) as other:
            raise Failed("dials import", str(other)) from None
        return ctx.workdir / "imported.expt"


def write_log(ctx: Context, more: list[tuple[str, Path]] = ()) -> Path:
    """Every mxi step's log, in the order the steps ran, then `more`, as one UTF-8 file."""
    log = ctx.workdir / "mxi.log"
    parts = []
    for call in ctx.runner.calls:
        path = Path(call.log)
        if call.name == "mxi" and path.is_file():
            parts.append(f"==== {' '.join(call.command[1:2])} {path.name}\n")
            parts.append(path.read_text(errors="replace"))
    for title, path in more:
        parts.append(f"==== {title}\n")
        parts.append(path.read_text(errors="replace"))
    log.write_text("".join(parts))
    return log
