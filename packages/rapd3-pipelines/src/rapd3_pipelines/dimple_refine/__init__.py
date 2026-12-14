"""`dimple-refine`: a project's model placed in a reduction's merged data and refined.

It answers `fit-ligand` with a `fit-ligand/1` summary: how the model was placed,
R and R-free before and after refinement, the free set used, and the unmodelled
blobs, measured. It reads no images: its inputs are the `merged` file of a
reduction's result and a model, a project file (PDB or mmCIF).

DIMPLE runs with its normal refinement (decided 2026-11-30): rigid body, 4 cycles
of jelly-body and 8 of restrained refinement, molecular replacement when R is
above 0.4 after the rigid body. It keeps the reduction's own free-R flags
(`dimple -R -`), so R-free is marked as not matched to the model; a project's
reference free set (decision 31) comes later.

DIMPLE stopping because no molecular replacement solution was found, or because
the model cannot fit the cell, is a negative answer; any other stop is a failure.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.runner.pipeline import Context, Failed, Negative, OutFile, Output
from rapd3_pipelines.dimple_refine import summary as s
from rapd3_pipelines.wrappers.dimple import Dimple, DimpleError


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mr_when_r: float = Field(
        0.4, gt=0, le=1, description="molecular replacement when R after rigid body is above"
    )
    jelly_cycles: int = Field(4, ge=0, le=100, description="jelly-body refinement cycles")
    restr_cycles: int = Field(8, ge=0, le=100, description="final restrained refinement cycles")
    blob_search: bool = Field(True, description="look for unmodelled density")


class DimpleRefine:
    name: ClassVar[str] = "dimple-refine"
    version: ClassVar[str] = "1.0.0"
    question: ClassVar[str] = "fit-ligand"
    summary_version: ClassVar[str] = "fit-ligand/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = (Dimple,)
    uses_gpu: ClassVar[bool] = False
    reads_images: ClassVar[bool] = False
    needs: ClassVar[dict[str, str]] = {"merged": "result:merged", "model": "project_file"}

    def run(self, ctx: Context) -> Output:
        st: Settings = ctx.settings
        merged, model = ctx.inputs["merged"], ctx.inputs["model"]
        dimple = Dimple(ctx.runner)
        if dimple.version is None:
            raise Failed("dimple", "dimple did not report its version; is CCP4 set up?")
        # DIMPLE tells PDB from mmCIF by the name, so the model keeps its own.
        name = model.ref["name"]
        try:
            run = dimple.run(
                merged.path,
                model.path,
                mr_when_r=st.mr_when_r,
                jelly=st.jelly_cycles,
                restr_cycles=st.restr_cycles,
                blobs=st.blob_search,
            )
        except DimpleError as error:
            folder = ctx.runner.workdir / "dimple"
            log = OutFile("log", s.write_log(ctx.workdir, folder), "text")
            if error.negative:
                raise Negative(error.negative, error.reason, files=[log]) from None
            raise Failed("dimple", error.reason) from None
        result = s.fit_summary(run, model.ref, name)
        if result["refinement"] is None:
            raise Failed("dimple", "its log has no refinement")
        return Output(
            summary=result,
            blocks=s.blocks(result),
            files=[
                OutFile("model", run.model, "mmcif"),
                OutFile("map_coefficients", run.map_coefficients, "mtz"),
                OutFile("log", s.write_log(ctx.workdir, run.folder), "text"),
            ],
        )
