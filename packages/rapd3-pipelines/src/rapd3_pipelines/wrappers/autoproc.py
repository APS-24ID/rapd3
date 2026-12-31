"""The autoPROC wrapper: its command line, its files, its version and how it fails.

autoPROC (Global Phasing) processes a dataset from start to end with XDS, POINTLESS and
AIMLESS, then gives the data two treatments: an ordinary, isotropic cut, and STARANISO's
anisotropic one. It writes the figures of each as ISPyB's XML (`autoPROC.xml` and
`autoPROC_staraniso.xml`), and those by resolution as a table (`*.stats`). It needs its
own licence, and XDS and CCP4; rapd3 has none of them.

Its command is `process`, a name other programs may have too, so a program of that name
is taken for autoPROC only if it says it is.
"""

import os
import re
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import gemmi

from rapd3.runner.programs import Runner
from rapd3_pipelines.nxmx import GeometryError, as_dectris_writes, link_images, read_geometry
from rapd3_pipelines.wrappers.ccp4 import LIKELY, element_name
from rapd3_pipelines.wrappers.xds import MOST, PER_JOB, find_plugin

NAME = "rapd"  # what the run is called, and so the folder of its files
# "Version:  1.0.5 <date>" of a release, or "Version:  autoPROC 20260424" of a snapshot,
# whose date counts as later than any release.
_VERSION = re.compile(r"Version:\s*(?:autoPROC\s+(\d{8})\b|v?(\d+(?:\.\d+)+))")
_LICENCE = re.compile(
    r"^.*(?:licen[cs]e.*(?:expired|missing|invalid|not found)"
    r"|(?:no valid|no|missing|expired|invalid) licen[cs]e).*$",
    re.I | re.M,
)

# The files that show how far it has come, as each appears.
SIGNS = (
    ("COLSPOT.LP", "find"),
    ("IDXREF.LP", "index"),
    ("INTEGRATE.LP", "integrate"),
    ("CORRECT.LP", "correct"),
    ("aimless*.log", "scale"),
    ("staraniso*", "staraniso"),
)


class AutoprocError(Exception):
    """autoPROC stopped, or wrote no result: its reason, if it gave one, and its status."""

    def __init__(self, reason: str, returncode: int | None):
        super().__init__(f"autoPROC: {reason}")
        self.reason = reason
        self.returncode = returncode


