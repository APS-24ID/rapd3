"""The XDS wrapper: its input file, its steps, its version and how it fails.

XDS reads `XDS.INP` in the folder it runs in and writes each step's report as
`<STEP>.LP` there. Where it writes a figure in the header of its data file
(`XDS_ASCII.HKL`), that is read; the reports are read only for what no other file
holds: how many spots were indexed, which lattices fit, and CC½ by resolution.

XDS needs a plug-in to read HDF5 images: DECTRIS's Neggia or Diamond's Durin. It is
the file `$RAPD3_XDS_PLUGIN` names, or one of those beside `xds_par`. XDS ends with
status 0 whatever happens, so its errors are found in what it prints.
"""

import math
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

import gemmi
import numpy as np

from rapd3.runner.programs import Runner
from rapd3_pipelines.nxmx import Geometry

PLUGIN_ENV = "RAPD3_XDS_PLUGIN"
PLUGINS = ("durin-plugin.so", "dectris-neggia.so")
MOST = 99  # the most processors, or jobs, XDS takes
PER_JOB = 16  # processors for each part of an integration, on a machine with more

_VERSION = re.compile(r"\(VERSION ([A-Z][a-z]{2} +\d{1,2}, \d{4})")
_ERROR = re.compile(r"!!! ERROR !!!\s*(.+)|(?:^|\n)\s*(.*licen[cs]e.*expired.*)", re.I)


class XdsError(Exception):
    """XDS stopped: at which step, with the message it printed."""

    def __init__(self, step: str, reason: str):
        super().__init__(f"xds {step}: {reason}")
        self.step = step
        self.reason = reason


def parse_version(text: str) -> str | None:
    """XDS's version is a date; as numbers that compare, 2026.4.16."""
    found = _VERSION.search(text)
    if not found:
        return None
    day = datetime.strptime(re.sub(r" +", " ", found.group(1)), "%b %d, %Y")
    return f"{day.year}.{day.month}.{day.day}"


def find_plugin(executable: str = "xds_par") -> str | None:
    """The plug-in that lets this XDS read HDF5, or None."""
    given = os.environ.get(PLUGIN_ENV)
    if given:
        return given if Path(given).is_file() else None
    found = shutil.which(executable)
    if not found:
        return None
    for folder in (Path(found).parent, Path(os.path.realpath(found)).parent):
        for name in PLUGINS:
            if (folder / name).is_file():
                return str(folder / name)
    return None


