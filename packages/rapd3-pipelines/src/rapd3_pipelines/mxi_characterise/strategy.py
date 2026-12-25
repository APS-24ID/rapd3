"""A snapshot's strategy: DIALS integrates its images, rapd3-strategy plans from them.

mxi finds the lattice but cannot integrate a wedge of one image, so DIALS does (ADR
0025). It indexes the wedges together first, which fixes the crystal best, and where
that fails, each alone. A solution counts only if it indexes enough of every wedge it
is from and its cell is still the one mxi found.

Whatever goes wrong here is said, never raised: the lattice stands without a plan.
"""

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from rapd3.runner.pipeline import Context
from rapd3.runner.programs import ProgramError
from rapd3_pipelines.mxi_characterise.lattice import reduced
from rapd3_pipelines.mxi_characterise.wedges import Wedge, image_numbers
from rapd3_pipelines.wrappers import dials as d
from rapd3_pipelines.wrappers.dials import Dials, DialsError
from rapd3_pipelines.wrappers.strategy import Strategy, StrategyError

STEP_LIMIT_S = 300.0  # a program that hangs costs the strategy, not the job
SAME_LENGTH = 0.03  # how far a cell edge may be from mxi's, as a fraction
SAME_ANGLE = 3.0  # and an angle, degrees
TOGETHER = 0.75  # the least of each wedge's spots a solution for all of them indexes


class NoPlan(Exception):
    """Why there is no strategy, for a person."""


@dataclass
class Planned:
    strategy: dict | None = None
    missing: str | None = None
    logs: list[tuple[str, Path]] = field(default_factory=list)


def plan(
    ctx: Context,
    settings,
    wedges: list[Wedge],
    spots: dict[int, int],
    p1: list[float],
) -> Planned:
    """The snapshot's strategy, or why there is none. `p1` is the cell mxi found."""
    out = Planned()
    limit = ctx.runner.timeout_s
    ctx.runner.timeout_s = min(limit, STEP_LIMIT_S)
    try:
        out.strategy = _plan(ctx, settings, wedges, spots, p1, out.logs)
    except NoPlan as error:
        out.missing = str(error)
    except DialsError as error:
        out.missing = f"DIALS stopped in {error.step}: {error.reason}"
    except (StrategyError, ProgramError) as error:
        out.missing = f"rapd3-strategy: {error}" if isinstance(error, StrategyError) else str(error)
    except (KeyError, ValueError, TypeError, IndexError, OSError) as error:
        out.missing = f"the strategy's files could not be read: {error!r}"
    finally:
        ctx.runner.timeout_s = limit
    return out


def _plan(ctx, st, wedges, spots, p1, logs) -> dict:
    if not st.exposure or not st.transmission:
        raise NoPlan("The collection's exposure and transmission were not sent.")
    folder = ctx.workdir / "strategy"
    folder.mkdir()
    strategy = Strategy(ctx.runner, folder=folder)
    if strategy.version is None:
        raise NoPlan("rapd3-strategy is not installed on this worker.")
    dials = Dials(ctx.runner, folder=folder, threads=ctx.threads)
    if dials.version is None:
        raise NoPlan("DIALS is not installed on this worker.")
    dials.logs = logs
    try:
        numbers = image_numbers(wedges, ctx.dataset.first)
        found = [sum(spots.get(n, 0) for n in ns) for ns in numbers]
        used = [k for k, count in enumerate(found) if count >= st.min_spots]
        for k in used:
            import_wedge(dials, ctx.dataset.master, wedges[k], numbers[k], f"wedge{k}.expt")
            if st.beam_centre:
                move_beam(folder / f"wedge{k}.expt", st.beam_centre)
            dials.run(
                "find_spots",
                f"wedge{k}.expt",
                f"output.reflections=strong{k}.refl",
                writes=f"strong{k}.refl",
                threaded=True,
                label=f"wedge{k}",
            )
        taken = _index(dials, used, p1, st.min_fraction)
        dials.run(
            "refine_bravais_settings", "indexed.expt", "indexed.refl", writes="bravais_summary.json"
        )
        number, setting = best_setting(dials.json("bravais_summary.json"))
        dials.run(
            "reindex",
            "indexed.refl",
            f"change_of_basis_op={setting['cb_op']}",
            "output.reflections=reindexed.refl",
            writes="reindexed.refl",
        )
        dials.run(
            "refine",
            f"bravais_setting_{number}.expt",
            "reindexed.refl",
            "scan_varying=False",
            "detector.fix=distance",  # a snapshot cannot tell it from the cell
            writes="refined.expt",
            threaded=True,
        )
        dials.run(
            "integrate", "refined.expt", "refined.refl", writes="integrated.refl", threaded=True
        )
        planned = strategy.plan(
            "integrated.expt",
            "integrated.refl",
            exposure=st.exposure,
            transmission=st.transmission / 100,
            options=options(st),
        )
    finally:
        for path in folder.glob("*.refl"):
            path.unlink(missing_ok=True)
        if strategy.log:
            logs.append(("rapd3-strategy plan", strategy.log))
    images = [n for k in taken for n in numbers[k]]
    return summary(planned, setting["bravais"], images, st)