def _help(executable: str) -> str:
    try:
        done = subprocess.run(
            [executable, "-h"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout + done.stderr


def _is_autoproc(text: str) -> bool:
    return bool(re.search(r"autoPROC|Global Phasing", text, re.I))


def parse_version(text: str) -> str | None:
    found = _VERSION.search(text)
    return (found.group(1) or found.group(2)) if found and _is_autoproc(text) else None


@dataclass
class AutoprocRun:
    """A run's folder, and the files it left there or under its own name."""

    folder: Path

    def find(self, name: str) -> Path | None:
        for place in (self.folder, self.folder / NAME):
            if (place / name).is_file():
                return place / name
        return min(self.folder.rglob(name), key=lambda p: len(p.parts), default=None)

    def latest(self, name: str) -> Path | None:
        """The newest file of that name: a step's report, which it runs more than once."""
        found = [p for p in self.folder.rglob(name) if p.is_file()]
        return max(found, key=lambda p: p.stat().st_mtime, default=None)


class Process:
    """autoPROC's `process`."""

    program: ClassVar[str] = "process"
    minimum: ClassVar[str | None] = "1.0.5"  # the version whose files this was written for

    def __init__(self, runner: Runner, *, threads: int = 0, executable: str = "process"):
        self.runner = runner
        self.threads = threads
        self.executable = executable
        self.version = runner.version(self.program, lambda _p: self.probe(executable))

    @staticmethod
    def probe(executable: str = "process") -> str | None:
        return parse_version(_help(executable))

    @staticmethod
    def problem(executable: str = "process") -> str | None:
        """Why the `process` here cannot be used, or None."""
        said = _help(executable)
        if not _is_autoproc(said):
            return "the `process` found here is not autoPROC"
        found = _LICENCE.search(said)
        return f"autoPROC: {found.group(0).strip(' #*!')}" if found else None

    def run(
        self,
        master: Path,
        first: int,
        last: int,
        *,
        folder: Path,
        d_min: float | None = None,
        space_group: str | None = None,
        cell: list[float] | None = None,
        anomalous: bool = False,
        begun: Callable[[str], None] = lambda step: None,
    ) -> AutoprocRun:
        """Process the images. `begun` is told each step as its first file appears."""
        master = Path(master)
        images = self.runner.workdir / "images"
        axis = None
        try:
            geometry = read_geometry(master)
            if adapted := as_dectris_writes(master, images, geometry):
                master, axis = adapted, geometry.axis
        except (GeometryError, OSError):
            pass  # autoPROC may still know the file for itself
        if axis is None and re.search(r"[,\s]", str(master)):  # which would end an item of -Id
            master = link_images(master, images, "x" + master.suffix)
        command = [
            self.executable,
            "-B",
            "-d",
            str(folder),
            "-Id",
            f"{NAME},{master.parent},{master.name},{first},{last}",
            *("-M", "ReportingInlined"),
            "-ANO" if anomalous else "-noANO",
        ]
        if d_min:
            command += ["-R", "200.0", f"{d_min:g}"]
        if space_group:
            command.append(f"symm={space_group.replace(' ', '')}")
        if cell:
            command.append(f"cell={' '.join(f'{v:g}' for v in cell)}")
        cores = self.threads or os.cpu_count() or 1
        jobs = min(MOST, max(1, cores // PER_JOB))
        command += [
            *("-nthreads", str(cores)),
            f"autoPROC_XdsKeyword_MAXIMUM_NUMBER_OF_JOBS={jobs}",
            f"autoPROC_XdsKeyword_MAXIMUM_NUMBER_OF_PROCESSORS={min(MOST, max(1, cores // jobs))}",
        ]
        if axis:  # which is said nowhere in that form, and which way it turns
            turned = " ".join(f"{v:.6f}" for v in axis)
            command.append(f"autoPROC_XdsKeyword_ROTATION_AXIS={turned}")
        plugin = find_plugin()
        if plugin:
            command.append(f"autoPROC_XdsKeyword_LIB={plugin}")
        told: list[str] = []

        def follow() -> None:
            for pattern, step in SIGNS:
                if step not in told and next(folder.rglob(pattern), None):
                    told.append(step)
                    begun(step)

        call = self.runner.run(
            command,
            log_name="autoproc.log",
            version=self.version,
            env={"autoPROC_HIGHLIGHT": "no"},
            watch=follow,
            watch_s=10.0,
        )
        done = AutoprocRun(folder)
        if done.find("autoPROC.xml") and done.find("truncate-unique.mtz"):
            return done
        text = Path(call.log).read_text(errors="replace")
        raise AutoprocError(
            read_error(text) or "finished but wrote no merged data", call.returncode
        )


def read_error(text: str) -> str | None:
    """The last thing it called an error, on one line."""
    lines = [x.strip(" *#!") for x in text.splitlines()]
    said = [x for x in lines if re.search(r"\berror\b|licen[cs]e.*(?:expired|missing)", x, re.I)]
    said = [re.sub(r"^\W*error\W*", "", x, flags=re.I).strip() or x for x in said]
    return said[-1][:500] if said else None


# What it prints, and writes in no other file rapd3 knows of


def read_spots(text: str) -> dict:
    """The spots it found, those of them in the ranges where ice diffracts, and the most
    ice rings it took to be active in any of its treatments of the data."""
    out: dict[str, int] = {}
    if found := re.search(r"Number of spots \(total\)\s*:\s*(\d+)", text):
        out["found"] = int(found.group(1))
    if found := re.search(r"within ice-ring ranges\s*:\s*(\d+)", text):
        out["in_ice_ranges"] = int(found.group(1))
    if rings := re.findall(r"Number of active ice-rings[^=\n]*=\s*(\d+)", text):
        out["ice_rings"] = max(map(int, rings))
    return out


_ELEMENT = re.compile(
    r"^\s*\d+\s+([\d.]+)\s+-?[\d.]+\s+(-?[\d.]+)\s+\d+\s+(-?[\d.]+)\s+\**\s*(\d-fold.*)$", re.M
)


def read_elements(text: str) -> list[dict]:
    """How well each symmetry element of the lattice is seen in the data, from the last
    table of POINTLESS's that it repeats."""
    start = text.rfind("Scores for each symmetry element")
    rows = _ELEMENT.findall(re.split(r"Best Solution", text[start:])[0]) if start >= 0 else []
    return [
        {
            "element": element_name(said),
            "cc": float(cc),
            "r_meas": float(r_meas),
            "present": float(likelihood) > LIKELY,
        }
        for likelihood, cc, r_meas, said in rows
    ]


def read_untested(text: str) -> list[tuple[str, str, str | None]]:
    """The programs it warns are newer than those it was tested with: each one's name, its
    version here, and the newest tested. XDS's versions are dates."""
    said = " ".join(text.split())
    out = []
    for name, here, rest in re.findall(
        r"WARNING : (\w+) version (\([^)]*\)|\S+) found\. This (?:is a|seems) newer(.{0,200})", said
    ):
        tested = re.search(r"tested(?: with)? \(([^)]*)\)", rest)
        here, against = (
            re.sub(r", built on.*", "", v).strip("()") if v else None
            for v in (here, tested and tested.group(1))
        )
        if name not in (n for n, _, _ in out):
            out.append((name, here, against))
    return out


# Its figures

STATISTICS = {
    "d_res_low": "resolutionLimitLow",
    "d_res_high": "resolutionLimitHigh",
    "number_obs": "nTotalObservations",
    "number_unique": "nTotalUniqueObservations",
    "percent_possible": "completeness",
    "percent_possible_ellipsoidal": "completenessEllipsoidal",
    "multiplicity": "multiplicity",
    "mean_i_over_sigma": "meanIOverSigI",
    "r_merge": "rMerge",
    "r_meas": "rMeasAllIPlusIMinus",
    "r_pim": "rPimAllIPlusIMinus",
    "cc_half": "ccHalf",
    "anom_percent_possible": "anomalousCompleteness",
    "anom_multiplicity": "anomalousMultiplicity",
    "cc_anom": "ccAnomalous",
}
SHELLS = {"overall": "overall", "innerShell": "inner", "outerShell": "outer"}


def _number(text: str | None) -> float | None:
    try:
        return float((text or "").strip())
    except ValueError:
        return None


def _figures(element: ET.Element) -> dict[str, Any]:
    out = {k: _number(element.findtext(tag)) for k, tag in STATISTICS.items()}
    for key in ("number_obs", "number_unique"):
        out[key] = None if out[key] is None else int(out[key])
    return out


def as_percent(rows: list[dict]) -> None:
    """Completeness as a percentage, in a file that may give it as a fraction: a whole
    dataset is never 1% complete, so one at or below 1 is a fraction."""
    keys = ("percent_possible", "percent_possible_ellipsoidal", "anom_percent_possible")
    seen = [r[k] for r in rows for k in keys if r.get(k) is not None]
    if seen and max(seen) <= 1.0:
        for row in rows:
            for k in keys:
                row[k] = None if row.get(k) is None else 100 * row[k]


def read_xml(path: Path) -> dict[str, Any]:
    """One treatment's figures, from ISPyB's XML as autoPROC writes it."""
    root = ET.parse(path).getroot()
    out: dict[str, Any] = {}
    for element in root.iter("AutoProcScalingStatistics"):
        name = SHELLS.get((element.findtext("scalingStatisticsType") or "").strip())
        if name:
            out[name] = _figures(element)
    as_percent([out[n] for n in SHELLS.values() if n in out])
    result = root.find("AutoProc")
    if result is not None:
        out["space_group"] = (result.findtext("spaceGroup") or "").strip() or None
        cell = [
            _number(result.findtext(f"refinedCell_{k}"))
            for k in ("a", "b", "c", "alpha", "beta", "gamma")
        ]
        out["cell"] = None if None in cell else cell
    integration = next(root.iter("AutoProcIntegration"), None)
    if integration is not None:
        out["integration"] = {
            tag: _number(integration.findtext(tag))
            for tag in (
                "startImageNumber",
                "endImageNumber",
                "refinedDetectorDistance",
                "refinedXBeam",
                "refinedYBeam",
            )
        }
    scaling = next(root.iter("AutoProcScaling"), None)
    out["anisotropic"] = _ellipsoid(scaling) if scaling is not None else None
    return out


def _ellipsoid(scaling: ET.Element) -> list[dict] | None:
    """The limit along each axis of the ellipsoid fitted to STARANISO's cut."""
    out = []
    for i in (1, 2, 3):
        axis = [_number(scaling.findtext(f"resolutionEllipsoidAxis{i}{j}")) for j in (1, 2, 3)]
        d = _number(scaling.findtext(f"resolutionEllipsoidValue{i}"))
        if None in axis or not d:
            return None
        out.append({"direction": axis, "d": d})
    return out


# The columns of a `.stats` table after the two limits of each shell.
COLUMNS = (
    "number_unique", "number_obs", "r_merge", "r_meas", "r_pim", None, "mean_i_over_sigma",
    "percent_possible", "anom_percent_possible", "multiplicity", "anom_multiplicity", "cc_half",
    None, "cc_anom", None, "percent_possible_ellipsoidal", None,
)  # fmt: skip
_ROW = re.compile(r"^\s*(Total:)?\s*(\d+\.\d+)\s+-\s+(\d+\.\d+)\s+(.+?)\s*$")


def read_stats(text: str) -> tuple[list[dict], dict | None]:
    """A `.stats` table: each shell, low to high resolution, and the total.

    Two columns are for the completeness within STARANISO's cut; a table without them
    has two fewer.
    """
    shells, total = [], None
    for line in text.splitlines():
        found = _ROW.match(line)
        if not found:
            continue
        values = [_number(v) for v in found.group(4).split()]
        if len(values) not in (len(COLUMNS), len(COLUMNS) - 2) or None in values:
            continue
        row: dict[str, Any] = {
            "d_res_low": float(found.group(2)),
            "d_res_high": float(found.group(3)),
        }
        row |= {k: v for k, v in zip(COLUMNS, values, strict=False) if k}
        for key in ("number_obs", "number_unique"):
            row[key] = int(row[key])
        if found.group(1):
            total = row
        else:
            shells.append(row)
    as_percent(shells + ([total] if total else []))
    return shells, total


def shells_from_unmerged(path: Path, n: int = 20) -> list[dict]:
    """The figures by resolution, worked out from unmerged scaled data by gemmi, for a
    run that left no table of them: what needs only the measurements themselves."""
    mtz = gemmi.read_mtz_file(str(path))
    intensities = gemmi.Intensities()
    intensities.import_mtz(mtz)
    binner = gemmi.Binner()
    binner.setup(n, gemmi.Binner.Method.Dstar3, mtz)
    out = []
    for i, found in enumerate(intensities.calculate_merging_stats(binner)):
        if not found.unique_refl:
            continue
        out.append(
            {
                "d_res_low": binner.dmax_of_bin(i),
                "d_res_high": binner.dmin_of_bin(i),
                "number_obs": found.all_refl,
                "number_unique": found.unique_refl,
                "multiplicity": found.all_refl / found.unique_refl,
                "r_merge": found.r_merge(),
                "r_meas": found.r_meas(),
                "r_pim": found.r_pim(),
                "cc_half": found.cc_half(),
            }
        )
    return sorted(out, key=lambda s: -s["d_res_high"])
