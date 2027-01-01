"""`rapd-integrate`: RAPD's own integration, with XDS, POINTLESS and AIMLESS (question
`reduce`), for comparison with the standard one.

It is the method of RAPD 2's `integrate`, written anew:

1. XDS finds and indexes spots; if it cannot, again with the first half of the images,
   then the first quarter, as crystals that slip or fade need.
2. It integrates to the detector's edge, and the data are cut at the last resolution
   shell where CORRECT finds CC½ significant.
3. It integrates once more to that limit, from the geometry and cell it refined. If the
   limit is worse than 4.5 Å there is too little to refine from, and only CORRECT, which
   scales, is run again.
4. POINTLESS finds the space group; AIMLESS merges what CORRECT scaled, without scaling
   it a second time, and the data are cut again where CC½ falls to 0.3 or the mean
   I/σ(I) to 1.5, whichever is the lower resolution.

The beamline's settings come from the master file. What RAPD 2 set for NE-CAT's EIGERs
and the file does not say is in `TUNING`.
"""

import re
import shutil
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.runner.pipeline import Context, Failed, Negative, OutFile, Output
from rapd3_pipelines.nxmx import GeometryError, link_images, read_geometry
from rapd3_pipelines.rapd_integrate import summary as s
from rapd3_pipelines.reduction import clean, no_signal, write_log
from rapd3_pipelines.wrappers import xds as x
from rapd3_pipelines.wrappers.ccp4 import Aimless, Ccp4Error, Ctruncate, Freerflag, Pointless
from rapd3_pipelines.wrappers.xds import Xds, XdsError, find_plugin

TUNING = [
    "MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT= 3",
    "SEPMIN= 4",
    "CLUSTER_RADIUS= 2",
    "MAX_CELL_AXIS_ERROR= 0.03",
    "MAX_CELL_ANGLE_ERROR= 2.0",
    "TEST_RESOLUTION_RANGE= 8.0 4.5",
    "MIN_RFL_Rmeas= 50",
    "MAX_FAC_Rmeas= 2.0",
    "VALUE_RANGE_FOR_TRUSTED_DETECTOR_PIXELS= 8000 30000",
    "NUMBER_OF_PROFILE_GRID_POINTS_ALONG_ALPHA/BETA= 13",
    "NUMBER_OF_PROFILE_GRID_POINTS_ALONG_GAMMA= 9",
    "REFINE(IDXREF)= BEAM AXIS ORIENTATION CELL",
    "REFINE(INTEGRATE)= BEAM ORIENTATION CELL",
    "REFINE(CORRECT)= POSITION DISTANCE BEAM ORIENTATION CELL AXIS",
]
# Spot sizes to start from, where INTEGRATE cannot work out its own.
SPOT_SIZE = [
    "REFLECTING_RANGE= 1.0",
    "REFLECTING_RANGE_E.S.D.= 0.10",
    "BEAM_DIVERGENCE= 0.9",
    "BEAM_DIVERGENCE_E.S.D.= 0.09",
]
LOW = 200.0  # Å: no low-resolution cut
FEWEST_SPOTS = 25  # below this no lattice can be told
REINTEGRATE_TO = 4.5  # Å: at a worse limit, only CORRECT is run again
WORSE_BY = 0.05  # Å: a second cut smaller than this is not worth making
I_OVER_SIGMA = 1.5

# Images or a plug-in that cannot be read: not the crystal's answer.
UNREADABLE = re.compile(
    r"cannot (?:open|read)(?! (?:xparm|spot)\.xds)|does not exist|\blib\b|licen[cs]e|memory", re.I
)
POOR_INDEXING = re.compile(r"insufficient percentage|solution is inaccurate", re.I)
SPOT_SIZE_FAILED = re.compile(r"spot size parameters", re.I)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cc_half_limit: float = Field(0.3, gt=0, lt=1, description="cut where CC½ falls to this")
    i_over_sigma_limit: float = Field(
        I_OVER_SIGMA, gt=0, description="or where the mean I/σ(I) does, if that is sooner"
    )
    d_min: float | None = Field(None, gt=0, description="a requested limit, Å; wins over both")
    space_group: str | None = Field(None, description="the known space group")
    cell: list[float] | None = Field(
        None, min_length=6, max_length=6, description="the known cell: a, b, c, α, β, γ"
    )
    free_fraction: float = Field(0.05, gt=0, lt=1, description="the FreeR test set's share")