def import_wedge(dials: Dials, master: Path, w: Wedge, numbers: list[int], output: str) -> None:
    """One wedge at the angles the collection used, whatever the master says."""
    dials.run(
        "import",
        str(master),
        f"image_range={numbers[0]},{numbers[-1]}",
        f"geometry.scan.oscillation={w.start:g},{w.width:g}",
        f"output.experiments={output}",
        writes=output,
        label=Path(output).stem,
    )


def move_beam(expt: Path, centre: tuple[float, float]) -> None:
    """Move the detector of an experiment list so the beam meets it at `centre` (mm
    along its fast and slow axes)."""
    doc = json.loads(expt.read_text())
    now = d.read_experiment(doc)["beam_centre"]
    panel = doc["detector"][0]["panels"][0]
    fast, slow = np.array(panel["fast_axis"]), np.array(panel["slow_axis"])
    shift = fast * (now[0] - centre[0]) + slow * (now[1] - centre[1])
    panel["origin"] = [float(v) for v in np.array(panel["origin"]) + shift]
    expt.write_text(json.dumps(doc))


def _index(dials: Dials, used: list[int], p1: list[float], least: float) -> list[int]:
    """Index the wedges together, or failing that each alone; the wedges the solution
    kept as `indexed.expt` and `indexed.refl` is from.

    DIALS is given the cell mxi found and searches for its orientation. Left to find the
    cell too, it failed on most trials of three real pairs, a tenth of a millimetre in
    the beam centre deciding which; given it, it failed on none (ADR 0025).
    """
    tries = ([used] if len(used) > 1 else []) + [[k] for k in used]
    best: tuple[float, list[int]] | None = None
    for ks in tries:
        name = "-".join(map(str, ks))
        try:
            text = dials.run(
                "index",
                *(
                    f"{kind}{k}.{end}"
                    for k in ks
                    for kind, end in (("wedge", "expt"), ("strong", "refl"))
                ),
                *(["joint_indexing=True"] if len(ks) > 1 else []),
                "detector.fix=distance",
                "indexing.method=real_space_grid_search",
                f"unit_cell={','.join(f'{v:.3f}' for v in p1)}",
                "space_group=P1",
                f"output.experiments=indexed{name}.expt",
                f"output.reflections=indexed{name}.refl",
                writes=f"indexed{name}.expt",
                threaded=True,
                label=f"wedge{name}",
            )
        except DialsError as error:
            if error.negative is None and not error.stopped:
                raise
            continue
        fractions = d.fractions_indexed(text, len(ks))
        if len(fractions) < len(ks) or min(fractions) < (TOGETHER if len(ks) > 1 else least):
            continue
        if not same_cell(cell_of(dials.json(f"indexed{name}.expt")), p1):
            continue
        if best is None or min(fractions) > best[0]:
            best = (min(fractions), ks)
        if len(ks) > 1:
            break  # the wedges together fix the crystal better than one
    if best is None:
        raise NoPlan(
            "DIALS could not index the images with the lattice shown. If this keeps "
            "happening, the beam centre in the image files may be wrong."
        )
    name = "-".join(map(str, best[1]))
    for end in ("expt", "refl"):
        (dials.folder / f"indexed{name}.{end}").rename(dials.folder / f"indexed.{end}")
    return best[1]


