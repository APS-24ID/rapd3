"""`mxi-reduce`: a reduction with mxi, ending with merged data (question `reduce`).

mxi's eight steps, each through the mxi wrapper, then `mxi merge`. By default the
resolution limit is where CC½ falls to 0.3 (mxi scale --d-min-auto), a choice the
maintainer made on 2026-12-13 so that DIMPLE's input stops where the data do; a
site may set the rule to `none`, which keeps mxi's own default, or a job may
request a limit.

The crystal saying no ends the job `negative` with the summary filled as far as
it got; mxi crashing, a step that is not the crystal's fault failing, or images
mxi could not read, ends it `failed`.

mxi's Apple-GPU spot finding and integration take 16-bit frames only, so frames
of more bits (an EIGER2 writes 32) are found and integrated on the CPU.
"""

import re
from pathlib import Path
from typing import ClassVar, Literal

import h5py
from pydantic import BaseModel, ConfigDict, Field

from rapd3.runner.pipeline import Context, Failed, Negative, OutFile, Output
from rapd3_pipelines.mxi_reduce import summary as s
from rapd3_pipelines.wrappers.mxi import Mxi, MxiError, read_by_image, read_summary

# A step that stops with its own message is the crystal's answer, given as this.
NEGATIVE_AT = {
    "find": "too_few_spots",
    "index": "could_not_index",
    "refine": "could_not_index",
    "integrate": "could_not_integrate",
    "symmetry": "too_few_reflections",
    "scale": "scaling_failed",
    "merge": "merge_failed",
}

# A step's message that says the images could not be read: not the crystal's answer.
UNREADABLE = re.compile(r"could(?: not)? be read|cannot be read|could not (?:open|read)", re.I)

# The most bits a frame may have for mxi's GPU steps.
GPU_BITS = 16


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gpu: bool | None = Field(
        None, description="the GPU for find and integrate; unset, the worker's own finding"
    )
    resolution_rule: Literal["cc_half", "none"] = Field(
        "cc_half", description="cc_half: cut where CC½ falls to cc_half_limit; none: mxi's own"
    )
    cc_half_limit: float = Field(0.3, gt=0, lt=1)
    d_min: float | None = Field(None, gt=0, description="a requested limit, Å; wins over the rule")
    space_group: str | None = Field(None, description="the known space group")
    cell: list[float] | None = Field(
        None, min_length=6, max_length=6, description="the known cell: a, b, c, α, β, γ"
    )
    anomalous: bool = Field(False, description="Friedel mates apart in scaling")
    free_fraction: float = Field(0.05, gt=0, lt=1, description="the FreeR test set's share")


class MxiReduce:
    name: ClassVar[str] = "mxi-reduce"
    version: ClassVar[str] = "1.0.0"
    question: ClassVar[str] = "reduce"
    summary_version: ClassVar[str] = "reduce/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = (Mxi,)
    uses_gpu: ClassVar[bool] = True

    def run(self, ctx: Context) -> Output:
        st: Settings = ctx.settings
        gpu = ctx.gpu if st.gpu is None else st.gpu
        if gpu and (frame_bits(ctx.dataset.master) or 0) > GPU_BITS:
            gpu = False
        mxi = Mxi(ctx.runner, threads=ctx.threads)
        if problem := mxi.check_version():
            raise Failed("mxi", problem)
        pixel_mm = pixel_size_mm(ctx.dataset.master)
        done: list[Path] = []

        def summary_now(path: Path | None) -> dict:
            steps = read_summary(path) if path else []
            return s.reduce_summary(
                steps,
                rule=st.resolution_rule,
                cc_half_limit=st.cc_half_limit,
                d_min=st.d_min,
                timing=timing(ctx),
                pixel_mm=pixel_mm,
            )

        def go(name: str, action):
            try:
                path = action()
            except MxiError as error:
                last = done[-1] if done else None
                files = [OutFile("log", write_log(ctx.workdir), "text")]
                if (
                    error.crashed
                    or error.step not in NEGATIVE_AT
                    or UNREADABLE.search(error.reason)
                ):
                    raise Failed(f"mxi {error.step}", error.reason) from None
                raise Negative(
                    NEGATIVE_AT[error.step], error.reason, _clean(summary_now(last)), files=files
                ) from None
            done.append(path)
            return path

        d = ctx.dataset
        imported = go("import", lambda: mxi.import_(d.master, d.first, d.last))
        strong = go("find", lambda: mxi.find(imported, gpu=gpu))
        spots = (s.step(read_summary(strong), "find") or {}).get("spots")
        if spots == 0:
            raise Negative(
                "no_diffraction",
                "mxi find found no spots on any image.",
                files=[OutFile("log", write_log(ctx.workdir), "text")],
            )
        indexed = go("index", lambda: mxi.index(strong, cell=st.cell, space_group=st.space_group))
        ctx.progress("index", _clean(summary_now(indexed)))
        refined = go("refine", lambda: mxi.refine(indexed))
        integrated = go("integrate", lambda: mxi.integrate(refined, gpu=gpu))
        ctx.progress("integrate", _clean(summary_now(integrated)))
        symmetrized = go("symmetry", lambda: mxi.symmetry(integrated))
        scaled = go(
            "scale",
            lambda: mxi.scale(
                symmetrized,
                d_min=st.d_min,
                d_min_auto=st.resolution_rule == "cc_half",
                cc_half_limit=st.cc_half_limit,
                space_group=st.space_group,
                anomalous=st.anomalous,
            ),
        )
        result = summary_now(scaled)
        if message := s.no_signal(result, st.cc_half_limit):
            result.pop("resolution", None)  # there is none to give
            raise Negative(
                "no_signal",
                message,
                _clean(result),
                files=[OutFile("log", write_log(ctx.workdir), "text")],
            )
        ctx.progress("scale", _clean(summary_now(scaled)))
        unmerged = go("export", lambda: mxi.export(scaled))
        d_high = (result.get("resolution") or {}).get("d_high")
        merged = go(
            "merge", lambda: mxi.merge(scaled, d_min=d_high, free_fraction=st.free_fraction)
        )
        result["processing"]["timing"] = timing(ctx)
        return Output(
            summary=result,
            blocks=s.blocks(read_summary(scaled), read_by_image(scaled)),
            files=[
                OutFile("merged", merged, "mtz"),
                OutFile("unmerged", unmerged, "mtz"),
                OutFile("log", write_log(ctx.workdir), "text"),
            ],
        )


