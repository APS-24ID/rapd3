"""`dimple-pictures`: DIMPLE's largest sites drawn in their maps, by Coot and Raster3D.

It answers `picture-fit` with a `picture-fit/1` summary: which pictures there are, and how
many could not be drawn. It is a job of its own, apart from `dimple-refine`, because Coot
is not on every machine DIMPLE runs on, and nobody should wait for R-free until a picture
is drawn (ADR 0028). Its inputs are the model and maps of a finished fit; the sites are
given as a setting, by the rule that asks for it.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from rapd3.runner.pipeline import Context, Failed, OutFile, Output
from rapd3_pipelines.wrappers.coot import TURNS, Coot


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sites: list[tuple[float, float, float]] = Field(
        min_length=1, max_length=4, description="where to look, in Å, the largest first"
    )


class DimplePictures:
    name: ClassVar[str] = "dimple-pictures"
    version: ClassVar[str] = "1.0.0"
    question: ClassVar[str] = "picture-fit"
    summary_version: ClassVar[str] = "picture-fit/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = (Coot,)
    uses_gpu: ClassVar[bool] = False
    reads_images: ClassVar[bool] = False
    time_limit_s: ClassVar[float] = 1200.0
    needs: ClassVar[dict[str, str]] = {
        "model": "result:model",
        "maps": "result:map_coefficients",
    }

    def run(self, ctx: Context) -> Output:
        coot = Coot(ctx.runner)
        if coot.version is None:
            raise Failed("coot", "coot did not report its version")
        sites = ctx.settings.sites
        pictures = coot.draw(ctx.inputs["model"].path, ctx.inputs["maps"].path, sites)
        if not pictures:
            raise Failed("coot", "no picture could be drawn; see the log")
        files, blocks, listed = [], [], []
        for p in pictures:
            label = f"Site {p.site}, view {p.view}"
            files.append(OutFile("other", p.path, "png", label=label))
            blocks.append({"type": "image", "title": label, "role": "other", "label": label})
            listed.append({"label": label, "site": p.site, "view": p.view})
        log = ctx.workdir / "pictures.log"
        logs = sorted([*ctx.workdir.glob("coot-*.log"), *ctx.workdir.glob("render-*.log")])
        log.write_text("\n".join(f"==== {f.name}\n{f.read_text(errors='replace')}" for f in logs))
        files.append(OutFile("log", log, "text"))
        return Output(
            summary={"pictures": listed, "not_drawn": len(sites) * len(TURNS) - len(pictures)},
            files=files,
            blocks=blocks,
        )
