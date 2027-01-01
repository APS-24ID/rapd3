"""The DIALS wrapper: its programs' command lines, their files, and how they fail.

Each step is a program of its own, which reads the experiments and reflections the last
one wrote and writes its own. The figures are read from their JSON and from the
experiment file, which is JSON too; two that are only printed, the limit
`dials.estimate_resolution` finds and the spots indexed, are read from the logs.

DIALS is a part of CCP4 and is also had by itself; from CCP4 it takes CCP4's environment.
"""

import json
import math
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

import gemmi
import numpy as np

from rapd3.runner.programs import Runner
from rapd3_pipelines import reduction as r
from rapd3_pipelines.plots import screw_axis
from rapd3_pipelines.wrappers.ccp4 import LIKELY, ccp4_environment

_VERSION = re.compile(r"DIALS (\d+(?:\.\d+)+)")

# What a step says when it is the crystal's answer, not trouble with the software: by
# step, the contract's reason. Anything else a step stops with is a failure.
NEGATIVE = {
    "index": (
        (re.compile(r"too few reflections|not enough reflections", re.I), "too_few_spots"),
        (
            re.compile(
                r"no suitable (?:lattice|indexing solution)|no crystal models remaining"
                r"|no reflections left to index",
                re.I,
            ),
            "could_not_index",
        ),
    ),
    "refine": ((re.compile(r"too few reflections|not enough reflections", re.I), "too_few_spots"),),
    "integrate": (
        (
            re.compile(r"no reflections (?:were )?(?:integrated|predicted)", re.I),
            "could_not_integrate",
        ),
    ),
    # Where too few reflections had a profile fitted, integration ends well and this says so.
    "symmetry": (
        (re.compile(r"absence of profile fitted reflections", re.I), "could_not_integrate"),
    ),
    "scale": (
        (
            re.compile(
                r"no (?:suitable |valid )?reflections|too few reflections"
                r"|not enough reflections",
                re.I,
            ),
            "too_few_reflections",
        ),
    ),
}

# The table DIALS and xia2 give of the shells named overall, low and high: its rows by
# our names.
TABLE = {
    "d_res_low": "Low resolution limit",
    "d_res_high": "High resolution limit",
    "number_obs": "Total observations",
    "number_unique": "Total unique",
    "percent_possible": "Completeness",
    "multiplicity": "Multiplicity",
    "mean_i_over_sigma": "I/sigma",
    "r_merge": "Rmerge(I)",
    "r_meas": "Rmeas(I)",
    "r_pim": "Rpim(I)",
    "cc_half": "CC half",
    "anom_percent_possible": "Anomalous completeness",
    "anom_multiplicity": "Anomalous multiplicity",
    "cc_anom": "Anomalous correlation",
    "anom_slope": "Anomalous slope",
}


class DialsError(Exception):
    """A step stopped: which, its reason, and the contract's negative reason if that is
    what it amounts to."""

    def __init__(
        self, step: str, reason: str, negative: str | None = None, *, stopped: bool = False
    ):
        super().__init__(f"dials.{step}: {reason}")
        self.stopped = stopped  # it ended by itself, rather than killed or writing nothing
        self.step = step
        self.reason = reason
        self.negative = negative


def parse_version(text: str) -> str | None:
    m = _VERSION.search(text)
    return m.group(1) if m else None