def _clean(summary: dict) -> dict:
    """A partial summary: the parts not reached yet left out."""
    return {k: v for k, v in summary.items() if v is not None}


def timing(ctx: Context) -> dict[str, float]:
    """Each mxi step's wall-clock seconds, as the runner timed it."""
    out: dict[str, float] = {}
    for call in ctx.runner.calls:
        if call.name == "mxi" and len(call.command) > 1:
            out[call.command[1]] = out.get(call.command[1], 0.0) + call.seconds
    return out


def write_log(workdir: Path) -> Path:
    """Every step's log, in the order the steps ran, as one UTF-8 file."""
    log = workdir / "mxi.log"
    parts = []
    for name in (
        "import",
        "find",
        "index",
        "refine",
        "integrate",
        "symmetry",
        "scale",
        "export",
        "merge",
    ):
        step_log = workdir / f"mxi_{name}.log"
        if step_log.exists():
            parts.append(f"==== mxi {name}\n{step_log.read_text(errors='replace')}")
    log.write_text("\n".join(parts))
    return log


def frame_bits(master: Path) -> int | None:
    """The bits of each pixel in the frames `master` names, or None.

    They are those of the frames as stored, which mxi reads: a master's virtual
    dataset may be declared wider (int32 over an EIGER's uint16 files).
    """
    try:
        with h5py.File(master, "r", locking=False) as f:
            data = f["/entry/data"]
            name = "data" if "data" in data else sorted(data)[0]
            return max(_stored_bits(data[name], Path(master).parent))
    except (OSError, KeyError, IndexError, ValueError, TypeError, AttributeError):
        return None


def _stored_bits(frames: h5py.Dataset, folder: Path) -> set[int]:
    """The bits of a dataset's pixels or, if it is virtual, of its sources'; its own
    stand in for a source that cannot be opened."""
    own = frames.dtype.itemsize * 8
    if not frames.is_virtual:
        return {own}
    bits = set()
    for file, name in {(v.file_name, v.dset_name) for v in frames.virtual_sources()}:
        try:
            if file == ".":
                bits |= _stored_bits(frames.file[name], folder)
            else:
                with h5py.File(folder / file, "r", locking=False) as f:
                    bits |= _stored_bits(f[name], (folder / file).parent)
        except (OSError, KeyError):
            bits.add(own)
    return bits or {own}


def pixel_size_mm(master: Path) -> tuple[float, float] | None:
    """The detector's pixel size from the NXmx master, for the beam centre in mm."""
    try:
        with h5py.File(master, "r", locking=False) as f:
            det = f["/entry/instrument/detector"]
            sizes = []
            for key in ("x_pixel_size", "y_pixel_size"):
                ds = det[key]
                unit = ds.attrs.get("units", b"m")
                unit = unit.decode() if isinstance(unit, bytes) else str(unit)
                scale = {"m": 1000.0, "mm": 1.0, "um": 0.001, "µm": 0.001}.get(unit, 1000.0)
                sizes.append(float(ds[()]) * scale)
            return sizes[0], sizes[1]
    except (OSError, KeyError, ValueError, TypeError):
        return None
