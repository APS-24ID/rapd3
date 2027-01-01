"""`autoproc`: a reduction with autoPROC (question `reduce`), for comparison with the
standard one.

autoPROC gives one integration two treatments, and the result has both: the ordinary,
isotropic one is the result's own, whose merged file has its figures, and STARANISO's is
in `anisotropic`, with its merged file beside the others. Their figures are not like for
like: STARANISO leaves out the weak directions, so its completeness, over the whole
sphere, is lower, and it reaches a better resolution.
"""

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import ClassVar

import gemmi
from pydantic import BaseModel, ConfigDict, Field

from rapd3.contract.roles import check_report
from rapd3.runner.pipeline import Context, Failed, Negative, OutFile, Output
from rapd3_pipelines.autoproc.summary import blocks, partial, reduce_summary
from rapd3_pipelines.reduction import clean, no_signal, write_log
from rapd3_pipelines.wrappers import xds as x
from rapd3_pipelines.wrappers.autoproc import AutoprocError, AutoprocRun, Process

FREE = ("FREE", "RFREE", "FREER", "R-free-flags", "FreeRflag")  # other names of a free set
UNREADABLE = re.compile(r"cannot (?:open|read)(?! (?:xparm|spot)\.xds)|licen[cs]e", re.I)
LEAST_CC_HALF = 0.3  # in the strongest shell, for there to be any signal
# Its page has every picture inside it: 168 MB for 1,800 images, and the hub keeps it.
MOST_REPORT = 20_000_000


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    d_min: float | None = Field(
        None, gt=0, description="integrate no further than this, Å; it may still cut sooner"
    )
    space_group: str | None = Field(None, description="the known space group")
    cell: list[float] | None = Field(
        None, min_length=6, max_length=6, description="the known cell: a, b, c, α, β, γ"
    )
    anomalous: bool = Field(False, description="Friedel mates apart in scaling")


class Autoproc:
    name: ClassVar[str] = "autoproc"
    version: ClassVar[str] = "1.2.0"
    question: ClassVar[str] = "reduce"
    summary_version: ClassVar[str] = "reduce/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = (Process,)
    uses_gpu: ClassVar[bool] = False
    named_only: ClassVar[bool] = True
    time_limit_s: ClassVar[float] = 6 * 3600.0

    def run(self, ctx: Context) -> Output:
        st: Settings = ctx.settings
        process = Process(ctx.runner, threads=ctx.threads)
        if process.version is None:
            raise Failed("autoproc", "`process` did not say it is autoPROC, or its version")
        folder = ctx.workdir / "autoproc"
        begun: list[str] = []

        def follow(step: str) -> None:
            if begun:
                ctx.progress(begun[-1], partial(AutoprocRun(folder)))
            begun.append(step)

        d = ctx.dataset
        try:
            run = process.run(
                d.master,
                d.first,
                d.last,
                folder=folder,
                d_min=st.d_min,
                space_group=st.space_group,
                cell=st.cell,
                anomalous=st.anomalous,
                begun=follow,
            )
        except AutoprocError as error:
            self._stopped(ctx, AutoprocRun(folder), error)
        log = OutFile("log", _log(ctx.workdir, run), "text")
        try:
            summary = reduce_summary(
                run,
                master=d.master,
                images=(d.first, d.last),
                requested=st.d_min,
                seconds=ctx.runner.calls[-1].seconds,
            )
        except (KeyError, ValueError, TypeError, RuntimeError, ET.ParseError) as error:
            raise Failed("autoproc", f"its results could not be read: {error!r}") from error
        if message := no_signal(summary, LEAST_CC_HALF):
            summary.pop("resolution", None)
            raise Negative("no_signal", message, clean(summary), files=[log])
        unmerged = run.find("aimless_unmerged.mtz")
        if unmerged is None:
            raise Failed("autoproc", "it wrote no aimless_unmerged.mtz")
        files = [
            OutFile("merged", with_free_set(run.find("truncate-unique.mtz"), ctx.workdir), "mtz"),
            OutFile("unmerged", unmerged, "mtz"),
            log,
        ]
        for name, label, kind in (
            ("staraniso_alldata-unique.mtz", "STARANISO merged data", "mtz"),
            ("report.pdf", "autoPROC report", "pdf"),
            ("report_staraniso.pdf", "autoPROC report, STARANISO", "pdf"),
        ):
            if path := run.find(name):
                files.append(OutFile("other", path, kind, label=label))
        page = run.find("summary_inlined.html")
        if page and page.stat().st_size <= MOST_REPORT and check_report(page) is None:
            files.append(OutFile("report", page, "html"))
        said = ctx.workdir / "autoproc.log"
        return Output(summary=clean(summary), blocks=blocks(said), files=files)

    @staticmethod
    def _stopped(ctx: Context, run: AutoprocRun, error: AutoprocError) -> None:
        """Whether the crystal or the software stopped it, by how far XDS came: its own
        reports say so more surely than autoPROC's screen."""

        def report(step: str) -> str:
            path = run.latest(f"{step}.LP")
            return path.read_text(errors="replace") if path else ""

        def no(reason: str, message: str) -> Negative:
            log = OutFile("log", _log(ctx.workdir, run), "text")
            return Negative(reason, message, partial(run), files=[log])

        killed = error.returncode is not None and error.returncode < 0
        colspot, idxref = report("COLSPOT"), report("IDXREF")
        said = x.read_error(idxref)
        if killed or UNREADABLE.search(error.reason) or not colspot:
            raise Failed("autoproc", error.reason) from None
        if x.spots_found(colspot) == 0:
            raise no("no_diffraction", "XDS found no spots on any image.") from None
        if idxref and not report("INTEGRATE") and (said or run.latest("XPARM.XDS") is None):
            raise no("could_not_index", said or error.reason) from None
        raise Failed("autoproc", error.reason) from None


def with_free_set(merged: Path, workdir: Path) -> Path:
    """The merged file with its free set under the name rapd3's files have."""
    mtz = gemmi.read_mtz_file(str(merged))
    labels = {c.label: c for c in mtz.columns}
    if "FreeR_flag" in labels:
        return merged
    other = next((labels[n] for n in FREE if n in labels), None)
    if other is None:
        raise Failed("autoproc", "its merged data have no free set")
    other.label, other.type = "FreeR_flag", "I"
    out = workdir / "merged.mtz"
    mtz.write_to_file(str(out))
    return out


def _log(workdir: Path, run: AutoprocRun) -> Path:
    parts = [("autoPROC", workdir / "autoproc.log")]
    for step in ("IDXREF", "CORRECT"):
        if path := run.latest(f"{step}.LP"):
            parts.append((f"{step}.LP", path))
    return write_log(workdir, "autoproc.full.log", parts)