def cell_of(expt: dict) -> list[float]:
    crystal = expt["crystal"][0]
    a, b, c = (np.array(crystal[f"real_space_{k}"], float) for k in "abc")

    def angle(u, v):
        return math.degrees(math.acos(u @ v / np.linalg.norm(u) / np.linalg.norm(v)))

    return [*(float(np.linalg.norm(v)) for v in (a, b, c)), angle(b, c), angle(a, c), angle(a, b)]


def same_cell(one: list[float], other: list[float]) -> bool:
    """Whether two cells are one lattice, to within what thin wedges can say. Reduced
    angles near 90° may come out on either side of it."""
    a, b = (reduced(tuple(c)).parameters for c in (one, other))
    lengths = all(abs(x - y) <= SAME_LENGTH * y for x, y in zip(a[:3], b[:3], strict=True))
    return lengths and all(
        min(abs(x - y), abs(180 - x - y)) <= SAME_ANGLE for x, y in zip(a[3:], b[3:], strict=True)
    )


def best_setting(bravais: dict) -> tuple[int, dict]:
    """The highest lattice symmetry DIALS recommends: the last of its numbered settings."""
    number = max(int(k) for k, v in bravais.items() if v.get("recommended") or int(k) == 1)
    return number, bravais[str(number)]


def options(st) -> list[str]:
    """What the site and the job say, as rapd3-strategy's options."""
    out = ["--space-group", st.space_group] if st.space_group else []
    hw = st.hardware
    if hw is None:
        return out
    if hw.distance_limits:
        out += ["--distance-limits", *(f"{v:g}" for v in hw.distance_limits)]
    for name, value in (
        ("--min-exposure", hw.min_exposure),
        ("--max-speed", hw.max_speed),
        ("--min-transmission", hw.min_transmission and hw.min_transmission / 100),
        ("--min-oscillation", hw.min_oscillation),
        ("--max-time", hw.max_time),
    ):
        if value is not None:
            out += [name, f"{value:g}"]
    return out


def _figure(value) -> float | None:
    return round(float(value), 4) if value is not None and math.isfinite(value) else None


def _percent(value) -> float | None:
    return None if value is None else min(100.0, round(100 * value, 2))


def _collection(p: dict) -> dict:
    return {
        **{k: _figure(p[k]) for k in ("start", "range", "oscillation", "exposure")},
        "images": p["images"],
        "transmission": _figure(100 * p["transmission"]),
        "distance": round(p["distance"], 1),
        "time": round(p["time"], 1),
        "d_cc_half": _figure(p.get("cc_half_limit")),
        "d_i_over_sigma": _figure(p.get("isigma_limit")),
        "completeness": _percent(p.get("completeness")),
        "anom_completeness": _percent(p.get("anomalous_pairs")),
        "multiplicity": _figure(p.get("multiplicity")),
        "limited_by": p.get("limited_by") or [],
        "notes": [*(p.get("notes") or []), *(p.get("warnings") or [])],
    }


def summary(found: dict, bravais: str, images: list[int], st) -> dict:
    """rapd3-strategy's plan as the contract has it: transmission and completeness in
    percent."""
    given = st.hardware.model_dump(exclude_none=True) if st.hardware else {}
    plans = found["plans"]
    # What the plans themselves say is not said again for the whole.
    said = {n for p in plans.values() for n in p.get("notes") or []}
    return {
        "native": _collection(plans["native"]),
        "anomalous": _collection(plans["anomalous"]),
        "point_group": plans["native"]["symmetry"],
        "lattice": bravais,
        "from_images": images,
        "assumed_limits": [k for k in type(st).hardware_names() if k not in given],
        "notes": [w for w in found.get("warnings") or [] if w not in said],
    }


__all__ = ["Planned", "import_wedge", "plan"]