def stopped_because(text: str) -> str:
    """The last line of the log, where DIALS says why it stopped."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return re.sub(r"^(?:Sorry|Error|RuntimeError|ValueError): ", "", lines[-1]) if lines else ""


class Dials:
    program: ClassVar[str] = "dials"
    executable: ClassVar[str] = "dials.version"  # there is none named dials
    minimum: ClassVar[str] = "3.14"  # the first whose dials.merge makes a free set

    def __init__(self, runner: Runner, *, folder: Path, threads: int = 0):
        self.runner = runner
        self.folder = folder
        self.threads = threads
        self.env = ccp4_environment("dials.version")
        self.version = runner.version(self.program, lambda _p: self.probe())
        self.logs: list[tuple[str, Path]] = []

    @staticmethod
    def probe(executable: str = "dials.version") -> str | None:
        try:
            done = subprocess.run(
                [executable],
                capture_output=True,
                text=True,
                timeout=120,  # its first start, before Python has cached it, is slow
                env={**os.environ, **ccp4_environment(executable)},
                stdin=subprocess.DEVNULL,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return parse_version(done.stdout + "\n" + done.stderr)

    def run(
        self,
        step: str,
        *args: str,
        writes: str,
        threaded: bool = False,
        label: str | None = None,
    ) -> str:
        """Run `dials.<step>`, which is to write the file `writes`; what it printed. A
        `label` keeps the logs of a step run more than once apart."""
        command = [f"dials.{step}", *args]
        if threaded and self.threads:
            command.append(f"nproc={self.threads}")
        name = f"dials.{step}.{label}.out" if label else f"dials.{step}.out"
        call = self.runner.run(
            command, log_name=name, version=self.version, cwd=self.folder, env=self.env
        )
        log = Path(call.log)
        self.logs.append((f"dials.{step} {label}" if label else f"dials.{step}", log))
        text = log.read_text(errors="replace")
        if call.ok and (self.folder / writes).is_file():
            return text
        killed = call.returncode is not None and call.returncode < 0
        reason = stopped_because(text) or f"ended with status {call.returncode}"
        if call.ok:
            reason = f"finished but wrote no {writes}"
        patterns = () if killed else NEGATIVE.get(step, ())
        negative = next((n for p, n in patterns if p.search(text)), None)
        raise DialsError(step, reason, negative, stopped=not (call.ok or killed))

    def json(self, name: str) -> dict:
        return json.loads((self.folder / name).read_text())


def spots_found(text: str) -> int | None:
    found = re.findall(r"^Saved (\d+) reflections to", text, re.M)
    return int(found[-1]) if found else None


def rmsd(text: str) -> tuple[float, float] | None:
    """How far, in pixels, the spots are from where the last model puts them: x and y."""
    tables = re.findall(
        r"\|\s+\(px\) \|\s+\(px\) \|.*\n\|[-+]+\|\n"
        r"\|\s+\d+ \|\s+\d+ \|\s+([\d.]+) \|\s+([\d.]+) \|",
        text,
    )
    return (float(tables[-1][0]), float(tables[-1][1])) if tables else None


def suggested_limit(text: str) -> float | None:
    """Where the curve `dials.estimate_resolution` fits to CC½ falls to the limit asked."""
    found = re.search(r"^Resolution cc_half:\s+([\d.]+)", text, re.M)
    return float(found.group(1)) if found else None


def read_reach(resolution_json: dict) -> float | None:
    """How far the scaled data go, Å, from what `dials.estimate_resolution` plotted."""
    lines = (resolution_json.get("cc_half") or {}).get("data") or [{}]
    furthest = max(lines[0].get("x") or [0])
    return 1 / math.sqrt(furthest) if furthest > 0 else None


def read_symmetry(symmetry_json: dict) -> dict:
    """The Laue group chosen, by its symbol, and how likely `dials.symmetry` holds it."""
    best = next(iter(symmetry_json.get("subgroup_scores") or []), None)
    if not best:
        return {}
    operations = gemmi.symops_from_hall(best["patterson_group"])
    group = gemmi.find_spacegroup_by_ops(operations)
    return {
        "laue_group": group.hm if group else None,
        "laue_confidence": best.get("likelihood"),
    }


def equally_likely(symmetry_log: str) -> list[str]:
    """The space groups the systematic absences cannot tell from the one chosen."""
    said = re.findall(r"space groups? ([^.]+?) (?:is|are) equally likely", symmetry_log)
    names = [n.strip() for part in said for n in re.split(r", | and | & |space groups? ", part)]
    return [n for n in names if gemmi.find_spacegroup_by_name(n)]


def strong_by_image(find_spots_log: str) -> dict[int, float | None]:
    """The strong pixels `dials.find_spots` found on each image."""
    found = re.findall(r"^Found (\d+) strong pixels on image (\d+)", find_spots_log, re.M)
    return {int(image): float(n) for n, image in found}


def _rows(text: str) -> tuple[list[str], list[list[str]]]:
    """The first table DIALS drew in the text: its headings, each on one line, and rows."""
    head: list[list[str]] = []
    rows: list[list[str]] = []
    rules = 0
    for line in text.splitlines():
        line = line.strip()
        if re.match(r"[+|]-", line):
            rules += 1
            if rules == 3:
                break
        elif rules and line.startswith("|"):
            (head if rules == 1 else rows).append([c.strip() for c in line.strip("|").split("|")])
        elif rules:
            break
    if not head:
        return [], []
    return [" ".join(filter(None, parts)) for parts in zip(*head, strict=True)], rows


BY_IMAGE = {"i_over_sigma": "I/sigI (prf)", "profile_cc": "CC prf", "rmsd": "RMSD XY"}


def integrated_by_image(integrate_log: str) -> dict[str, dict[int, float | None]]:
    """From the last "Summary vs image number" of `dials.integrate`: the mean I/σ(I) and
    correlation of the profiles fitted on each image, and how far, in pixels, its spots
    are from where they were predicted. An image with none fitted has none of these."""
    start = integrate_log.rfind("Summary vs image number")
    names, rows = _rows(integrate_log[start:]) if start >= 0 else ([], [])
    out: dict[str, dict[int, float | None]] = {k: {} for k in BY_IMAGE}
    for values in rows:
        row = dict(zip(names, values, strict=True))
        if row["ID"] != rows[0][names.index("ID")]:
            continue  # another crystal on the same images
        for key, name in BY_IMAGE.items():
            fitted = _number(row["# prf"])
            out[key][int(row["Image"])] = _number(row[name]) if fitted else None
    return out


def _axis(op: gemmi.Op, best: gemmi.Op, least: gemmi.Op) -> tuple[int, str]:
    """An element's order, and its axis in the cell chosen, as "a" or "a−b".

    `op` acts on the coordinates of the least cell; `least` takes the input cell's
    coordinates to that one's; `best` gives the axes of the cell chosen by the input's.
    """
    rotation = np.array(op.rot) / op.DEN
    rotation = rotation * round(float(np.linalg.det(rotation)))
    order = {3: 1, -1: 2, 0: 3, 1: 4, 2: 6}[round(float(np.trace(rotation)))]
    # The sum of its powers takes any direction onto the axis
    onto = sum(np.linalg.matrix_power(rotation, n) for n in range(order))
    along = max(onto.T, key=lambda v: abs(v).sum())
    along = np.linalg.inv(np.array(least.rot) / least.DEN) @ along
    along = np.linalg.inv((np.array(best.rot) / best.DEN).T) @ along
    along = along / min(abs(v) for v in along if abs(v) > 1e-6)
    steps = [round(float(v)) for v in along]
    if next(v for v in steps if v) < 0:
        steps = [-v for v in steps]
    said = ""
    for n, name in zip(steps, "abc", strict=True):
        if n:
            said += ("−" if n < 0 else "+" if said else "") + (str(abs(n)) if abs(n) > 1 else "")
            said += name
    return order, said


def _to_least(symmetry_json: dict) -> gemmi.Op:
    """What takes the input cell's coordinates to the least cell's. DIALS gives it for each
    dataset, in a list, and as the new axes ("a,b,c"), not as coordinates ("x,y,z")."""
    given = symmetry_json["cb_op_inp_min"]
    text = given if isinstance(given, str) else given[0]
    op = gemmi.Op(text)
    if "a" not in text:
        return op
    op = op.inverse()
    op.rot = op.transposed_rot()
    return op


def read_elements(symmetry_json: dict) -> list[dict]:
    """How well each symmetry element of the lattice is seen in the data."""
    least = _to_least(symmetry_json)
    best = gemmi.Op(symmetry_json["subgroup_scores"][0]["cb_op"])
    out = []
    for score in symmetry_json["sym_op_scores"]:
        op = gemmi.Op(score["operator"])
        if op == gemmi.Op("x,y,z"):
            continue
        order, along = _axis(op, best, least)
        out.append(
            {
                "element": f"{order}-fold {along}",
                "cc": round(score["cc"], 3),
                "z_cc": round(score["z_cc"], 2),
                "present": score["likelihood"] > LIKELY,
            }
        )
    return out


def read_screw_axes(log: str) -> list[dict]:
    """DIALS's table of systematic absences, from the log of `dials.merge` or
    `dials.symmetry`: the mean I/σ(I) of the reflections each screw axis leaves present
    and of those it makes absent, and its score, 1 for an axis that is there."""
    start = re.search(r"^\+-.*\n\|\s*Screw axis ", log, re.M)
    names, rows = _rows(log[start.start() :]) if start else ([], [])
    out = []
    for values in rows:
        row = dict(zip(names, values, strict=True))
        named = re.fullmatch(r"(\d)(\d)(\w)", row["Screw axis"])
        out.append(
            {
                "axis": screw_axis(*named.groups()) if named else row["Screw axis"],
                "present": _number(row["<I/sig> present"]),
                "absent": _number(row["<I/sig> absent"]),
                "score": _number(row["Score"]),
            }
        )
    return out


def read_table(text: str) -> dict[str, list[float | None]]:
    """The table of merging statistics by its rows: overall, low and high. A row may have
    only the first. A column of the limit DIALS would suggest is left out."""
    lines = text.splitlines()
    head = next((i for i, x in enumerate(lines) if "Overall" in x.split()), None)
    if head is None:
        return {}
    names = lines[head].split()
    out: dict[str, list[float | None]] = {}
    for line in lines[head + 1 :]:
        found = re.match(r"(\S.*?)\s{2,}(\S.*)$", line.rstrip())
        if not found:
            continue
        values = [_number(v) for v in found.group(2).split()]
        row = dict(zip(names, values, strict=False))
        if len(values) == 1:
            out[found.group(1)] = values
        else:
            out[found.group(1)] = [row.get(n) for n in ("Overall", "Low", "High")]
    return out


def _number(text: str) -> float | None:
    try:
        return float(text.rstrip("*"))
    except ValueError:
        return None


def named(table: dict, i: int) -> dict:
    """Column `i` of the table: overall, low, high. A row may have only the first."""
    got = {k: table.get(name) or [] for k, name in TABLE.items()}
    return r.shell({k: v[i] if i < len(v) else None for k, v in got.items()})


def read_statistics(merging: dict) -> tuple[dict, list[dict]]:
    """The overall figures and those of each shell, low to high resolution, from cctbx's
    merging statistics, which DIALS and xia2 write, in reduce/1's names."""

    def figures(at: Callable[[str], Any]) -> dict:
        low, high = at("d_star_sq_max"), at("d_star_sq_min")
        # cctbx names these by d, not d*: "max" is the smallest d*², the low resolution
        low, high = min(low, high), max(low, high)
        percent = lambda v: None if v is None else 100 * v  # noqa: E731
        completeness = at("completeness")
        return {
            "d_res_low": 1 / math.sqrt(low) if low > 0 else None,
            "d_res_high": 1 / math.sqrt(high),
            "number_obs": at("n_obs"),
            "number_unique": at("n_uniq"),
            "percent_possible": completeness,
            "multiplicity": at("multiplicity"),
            "mean_i_over_sigma": at("i_over_sigma_mean"),
            "r_merge": at("r_merge"),
            "r_meas": at("r_meas"),
            "r_pim": at("r_pim"),
            "cc_half": at("cc_one_half"),
            "cc_anom": at("cc_anom"),
            "anom_percent_possible": percent(at("anom_completeness")),
        }

    overall = figures(lambda k: merging["overall"].get(k))
    n = len(merging["d_star_sq_min"])
    shells = [
        figures(lambda k, i=i: (merging.get(k) or [None] * n)[i])  # noqa: B023
        for i in range(n)
    ]
    return overall, sorted(shells, key=lambda s: -s["d_res_high"])


