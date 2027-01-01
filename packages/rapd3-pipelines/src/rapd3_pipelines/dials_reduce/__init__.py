"""`dials`: a reduction with DIALS's own programs (question `reduce`), for comparison with
the standard one.

The method is that of RAPD 2's DIALS pipeline, written anew: find the spots, index,
refine, integrate, find the symmetry, scale with Friedel mates apart and a medium
absorption correction, and merge to where a curve fitted to CC½ falls to 0.3. Each step
runs once with DIALS's defaults. `xia2` uses the same programs, but goes back over
steps and chooses their parameters itself, so the two can differ.
"""

import json
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from rapd3.runner.pipeline import Context, Failed, Negative, OutFile, Output
from rapd3_pipelines.dials_reduce.summary import Found, blocks
from rapd3_pipelines.reduction import clean, no_signal, write_log
from rapd3_pipelines.wrappers import dials as d
from rapd3_pipelines.wrappers.dials import Dials, DialsError

FAR = 1.0  # px: a model whose spots are further off than this is not the crystal's

# DIALS's reflection files, larger than all else it writes, of the steps before scaling.
LARGE = ("strong", "indexed", "refined", "integrated", "symmetrized")


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cc_half_limit: float = Field(0.3, gt=0, lt=1, description="cut where CC½ falls to this")
    d_min: float | None = Field(None, gt=0, description="a requested limit, Å; wins over CC½")
    space_group: str | None = Field(None, description="the known space group")
    cell: list[float] | None = Field(
        None, min_length=6, max_length=6, description="the known cell: a, b, c, α, β, γ"
    )
    anomalous: bool = Field(True, description="Friedel mates apart in scaling")
    absorption_level: Literal["low", "medium", "high"] = Field(
        "medium", description="how strongly the crystal is taken to absorb"
    )
    free_fraction: float = Field(0.05, gt=0, lt=1, description="the FreeR test set's share")


class DialsReduce:
    name: ClassVar[str] = "dials"
    version: ClassVar[str] = "1.1.0"
    question: ClassVar[str] = "reduce"
    summary_version: ClassVar[str] = "reduce/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = (Dials,)
    uses_gpu: ClassVar[bool] = False
    named_only: ClassVar[bool] = True
    time_limit_s: ClassVar[float] = 4 * 3600.0

    def run(self, ctx: Context) -> Output:
        st: Settings = ctx.settings
        folder = ctx.workdir / "dials"
        folder.mkdir()
        dials = Dials(ctx.runner, folder=folder, threads=ctx.threads)
        if dials.version is None:
            raise Failed("dials", "DIALS did not report its version")
        found = Found(images=(ctx.dataset.first, ctx.dataset.last), requested=st.d_min)
        try:
            self._process(ctx, st, dials, found)
            summary = found.summary(ctx)
        except DialsError as error:
            log = OutFile("log", _log(ctx, dials), "text")
            if error.negative is None:
                raise Failed(f"dials.{error.step}", error.reason) from None
            raise Negative(
                error.negative, error.reason, clean(found.summary(ctx)), files=[log]
            ) from None
        except (KeyError, ValueError, TypeError, IndexError, json.JSONDecodeError) as error:
            raise Failed("dials", f"its results could not be read: {error!r}") from error
        finally:
            for name in LARGE:
                (folder / f"{name}.refl").unlink(missing_ok=True)
        log = OutFile("log", _log(ctx, dials), "text")
        if message := no_signal(summary, st.cc_half_limit):
            summary.pop("resolution", None)
            raise Negative("no_signal", message, clean(summary), files=[log])
        return Output(
            summary=summary,
            blocks=blocks(folder, dict(dials.logs)),
            files=[
                OutFile("merged", folder / "merged.mtz", "mtz"),
                OutFile("unmerged", folder / "unmerged.mtz", "mtz"),
                log,
            ],
        )

    def _process(self, ctx: Context, st: Settings, dials: Dials, found: Found) -> None:
        images = ctx.dataset
        dials.run(
            "import",
            str(images.master),
            f"image_range={images.first},{images.last}",
            writes="imported.expt",
        )
        found.header = d.read_experiment(dials.json("imported.expt"))
        text = dials.run(
            "find_spots",
            "imported.expt",
            *([f"d_min={st.d_min:g}"] if st.d_min else []),
            writes="strong.refl",
            threaded=True,
        )
        if d.spots_found(text) == 0:
            raise DialsError("find_spots", "no spots found on the images", "no_diffraction")

        known = []
        if st.space_group:
            known.append(f"space_group={st.space_group.replace(' ', '')}")
        if st.cell:
            known.append(f"unit_cell={','.join(f'{v:g}' for v in st.cell)}")
        text = dials.run(
            "index", "imported.expt", "strong.refl", *known, writes="indexed.expt", threaded=True
        )
        found.fraction_indexed = d.fraction_indexed(text)
        ctx.progress("index", clean(found.summary(ctx)))

        text = dials.run(
            "refine", "indexed.expt", "indexed.refl", writes="refined.expt", threaded=True
        )
        found.experiment = d.read_experiment(dials.json("refined.expt"))
        off = d.rmsd(text)
        if off and max(off) > FAR:
            raise DialsError(
                "refine",
                f"the best lattice puts the spots {max(off):.1f} px from where they are",
                "could_not_index",
            )

        dials.run(
            "integrate",
            "refined.expt",
            "refined.refl",
            *([f"prediction.d_min={st.d_min:g}"] if st.d_min else []),
            writes="integrated.refl",
            threaded=True,
        )
        found.experiment = d.read_experiment(dials.json("integrated.expt"))
        ctx.progress("integrate", clean(found.summary(ctx)))

        last = "integrated"
        if not st.space_group:  # a known one stays as it was given
            text = dials.run(
                "symmetry", "integrated.expt", "integrated.refl", writes="symmetrized.expt"
            )
            found.symmetry = d.read_symmetry(dials.json("dials.symmetry.json"))
            found.equally_likely = d.equally_likely(text)
            last = "symmetrized"

        dials.run(
            "scale",
            f"{last}.expt",
            f"{last}.refl",
            f"anomalous={st.anomalous}",
            f"absorption_level={st.absorption_level}",
            writes="scaled.expt",
            threaded=True,
        )
        found.experiment = d.read_experiment(dials.json("scaled.expt"))

        scaled = ("scaled.expt", "scaled.refl")
        limit = st.d_min
        if limit is None:
            text = dials.run(
                "estimate_resolution",
                *scaled,
                f"cc_half={st.cc_half_limit:g}",
                "output.json=resolution.json",
                writes="resolution.json",
            )
            limit = found.limit = d.suggested_limit(text)
            found.reach = d.read_reach(dials.json("resolution.json"))
            found.cc_half_limit = st.cc_half_limit
        dials.run(
            "merge",
            *scaled,
            *([f"d_min={limit:g}"] if limit else []),
            "r_free_flags.generate=True",
            f"r_free_flags.fraction={st.free_fraction:g}",
            "output.json=merge.json",
            writes="merged.mtz",
        )
        found.merging = next(iter(dials.json("merge.json").values()))
        found.merged = dials.folder / "merged.mtz"
        dials.run(
            "export",
            *scaled,
            *([f"mtz.d_min={limit:g}"] if limit else []),
            "mtz.hklout=unmerged.mtz",
            writes="unmerged.mtz",
        )


def _log(ctx: Context, dials: Dials) -> Path:
    return write_log(ctx.workdir, "dials.full.log", dials.logs)


__all__ = ["DialsReduce", "Settings"]