def _ask(executable: str) -> str:
    """What XDS prints where there is no XDS.INP: its version, then that it needs one."""
    with tempfile.TemporaryDirectory() as folder:
        try:
            done = subprocess.run(
                [executable],
                cwd=folder,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=30,
                stdin=subprocess.DEVNULL,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        return done.stdout + done.stderr


class Xds:
    program: ClassVar[str] = "xds_par"
    minimum: ClassVar[str] = "2017.6.1"  # the first to read HDF5 through either plug-in

    def __init__(self, runner: Runner, folder: Path, *, threads: int = 0, executable="xds_par"):
        self.runner = runner
        self.folder = folder
        self.executable = executable
        self.version = runner.version(self.program, lambda _p: self.probe(executable))
        cores = threads or os.cpu_count() or 1
        self.jobs = min(MOST, max(1, cores // PER_JOB))
        self.processors = min(MOST, max(1, cores // self.jobs))
        self.runs = 0

    @staticmethod
    def probe(executable: str = "xds_par") -> str | None:
        return parse_version(_ask(executable))

    @staticmethod
    def problem(executable: str = "xds_par") -> str | None:
        """Why this XDS cannot be used here, or None."""
        said = _ask(executable)
        if re.search(r"licen[cs]e.*expired|expired.*licen[cs]e", said, re.I | re.S):
            return "the licence of this xds_par has expired"
        if find_plugin(executable) is None:
            given = os.environ.get(PLUGIN_ENV)
            if given:
                return f"{PLUGIN_ENV} names {given}, which is not there"
            return (
                "xds_par has no plug-in to read HDF5 images: put "
                f"{' or '.join(PLUGINS)} beside it, or name one in {PLUGIN_ENV}"
            )
        return None

    def run(self, jobs: str, keywords: list[str]) -> str:
        """Run the steps `jobs`, as "DEFPIX INTEGRATE CORRECT"; what XDS printed.

        Raises XdsError with the first error it printed. A later run overwrites the
        reports, so each is copied as `<STEP>.<run>.LP` too.
        """
        self.runs += 1
        lines = [
            f"JOB= {jobs}",
            f"MAXIMUM_NUMBER_OF_JOBS= {self.jobs}",
            f"MAXIMUM_NUMBER_OF_PROCESSORS= {self.processors}",
            *keywords,
        ]
        text = "\n".join(lines) + "\n"
        (self.folder / "XDS.INP").write_text(text)
        (self.folder / f"XDS.{self.runs}.INP").write_text(text)
        steps = jobs.split()
        before = {s: _mtime(self.folder / f"{s}.LP") for s in steps}
        call = self.runner.run(
            [self.executable],
            log_name=f"xds.{self.runs}.log",
            version=self.version,
            cwd=self.folder,
        )
        ran = [s for s in steps if _mtime(self.folder / f"{s}.LP") != before[s]]
        for step in ran:
            shutil.copy2(self.folder / f"{step}.LP", self.folder / f"{step}.{self.runs}.LP")
        said = Path(call.log).read_text(errors="replace")
        problem = read_error(said)
        if problem or not call.ok:
            step = ran[-1] if ran else steps[0]
            reason = problem or f"ended with status {call.returncode}"
            raise XdsError(step, reason)
        return said

    def report(self, step: str) -> str:
        path = self.folder / f"{step}.LP"
        return path.read_text(errors="replace") if path.is_file() else ""


def _mtime(path: Path) -> int | None:
    return path.stat().st_mtime_ns if path.is_file() else None


def read_error(text: str) -> str | None:
    """The first error XDS printed, on one line."""
    found = _ERROR.search(text)
    if not found:
        return None
    if found.group(2):
        return found.group(2).strip()
    rest = text[found.start(1) :].splitlines()
    said = [rest[0].strip()]
    for line in rest[1:4]:  # a message may run on, to a blank line
        if not line.strip() or "!!!" in line:
            break
        said.append(line.strip())
    return " ".join(said)


# Its input


@dataclass
class Data:
    """What does not change from one run of XDS to the next: the images and their geometry."""

    geometry: Geometry
    template: str
    first: int
    last: int
    plugin: str

    def keywords(self) -> list[str]:
        g = self.geometry
        lines = [
            f"NAME_TEMPLATE_OF_DATA_FRAMES= {self.template}",
            f"LIB= {self.plugin}",
            f"DATA_RANGE= {self.first} {self.last}",
            f"BACKGROUND_RANGE= {self.first} {min(self.last, self.first + 4)}",
            f"STARTING_FRAME= {self.first}",
            f"STARTING_ANGLE= {g.start + (self.first - 1) * g.width:.4f}",
            f"OSCILLATION_RANGE= {g.width:.5f}",
            f"X-RAY_WAVELENGTH= {g.wavelength:.6f}",
            f"DETECTOR_DISTANCE= {g.distance:.4f}",
            f"ORGX= {g.origin[0]:.2f} ORGY= {g.origin[1]:.2f}",
            f"NX= {g.size[0]} NY= {g.size[1]} QX= {g.pixel[0]:.6g} QY= {g.pixel[1]:.6g}",
            "DIRECTION_OF_DETECTOR_X-AXIS= 1 0 0",
            "DIRECTION_OF_DETECTOR_Y-AXIS= 0 1 0",
            f"INCIDENT_BEAM_DIRECTION= {_vector(g.beam)}",
            f"ROTATION_AXIS= {_vector(g.axis)}",
            f"POLARIZATION_PLANE_NORMAL= {_vector(g.polarization_normal)}",
            "FRACTION_OF_POLARIZATION= 0.99",
            "DETECTOR= EIGER",
            "MINIMUM_VALID_PIXEL_VALUE= 0",
            "TRUSTED_REGION= 0.0 1.2",
            "FRIEDEL'S_LAW= FALSE",
        ]
        if g.saturation:
            lines.append(f"OVERLOAD= {g.saturation:.0f}")
        if g.sensor and g.sensor[0].lower() in ("si", "silicon"):
            # XDS knows how silicon absorbs; for another material it must be told.
            lines.append(f"SENSOR_THICKNESS= {g.sensor[1]:.3f}")
        lines += [f"UNTRUSTED_RECTANGLE= {a} {b} {c} {d}" for a, b, c, d in g.masked]
        return lines


def _vector(v: tuple[float, float, float]) -> str:
    return " ".join(f"{x:g}" for x in v)


# Its reports


def spots_found(colspot: str) -> int | None:
    found = re.findall(r"NUMBER OF DIFFRACTION SPOTS SAVED[^\d]*(\d+)", colspot)
    return int(found[-1]) if found else None


def spots_indexed(idxref: str) -> tuple[int, int] | None:
    """The spots indexed, and all of them."""
    found = re.findall(r"(\d+) OUT OF +(\d+) SPOTS INDEXED", idxref)
    return (int(found[-1][0]), int(found[-1][1])) if found else None


_LATTICE = re.compile(
    r"^ (\*|\s)\s+(\d+)\s+([a-z][PCIFR])\s+([\d.]+)" + r"\s+([\d.]+)" * 6 + r"\s*$", re.M
)


def lattices(idxref: str) -> list[dict]:
    """The lattices that fit the spots, best first, as IDXREF marks them with a star."""
    return [
        {
            "character": int(m[2]),
            "bravais": m[3],
            "quality": float(m[4]),
            "cell": [float(m[i]) for i in range(5, 11)],
        }
        for m in _LATTICE.finditer(idxref)
        if m[1] == "*"
    ]


SYSTEMS = {
    "triclinic": "a",
    "monoclinic": "m",
    "orthorhombic": "o",
    "tetragonal": "t",
    "trigonal": "h",
    "hexagonal": "h",
    "cubic": "c",
}


def bravais(space_group: str) -> str:
    """The Bravais lattice of a space group, in XDS's names: tP, mC, hR."""
    sg = gemmi.SpaceGroup(space_group)
    centring = sg.centring_type()
    if sg.crystal_system_str() == "monoclinic" and centring in "ABI":
        centring = "C"
    if sg.crystal_system_str() == "orthorhombic" and centring in "AB":
        centring = "C"
    return SYSTEMS[sg.crystal_system_str()] + ("R" if centring in "RH" else centring)


_SHELL = re.compile(
    r"^\s+(\d+\.\d+|total)\s+(\d+)\s+(\d+)\s+(\d+)\s+([\d.]+)%\s+(-?[\d.]+)%\s+(-?[\d.]+)%"
    r"\s+(\d+)\s+(-?[\d.]+)\s+(-?[\d.]+)%\s+(-?[\d.]+)(\*?)",
    re.M,
)


def correct_shells(correct: str) -> list[dict]:
    """CC½ by resolution, from CORRECT's last table: the high edge of each shell, the
    figure as a fraction, and whether it is significant (XDS marks it with a star, at
    the 0.1% level)."""
    start = correct.rfind("SUBSET OF INTENSITY DATA WITH SIGNAL/NOISE")
    if start < 0:
        return []
    return [
        {
            "d_high": float(m[1]),
            "cc_half": float(m[11]) / 100,
            "significant": bool(m[12]),
            "i_over_sigma": float(m[9]),
        }
        for m in _SHELL.finditer(correct[start:])
        if m[1] != "total"
    ]


def significant_to(shells: list[dict]) -> float | None:
    """The high edge of the last shell before CC½ is no longer significant."""
    limit = None
    for shell in shells:
        if not shell["significant"]:
            break
        limit = shell["d_high"]
    return limit


def by_image(integrate: str) -> dict[str, dict[int, float | None]]:
    """INTEGRATE's table of the images, by the names it gives its columns (SCALE,
    NSTRONG, SIGMAR and others): each figure by image number, None for an image it could
    not use. The table is printed anew for each batch of images."""
    out: dict[str, dict[int, float | None]] = {}
    names: list[str] = []
    for line in integrate.splitlines():
        words = line.split()
        if words[:2] == ["IMAGE", "IER"] or not words:
            names = words  # a blank line ends the table
            continue
        if not names:
            continue
        try:
            row = dict(zip(names, map(float, words), strict=True))
        except ValueError:  # stars, or figures run together: this image is left out
            continue
        for name in names[2:]:
            out.setdefault(name, {})[int(row["IMAGE"])] = None if row["IER"] else row[name]
    return out


def read_header(xds_ascii: Path) -> dict[str, Any]:
    """The figures CORRECT writes at the head of XDS_ASCII.HKL."""
    values: dict[str, str] = {}
    with open(xds_ascii, errors="replace") as f:
        for line in f:
            if line.startswith("!END_OF_HEADER") or not line.startswith("!"):
                break
            for key, value in re.findall(
                r"([A-Z][A-Z0-9_'().\-]*)=\s*(.*?)(?=\s{2,}[A-Z]\S*=|$)", line
            ):
                values.setdefault(key, value.strip())

    def numbers(key: str) -> list[float] | None:
        try:
            return [float(x) for x in values[key].split()] or None
        except (KeyError, ValueError):
            return None

    def one(key: str) -> float | None:
        found = numbers(key)
        return found[0] if found else None

    variance = numbers("VARIANCE_MODEL")
    return {
        "space_group": int(one("SPACE_GROUP_NUMBER") or 0) or None,
        "cell": numbers("UNIT_CELL_CONSTANTS"),
        "data_range": [int(x) for x in numbers("DATA_RANGE") or []] or None,
        "reflecting_range_esd": one("REFLECTING_RANGE_E.S.D."),
        "beam_divergence_esd": one("BEAM_DIVERGENCE_E.S.D."),
        "wavelength": one("X-RAY_WAVELENGTH"),
        "distance": one("DETECTOR_DISTANCE"),
        "origin": [one("ORGX"), one("ORGY")],
        "beam": numbers("INCIDENT_BEAM_DIRECTION"),
        "x_axis": numbers("DIRECTION_OF_DETECTOR_X-AXIS"),
        "y_axis": numbers("DIRECTION_OF_DETECTOR_Y-AXIS"),
        "variance_model": variance,
        "isa": isa(variance),
    }


def isa(variance: list[float] | None) -> float | None:
    """1/√(a·b), for XDS's error model σ'² = a(σ² + bI²)."""
    if not variance or len(variance) < 2 or variance[0] <= 0 or variance[1] <= 0:
        return None
    return 1.0 / math.sqrt(variance[0] * variance[1])


def beam_centre(header: dict) -> tuple[float, float] | None:
    """Where the refined beam meets the detector, in XDS's pixels.

    The origin is the foot of the detector's normal, and the beam's offset from it is
    counted along the detector's own axes. These need not be the laboratory's: rapd3
    sets them so, but autoPROC turns both round.
    """
    beam, origin, distance = header.get("beam"), header.get("origin"), header.get("distance")
    pixel = header.get("pixel")
    if not beam or not distance or not pixel or None in origin:
        return None
    x = np.array(header.get("x_axis") or (1.0, 0.0, 0.0))
    y = np.array(header.get("y_axis") or (0.0, 1.0, 0.0))
    towards = float(np.dot(beam, np.cross(x, y)))
    if towards == 0:
        return None
    return (
        origin[0] + distance * float(np.dot(beam, x)) / towards / pixel[0],
        origin[1] + distance * float(np.dot(beam, y)) / towards / pixel[1],
    )
