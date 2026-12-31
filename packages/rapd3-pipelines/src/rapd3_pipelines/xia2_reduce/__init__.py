"""`xia2`: a reduction with xia2 (question `reduce`), for comparison with the standard one.

xia2 decides everything itself, as it was made to. By default it uses DIALS throughout
(`dials`); `3dii` is its XDS pipeline, for a machine that has XDS too. Its limit is
where a curve fitted to CC½ falls to 0.3, its own default and the site's rule for
`mxi-reduce`, so the two are cut alike.
"""

import json
import re
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from rapd3.runner.pipeline import Context, Failed, Negative, OutFile, Output
from rapd3_pipelines.reduction import clean, no_signal, write_log
from rapd3_pipelines.wrappers.dials import fraction_indexed
from rapd3_pipelines.wrappers.xds import find_plugin
from rapd3_pipelines.wrappers.xia2 import Xia2, Xia2Error, Xia2Run
from rapd3_pipelines.xia2_reduce.summary import blocks, reduce_summary

# Images that cannot be read are not the crystal's answer.
UNREADABLE = re.compile(
    r"unable to open|no such file|could not (?:open|read)|cannot (?:open|read)", re.I
)

# A step that stops with a message that says nothing of the crystal is a failure; the
# contract's reasons for those that do are the wrapper's (`NEGATIVE`).


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipeline: Literal["dials", "3dii"] = Field(
        "dials", description="dials: DIALS throughout; 3dii: XDS and XSCALE"
    )
    cc_half_limit: float = Field(0.3, gt=0, lt=1, description="cut where CC½ falls to this")
    d_min: float | None = Field(None, gt=0, description="a requested limit, Å; wins over CC½")
    space_group: str | None = Field(None, description="the known space group")
    cell: list[float] | None = Field(
        None, min_length=6, max_length=6, description="the known cell: a, b, c, α, β, γ"
    )
    anomalous: bool = Field(False, description="Friedel mates apart in scaling")
    free_fraction: float = Field(0.05, gt=0, lt=1, description="the FreeR test set's share")


class Xia2Reduce:
    name: ClassVar[str] = "xia2"
    version: ClassVar[str] = "1.1.0"
    question: ClassVar[str] = "reduce"
    summary_version: ClassVar[str] = "reduce/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = (Xia2,)
    uses_gpu: ClassVar[bool] = False
    named_only: ClassVar[bool] = True
    time_limit_s: ClassVar[float] = 4 * 3600.0

    def run(self, ctx: Context) -> Output:
        st: Settings = ctx.settings
        xia2 = Xia2(ctx.runner, threads=ctx.threads)
        if xia2.version is None:
            raise Failed("xia2", "xia2 did not report its version")
        folder = ctx.workdir / "xia2"
        plugin = None
        if st.pipeline == "3dii":
            plugin = find_plugin()
            if plugin is None:
                raise Failed("xia2", "pipeline 3dii needs XDS with a plug-in to read HDF5")
        begun: list[str] = []

        def follow(step: str) -> None:
            if begun:
                ctx.progress(begun[-1], partial(folder))
            begun.append(step)

        d = ctx.dataset
        try:
            run = xia2.run(
                d.master,
                d.first,
                d.last,
                folder=folder,
                pipeline=st.pipeline,
                cc_half=st.cc_half_limit,
                d_min=st.d_min,
                space_group=st.space_group,
                cell=st.cell,
                anomalous=st.anomalous,
                free_fraction=st.free_fraction,
                plugin=plugin,
                begun=follow,
            )
        except Xia2Error as error:
            log = OutFile("log", _log(ctx.workdir, folder), "text")
            if error.negative is None or UNREADABLE.search(error.reason):
                raise Failed(f"xia2 {error.step}", error.reason) from None
            raise Negative(error.negative, error.reason, partial(folder), files=[log]) from None
        log = OutFile("log", _log(ctx.workdir, folder), "text")
        try:
            summary = reduce_summary(
                run,
                cc_half_limit=st.cc_half_limit,
                d_min=st.d_min,
                images=(d.first, d.last),
                seconds=ctx.runner.calls[-1].seconds,
                pipeline=st.pipeline,
            )
        except (KeyError, ValueError, TypeError, IndexError, json.JSONDecodeError) as error:
            raise Failed("xia2", f"its results could not be read: {error!r}") from error
        if message := no_signal(summary, st.cc_half_limit):
            summary.pop("resolution", None)
            raise Negative("no_signal", message, clean(summary), files=[log])
        return Output(
            summary=summary,
            blocks=blocks(run),
            files=[
                OutFile("merged", run.merged, "mtz"),
                OutFile("unmerged", run.unmerged, "mtz"),
                log,
            ],
        )


def partial(folder: Path) -> dict:
    """What a run that has not ended, or that stopped, has shown: the spots indexed."""
    logs = sorted(folder.glob("*/*/*/index/*_dials.index.log"), key=lambda p: p.stat().st_mtime)
    fraction = fraction_indexed(logs[-1].read_text(errors="replace")) if logs else None
    return {} if fraction is None else {"processing": {"fraction_indexed": fraction}}


def _log(workdir: Path, folder: Path) -> Path:
    """xia2's log, then those of the programs it ran that say why it decided."""
    parts = [("xia2", folder / "xia2.txt")]
    if not parts[0][1].is_file():
        parts = [("xia2", workdir / "xia2.log")]
    parts += [(p.stem, p) for p in sorted((folder / "LogFiles").glob("*.log"))]
    return write_log(workdir, "xia2.full.log", parts)


__all__ = ["Settings", "Xia2Reduce", "Xia2Run"]