def read_experiment(expt: dict) -> dict:
    """The refined geometry, mosaicity and error model from DIALS's experiment file."""
    out: dict[str, Any] = {}
    if expt.get("profile"):
        out["sigma_m"] = expt["profile"][0].get("sigma_m")
    if expt.get("scaling_model"):
        parameters = expt["scaling_model"][0].get("configuration_parameters") or {}
        out["error_model"] = parameters.get("error_model_parameters")
    panels = (expt.get("detector") or [{}])[0].get("panels") or []
    if len(panels) == 1 and expt.get("beam"):
        panel = panels[0]
        fast, slow = np.array(panel["fast_axis"]), np.array(panel["slow_axis"])
        origin, normal = np.array(panel["origin"]), np.cross(fast, slow)
        # A dxtbx beam's direction points back to the source.
        beam = -np.array(expt["beam"][0]["direction"])
        out["distance"] = abs(float(origin @ normal))
        if abs(beam @ normal) > 1e-6:
            hit = beam * (origin @ normal) / (beam @ normal) - origin
            out["beam_centre"] = [float(hit @ fast), float(hit @ slow)]
        out["wavelength"] = expt["beam"][0].get("wavelength")
    return out


def fraction_indexed(index_log: str) -> float | None:
    """The spots given an index, of all of them, from DIALS's last table of them."""
    return next(iter(fractions_indexed(index_log, 1)), None)


def fractions_indexed(index_log: str, sweeps: int) -> list[float]:
    """The same for each of the sweeps indexed together, which are the last table's rows."""
    rows = re.findall(r"^\|\s+\d+ \|\s+(\d+) \|\s+(\d+) \|\s+[\d.]+ \|", index_log, re.M)
    counts = [(int(a), int(b)) for a, b in rows[-sweeps:]]
    return [a / (a + b) for a, b in counts if a + b]
