"""`sherd-place`: a model placed in a reduction's merged data and refined, by sherd.

It answers `fit-ligand` with the same `fit-ligand/1` summary, from the same inputs, as
`dimple-refine`, so the two can be read side by side (ADR 0027). It reads no images.

sherd removes the ligands of the model it is given, keeping structural groups such as a
heme, because it is there to find what is bound; DIMPLE keeps them. So on a model with a
ligand the two differ in R as well as in the density left over.

Given a reference free set, its flags are written into the data sherd gets: sherd's own
option for one wants a file with amplitudes too, and is left out after molecular
replacement.

sherd stopping because Phaser found no solution, or because the model cannot fit the
cell, is a negative answer; any other stop is a failure. When it finishes but does not
trust the model, that is a result, with its reasons among the display blocks.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.contract.roles import check_report
from rapd3.runner.pipeline import Context, Failed, Negative, OutFile, Output
from rapd3_pipelines.dimple_refine.free_set import FreeSetError, flagged, prepare, used
from rapd3_pipelines.sherd_place import summary as s
from rapd3_pipelines.wrappers.sherd import Sherd, SherdError


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mr_when_r: float | None = Field(
        None,
        gt=0,
        le=1,
        description="molecular replacement when R after rigid body is above (default: sherd's own)",
    )
    blob_z: float = Field(3.5, gt=0, description="density listed from this height, in noise units")
    minutes: float = Field(30, gt=0, le=50, description="sherd stops itself after this long")


class SherdPlace:
    name: ClassVar[str] = "sherd-place"
    version: ClassVar[str] = "1.1.0"
    question: ClassVar[str] = "fit-ligand"
    summary_version: ClassVar[str] = "fit-ligand/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = (Sherd,)
    uses_gpu: ClassVar[bool] = False
    reads_images: ClassVar[bool] = False
    needs: ClassVar[dict[str, str]] = {
        "merged": "result:merged",
        "model": "project_file|result:model",
        "free_set": "project_file?",
    }

    def run(self, ctx: Context) -> Output:
        st: Settings = ctx.settings
        merged, model = ctx.inputs["merged"], ctx.inputs["model"]
        sherd = Sherd(ctx.runner)
        if sherd.version is None:
            raise Failed("sherd", "no sherd found, or not one an installer put there")
        data, free_set = merged.path, {"kind": "fresh"}
        if reference := ctx.inputs.get("free_set"):
            try:
                ready = prepare(
                    reference.path,
                    merged.path,
                    ctx.workdir / "reference-free.mtz",
                    name=reference.ref["name"],
                )
            except FreeSetError as error:
                raise Failed("free set", str(error)) from None
            data = flagged(ready, merged.path, ctx.workdir / "merged-reference-free.mtz")
            free_set = used(ready, reference.ref)
            ctx.progress("free set", {"free_set": free_set})
        try:
            run = sherd.run(
                data,
                model.path,
                mr_when_r=st.mr_when_r,
                blob_z=st.blob_z,
                minutes=st.minutes,
            )
        except SherdError as error:
            folder = ctx.runner.workdir / "sherd"
            log = OutFile("log", s.write_log(ctx.workdir, folder), "text")
            if error.negative:
                raise Negative(error.negative, error.reason, files=[log]) from None
            raise Failed("sherd", error.reason) from None
        result = s.fit_summary(run, model, free_set)
        if result["refinement"] is None:
            raise Failed("sherd", "its report has no refinement")
        files = [
            OutFile("model", run.model, "mmcif"),
            OutFile("map_coefficients", run.map_coefficients, "mtz"),
            OutFile("log", s.write_log(ctx.workdir, run.folder), "text"),
        ]
        # The page is an extra: a result is not lost for want of it.
        if run.page.exists() and check_report(run.page) is None:
            files.append(OutFile("report", run.page, "html"))
        return Output(summary=result, blocks=s.blocks(run, result), files=files)