class RapdIntegrate:
    name: ClassVar[str] = "rapd-integrate"
    version: ClassVar[str] = "1.1.0"
    question: ClassVar[str] = "reduce"
    summary_version: ClassVar[str] = "reduce/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = (Xds, Pointless, Aimless, Ctruncate, Freerflag)
    uses_gpu: ClassVar[bool] = False
    named_only: ClassVar[bool] = True
    time_limit_s: ClassVar[float] = 2 * 3600.0

    def run(self, ctx: Context) -> Output:
        return _Run(ctx).go()


class _Run:
    """One job: what it has found so far, and the steps in turn."""

    def __init__(self, ctx: Context):
        self.ctx, self.st = ctx, ctx.settings
        self.found = s.Found(images=(ctx.dataset.first, ctx.dataset.last), requested=self.st.d_min)
        self.spots: list[str] = []  # the images whose spots were indexed
        self.known: list[str] = []  # the space group and cell, once found to fit
        self.folder = ctx.workdir / "xds"
        self.folder.mkdir()
        self.xds = Xds(ctx.runner, self.folder, threads=ctx.threads)
        if self.xds.version is None:
            raise Failed("xds", "xds_par did not report its version")
        plugin = find_plugin()
        if plugin is None:
            raise Failed("xds", "there is no plug-in for XDS to read HDF5 images with")
        try:
            self.found.geometry = geometry = read_geometry(ctx.dataset.master)
        except (GeometryError, OSError) as error:
            raise Failed("images", f"the geometry could not be read: {error}") from None
        master = link_images(ctx.dataset.master, ctx.workdir / "images")
        template = f"../images/{master.name.replace('master', '??????')}"
        self.data = x.Data(geometry, template, *self.found.images, plugin).keywords() + TUNING

    # How it ends

    def log(self) -> OutFile:
        work = self.ctx.workdir
        parts = [(p.stem, p) for p in sorted(work.glob("xds.*.log"), key=_number)]
        parts += [
            (p.name, p)
            for step in ("IDXREF", "CORRECT")
            for p in sorted(self.folder.glob(f"{step}.*.LP"), key=_number)
        ]
        names = ("pointless", "aimless", "aimless_cut", "ctruncate", "freerflag")
        parts += [(n, work / f"{n}.log") for n in names]
        return OutFile("log", write_log(work, "rapd-integrate.log", parts), "text")

    def no(self, reason: str, message: str) -> Negative:
        summary = clean(self.found.summary(self.ctx))
        if reason == "no_signal":
            summary.pop("resolution", None)  # there is none to give
        return Negative(reason, message, summary, files=[self.log()])

    def tell(self, step: str) -> None:
        self.ctx.progress(step, clean(self.found.summary(self.ctx)))

    # The steps

    def go(self) -> Output:
        self.index()
        self.tell("index")
        self.integrate()
        self.tell("integrate")
        merged, unmerged = self.merge()
        self.tell("merge")
        files = self.finish(merged, unmerged)
        return Output(
            summary=self.found.summary(self.ctx),
            blocks=s.blocks(self.folder, self.ctx.workdir, was_cut=self.found.was_cut),
            files=files,
        )

    def index(self) -> None:
        first, last = self.found.images
        n = last - first + 1
        known = self._known_cell(self.st.cell)
        ranges = [(first, last)]
        ranges += [(first, first + n // k - 1) for k in (2, 4) if n // k >= 10]
        poor: tuple[int, int] | None = None  # images whose lattice took too few spots
        problem = ""
        for i, (a, b) in enumerate(ranges):
            spots = [f"SPOT_RANGE= {a} {b}"]
            steps = "XYCORR INIT COLSPOT" if i == 0 else "COLSPOT"
            try:
                self.xds.run(steps, self.data + spots + self._resolution(None))
            except XdsError as error:  # it stops, too, where it finds nothing
                self._stop_if_unreadable(error)
                problem = error.reason
            else:
                problem = ""
            found = x.spots_found(self.xds.report("COLSPOT"))
            if i == 0 and found == 0:
                raise self.no("no_diffraction", "XDS found no spots on any image.")
            if problem:
                raise self.no("too_few_spots", problem)
            if i == 0 and found is not None and found < FEWEST_SPOTS:
                raise self.no("too_few_spots", f"XDS found only {found} spots.")
            try:
                self.spots = spots
                self.xds.run("IDXREF", self.data + spots + known + self._resolution(None))
                break
            except XdsError as error:
                self._stop_if_unreadable(error)
                problem = error.reason
                if POOR_INDEXING.search(problem) and (self.folder / "XPARM.XDS").is_file():
                    poor = poor or (a, b)
        else:
            if poor is None:
                raise self.no("could_not_index", f"XDS could not index the spots: {problem}")
            # Few of the spots fit, but there is a lattice: RAPD goes on with it, and what
            # it integrates shows whether it was right.
            if poor != ranges[-1]:
                spots = [f"SPOT_RANGE= {poor[0]} {poor[1]}"]
                self._xds("COLSPOT", spots, no="too_few_spots")
                self.spots = spots
                self._idxref_poor(known)
        self.found.indexed = x.spots_indexed(self.xds.report("IDXREF"))
        if self.st.space_group and not self.st.cell:
            self._index_as_known()

    def _idxref_poor(self, keywords: list[str]) -> None:
        try:
            self.xds.run("IDXREF", self.data + self.spots + keywords + self._resolution(None))
        except XdsError as error:
            self._stop_if_unreadable(error)
            if not POOR_INDEXING.search(error.reason):
                raise self.no("could_not_index", error.reason) from None

    def _known_cell(self, cell: list[float] | None) -> list[str]:
        """The space group and cell for XDS, which takes neither without the other."""
        if not self.st.space_group or not cell:
            return []
        try:
            number = s.space_group(self.st.space_group)["number"]
        except ValueError:
            raise Failed("settings", f"no space group {self.st.space_group!r}") from None
        return [
            f"SPACE_GROUP_NUMBER= {number}",
            f"UNIT_CELL_CONSTANTS= {' '.join(f'{v:g}' for v in cell)}",
        ]

    def _index_as_known(self) -> None:
        """Index again in the space group given, with the cell found in its lattice."""
        try:
            wanted = x.bravais(self.st.space_group)
        except ValueError:
            raise Failed("settings", f"no space group {self.st.space_group!r}") from None
        fits = [v for v in x.lattices(self.xds.report("IDXREF")) if v["bravais"] == wanted]
        if not fits:
            raise self.no(
                "could_not_index",
                f"The lattice found does not fit {self.st.space_group}, which needs {wanted}.",
            )
        self.known = self._known_cell(fits[0]["cell"])
        self._idxref_poor(self.known)
        self.found.indexed = x.spots_indexed(self.xds.report("IDXREF")) or self.found.indexed

    def integrate(self) -> None:
        known = self.known or self._known_cell(self.st.cell)
        size: list[str] = []
        steps = "DEFPIX INTEGRATE CORRECT"
        try:
            self.xds.run(steps, self.data + known + self._resolution(self.st.d_min))
        except XdsError as error:
            if not SPOT_SIZE_FAILED.search(error.reason):
                raise self._ended(error) from None
            size = SPOT_SIZE
            keywords = self.data + known + size + self._resolution(self.st.d_min)
            self._xds(steps, keywords[len(self.data) :], no="could_not_integrate")
        self._read_correct()
        if self.st.d_min is not None:
            return
        shells = self.found.shells
        limit = x.significant_to(shells)
        if limit is None:
            raise self.no("no_signal", "No shell of the data has a significant CC½.")
        self.found.significant, self.found.edge = limit, shells[-1]["d_high"]
        cut = known + size + self._resolution(limit)
        if limit > REINTEGRATE_TO:
            steps = "CORRECT"
        self._again(steps, cut)

    def _again(self, steps: str, keywords: list[str]) -> None:
        """A second pass, from the geometry the first refined. If it fails, the first's
        result stands: it is whole, only not as good as it could be."""
        kept = ("XDS_ASCII.HKL", "CORRECT.LP", "INTEGRATE.LP", "XPARM.XDS")
        for name in kept:
            if (self.folder / name).is_file():
                shutil.copy2(self.folder / name, self.folder / f"first.{name}")
        if "INTEGRATE" in steps and (self.folder / "GXPARM.XDS").is_file():
            shutil.copy2(self.folder / "GXPARM.XDS", self.folder / "XPARM.XDS")
        try:
            self.xds.run(steps, self.data + keywords)
            self._read_correct()
        except XdsError as error:
            self.found.second_pass = error.reason
            for name in kept:
                if (self.folder / f"first.{name}").is_file():
                    shutil.copy2(self.folder / f"first.{name}", self.folder / name)

    def _read_correct(self) -> None:
        ascii_ = self.folder / "XDS_ASCII.HKL"
        if not ascii_.is_file():
            raise Failed("xds CORRECT", "it wrote no XDS_ASCII.HKL")
        self.found.header = x.read_header(ascii_)
        self.found.shells = x.correct_shells(self.xds.report("CORRECT"))

    def merge(self) -> tuple[Path, Path]:
        runner = self.ctx.runner
        try:
            mtz, self.found.symmetry = Pointless(runner).run(
                self.folder / "XDS_ASCII.HKL", space_group=self.st.space_group
            )
            aimless = Aimless(runner)
            merged, unmerged, figures = aimless.run(mtz, anomalous=True)
            self.found.merging = figures
            if message := no_signal(self.found.summary(self.ctx), self.st.cc_half_limit):
                raise self.no("no_signal", message)
            if self.st.d_min is None:
                limit = self.found.cut(self.st.cc_half_limit, self.st.i_over_sigma_limit)
                if limit is not None and limit > figures["overall"]["d_res_high"] + WORSE_BY:
                    merged, unmerged, self.found.merging = aimless.run(
                        mtz, name="aimless_cut", d_min=limit, anomalous=True
                    )
                    self.found.was_cut = True
        except Ccp4Error as error:
            raise Failed(error.program, error.reason) from None
        return merged, unmerged

    def finish(self, merged: Path, unmerged: Path) -> list[OutFile]:
        try:
            amplitudes, self.found.wilson_b = Ctruncate(self.ctx.runner).run(merged)
            free = Freerflag(self.ctx.runner).run(amplitudes, fraction=self.st.free_fraction)
        except Ccp4Error as error:
            raise Failed(error.program, error.reason) from None
        out = self.ctx.workdir / "unmerged.mtz"
        unmerged.rename(out)
        log = self.log()
        self._tidy()
        return [
            OutFile("merged", free, "mtz"),
            OutFile("unmerged", out, "mtz"),
            OutFile("integrated", self.folder / "XDS_ASCII.HKL", "xds_ascii"),
            log,
        ]

    def _tidy(self) -> None:
        """Drop the large working files, which nothing reads again."""
        for pattern in ("*.cbf", "INTEGRATE.HKL", "SPOT.XDS", "first.*"):
            for path in self.folder.glob(pattern):
                path.unlink()
        for name in ("pointless", "aimless", "aimless_cut", "aimless_unmerged", "truncated"):
            (self.ctx.workdir / f"{name}.mtz").unlink(missing_ok=True)

    # Running XDS

    def _resolution(self, d_min: float | None) -> list[str]:
        return [f"INCLUDE_RESOLUTION_RANGE= {LOW:g} {d_min or 0:.3f}"]

    def _xds(self, steps: str, keywords: list[str], *, no: str) -> None:
        if not any(k.startswith("INCLUDE_RESOLUTION") for k in keywords):
            keywords = keywords + self._resolution(None)
        try:
            self.xds.run(steps, self.data + keywords)
        except XdsError as error:
            raise self._ended(error, no) from None

    def _ended(self, error: XdsError, no: str = "could_not_integrate") -> Exception:
        self._stop_if_unreadable(error)
        if error.step == "CORRECT":
            few = re.search(r"insufficient|too few|not enough", error.reason, re.I)
            no = "too_few_reflections" if few else "scaling_failed"
        return self.no(no, error.reason)

    def _stop_if_unreadable(self, error: XdsError) -> None:
        if UNREADABLE.search(error.reason) or error.reason.startswith("ended with status"):
            raise Failed(f"xds {error.step}", error.reason) from None


def _number(path: Path) -> int:
    found = re.search(r"\.(\d+)\.", path.name)
    return int(found.group(1)) if found else 0
