"""`find-structure`: whether a crystal nobody has named is a structure already solved.

It answers `assess` (ADR 0030). The hub gives it a reduction's merged data and the
structures whose cell and symmetry are the crystal's: PDB entries, or models refined
earlier on the same group's data. Half of the PDB's crystals share a cell with something
unrelated, so each is compared with the data's intensities, where it lies in its own
cell (`intensities.py`). It uses no program besides gemmi, and no network.

The best is chosen when its correlation is high enough to be worth a fit, and its model
is the result's, without the small molecules of the crystal it came from. Whether it is
right is for the refinement that follows to say. If none is, the answer is negative.
"""

from typing import ClassVar, Literal

import gemmi
from pydantic import BaseModel, ConfigDict, Field

from rapd3.runner.pipeline import Context, Failed, Negative, OutFile, Output
from rapd3_pipelines.find_structure import intensities, model

MOST_LISTED = 60


class Given(BaseModel):
    """What the hub knows of a candidate, beside its file."""

    model_config = ConfigDict(extra="forbid")

    entry: str | None = Field(None, description="the PDB entry's id")
    job_id: str | None = Field(None, description="or the job whose refined model it is")
    origin: str | None = Field(None, description="the PDB entry that model began as")
    protein: str | None = Field(None, description="and that entry's largest molecule")
    group: str | None = Field(None, description="entries of the same molecules share one")
    cell_difference: float | None = Field(None, ge=0)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    looked_in: Literal["own", "table", "search"] = "table"
    table_date: str | None = None
    within: float | None = Field(None, gt=0, description="how far a cell's edge might differ")
    candidates: list[Given] = Field(
        default_factory=list, description="of the inputs candidate.1, candidate.2 and so on"
    )
    missing: list[str] = Field(
        default_factory=list, description="entries that match and could not be fetched"
    )
    least: float = Field(0.1, gt=0, le=1, description="the correlation worth a fit")
    clear: float = Field(0.3, gt=0, le=1, description="the correlation that needs no caution")
    clear_by: float = Field(
        3.0, ge=1, description="if it is this many times the best of any other molecule"
    )
    keep_waters: bool = Field(True, description="leave the entry’s waters in the model")


class FindStructure:
    name: ClassVar[str] = "find-structure"
    version: ClassVar[str] = "1.0.0"
    question: ClassVar[str] = "assess"
    summary_version: ClassVar[str] = "assess/1"
    Settings: ClassVar[type[BaseModel]] = Settings
    wrappers: ClassVar[tuple[type, ...]] = ()
    uses_gpu: ClassVar[bool] = False
    reads_images: ClassVar[bool] = False
    time_limit_s: ClassVar[float] = 900.0
    needs: ClassVar[dict[str, str]] = {
        "merged": "result:merged",
        "candidate": "project_file|result:model*",
    }

    def run(self, ctx: Context) -> Output:
        st: Settings = ctx.settings
        try:
            data = intensities.read_data(ctx.inputs["merged"].path)
        except (RuntimeError, ValueError, OSError) as error:
            raise Failed("merged data", str(error)) from None
        lines = [
            f"{len(data.hkl)} reflections from {intensities.D_MAX:g} to 3 Å compared, "
            f"{data.space_group.hm}, cell {_cell(data.cell)}"
        ]
        found = {
            "looked_in": st.looked_in,
            "table_date": st.table_date,
            "within": st.within,
            "candidates": [],
        }
        if len(data.hkl) < intensities.FEWEST:
            raise self._negative(
                ctx, "too_few_reflections", "Too few reflections to compare.", found, lines
            )
        tried = []
        for n, given in enumerate(st.candidates, 1):
            file = ctx.inputs.get(f"candidate.{n}")
            if file is None:
                raise Failed("inputs", f"candidate.{n} is named and not given")
            one = self._compare(data, file, given)
            tried.append((one, file))
            said = one.get("problem") or f"{one['correlation']:.3f} indexed {one['indexing']}"
            lines.append(f"{one.get('entry') or one.get('job_id')}  {said}  {one['protein'] or ''}")
        lines += [f"{entry}  could not be fetched" for entry in st.missing]
        tried.sort(key=lambda t: -(t[0].get("correlation") or -1))
        found["candidates"] = [one for one, _ in tried[:MOST_LISTED]]
        found["candidates"] += [
            {"source": "pdb", "entry": e, "problem": "could not be fetched"}
            for e in st.missing[: MOST_LISTED - len(found["candidates"])]
        ]
        best, file = tried[0] if tried else ({}, None)
        top = best.get("correlation")
        if top is None or top < st.least:
            some = f"{len(tried)} with its cell {'was' if len(tried) == 1 else 'were'} compared"
            raise self._negative(
                ctx, "no_known_structure", f"No known structure fits: {some}.", found, lines
            )
        # A rival is another molecule that does nearly as well: entries of one protein can
        # be in groups of their own, so its sequence is looked at too.
        rivals = [
            f
            for one, f in tried
            if (one.get("correlation") or 0) * st.clear_by > top and one["group"] != best["group"]
        ]
        own = model.sequence(file.path) if rivals else []
        clear = top >= st.clear and all(model.alike(own, model.sequence(f.path)) for f in rivals)
        structure, removed = model.ready(model.read(file.path), waters=st.keep_waters)
        path = ctx.workdir / f"{best.get('entry') or 'earlier-model'}.cif"
        structure.make_mmcif_document().write_file(str(path))
        lines.append(f"chosen: {best.get('entry') or best.get('job_id')}, clear: {clear}")
        summary = {
            "known_structure": found
            | {
                "chosen": 0,
                "clear": clear,
                "removed": removed[:200],
                "waters_kept": st.keep_waters,
            }
        }
        return Output(
            summary=summary,
            files=[OutFile("model", path, "mmcif"), OutFile("log", _log(ctx, lines), "text")],
        )

    def _compare(self, data, file, given: Given) -> dict:
        one = {
            "source": "own" if given.job_id else "pdb",
            "entry": given.entry,
            "job_id": given.job_id,
            "origin": given.origin,
            "protein": given.protein if given.job_id else model.protein(file.path),
            "group": given.group or model.molecules(file.path) or given.entry or given.job_id,
            "cell_difference": given.cell_difference,
        }
        try:
            st = model.read(file.path)
            got = intensities.compare(data, model.bare(st))
        except (RuntimeError, ValueError, IndexError, MemoryError) as error:
            return one | {"problem": f"cannot be read: {error}"[:200]}
        one["space_group"] = st.spacegroup_hm or None
        if got is None:
            return one | {"problem": "cannot be laid on the data's lattice"}
        return one | {"correlation": round(got[0], 4), "indexing": got[1]}

    def _negative(self, ctx, reason, message, found, lines) -> Negative:
        return Negative(
            reason,
            message,
            {"known_structure": found},
            files=[OutFile("log", _log(ctx, [*lines, message]), "text")],
        )


def _cell(cell: gemmi.UnitCell) -> str:
    return " ".join(f"{v:.2f}" for v in cell.parameters)


def _log(ctx: Context, lines: list[str]):
    path = ctx.workdir / "find-structure.log"
    path.write_text("\n".join(lines) + "\n")
    return path
