"""CCP4's programs: their environment, and POINTLESS, AIMLESS, FREERFLAG and CTRUNCATE.

CCP4 programs need CCP4's environment, not only its folder on the PATH. When `$CCP4`
is not set, it is taken from `ccp4.setup-sh` beside the program found, so a worker
started by a service still runs it.

POINTLESS and AIMLESS write their figures as XML (`xmlout`), which is what this reads,
never the printed log.
"""

import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar

from rapd3.runner.programs import Runner
from rapd3_pipelines.plots import screw_axis


@lru_cache(maxsize=8)
def _ccp4_environment(found: str | None, ccp4: str | None) -> tuple[tuple[str, str], ...]:
    if ccp4 or not found:
        return ()
    setup = Path(os.path.realpath(found)).parent / "ccp4.setup-sh"
    if not setup.is_file():
        return ()
    try:
        done = subprocess.run(
            ["/bin/sh", "-c", '. "$0" >/dev/null 2>&1; env -0', str(setup)],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    pairs = (item.partition(b"=") for item in done.stdout.split(b"\0") if b"=" in item)
    env = {k.decode(errors="replace"): v.decode(errors="replace") for k, _, v in pairs}
    return tuple(sorted((k, v) for k, v in env.items() if os.environ.get(k) != v))


def ccp4_environment(executable: str = "dimple") -> dict[str, str]:
    """What CCP4's setup script adds to this environment; empty when `$CCP4` is set."""
    return dict(_ccp4_environment(shutil.which(executable), os.environ.get("CCP4")))


class Ccp4Error(Exception):
    """A CCP4 program stopped: which, with the reason it gave."""

    def __init__(self, program: str, reason: str, returncode: int | None):
        super().__init__(f"{program}: {reason}")
        self.program = program
        self.reason = reason
        self.returncode = returncode


def stopped_because(text: str) -> str | None:
    """The reason in a CCP4 program's log: what follows its fatal error, or its last line."""
    found = re.search(r"FATAL ERROR message:\s*\n?\s*(.+)", text)
    if found:
        return found.group(1).strip()
    lines = [x.strip(" *#!") for x in text.splitlines() if x.strip(" *#!-=")]
    said = [x for x in lines if re.search(r"\berror\b|\bfail", x, re.I)]
    return (said or lines or [None])[-1]


class Ccp4Program:
    """What the wrappers of one CCP4 program share."""

    program: ClassVar[str]
    minimum: ClassVar[str | None] = None
    banner: ClassVar[str]  # its name as its first lines give it, before its version

    def __init__(self, runner: Runner, *, executable: str | None = None):
        self.runner = runner
        self.executable = executable or self.program
        self.env = ccp4_environment(self.executable)
        self.version = runner.version(self.program, lambda _p: self.probe(self.executable))

    @classmethod
    def probe(cls, executable: str | None = None) -> str | None:
        """The version in the banner it prints as it starts, before it finds it has
        nothing to do."""
        executable = executable or cls.program
        with tempfile.TemporaryDirectory() as folder:
            try:
                done = subprocess.run(
                    [executable],
                    cwd=folder,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=60,
                    stdin=subprocess.DEVNULL,
                    env={**os.environ, **ccp4_environment(executable)},
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                return None
        return cls.parse_version(done.stdout + done.stderr)

    @classmethod
    def parse_version(cls, text: str) -> str | None:
        m = re.search(rf"{cls.banner}\s+version\s+v?(\d+(?:\.\d+)+)", text, re.I)
        return m.group(1) if m else None

    def _run(self, args: list[str], keywords: list[str], output: Path, log: str) -> Path:
        call = self.runner.run(
            [self.executable, *args],
            log_name=log,
            version=self.version,
            stdin="\n".join([*keywords, "END", ""]),
            env=self.env,
        )
        if not call.ok or not output.exists():
            text = Path(call.log).read_text(errors="replace")
            raise Ccp4Error(
                self.program, stopped_because(text) or "no reason given", call.returncode
            )
        return output


def _number(text: str | None, kind=float) -> Any:
    try:
        return kind((text or "").strip())
    except ValueError:
        return None


def _cell(element: ET.Element | None) -> list[float] | None:
    if element is None:
        return None
    out = [_number(element.findtext(k)) for k in ("a", "b", "c", "alpha", "beta", "gamma")]
    return None if None in out else out


class Pointless(Ccp4Program):
    program: ClassVar[str] = "pointless"
    banner: ClassVar[str] = "POINTLESS"

    def run(
        self, xds_ascii: Path, *, space_group: str | None = None, output: str = "pointless.mtz"
    ) -> tuple[Path, dict]:
        """An unmerged MTZ in the space group it finds (or the one given), and its figures."""
        workdir = self.runner.workdir
        xml = workdir / "pointless.xml"
        # C2 stays C2 rather than I2, the setting users expect.
        choose = [f'SPACEGROUP "{space_group}"'] if space_group else ["SETTING C2"]
        mtz = self._run(
            ["xdsin", str(xds_ascii), "hklout", output, "xmlout", xml.name],
            choose,
            workdir / output,
            "pointless.log",
        )
        return mtz, read_pointless(xml)


def read_pointless(xml: Path) -> dict:
    """The space group it chose, how sure it was, and those the data cannot tell apart."""
    root = ET.parse(xml).getroot()
    best = root.find("BestSolution")
    out: dict[str, Any] = {"alternatives": []}
    if best is not None:
        operator = (best.findtext("ReindexOperator") or "").strip().strip("[]")
        out |= {
            "space_group": (best.findtext("GroupName") or "").strip() or None,
            "reindex": None if operator in ("", "h,k,l") else operator,
            "laue_probability": _number(best.findtext("LGProb")),
            "total_probability": _number(best.findtext("TotalProb")),
        }
    accepted = root.find("LaueGroupScoreList/LaueGroupScore[@Accept='Accepted']")
    if accepted is not None:
        out["laue_group"] = (accepted.findtext("LaueGroupName") or "").strip() or None
    likely = [
        ((g.findtext("SpacegroupName") or "").strip(), _number(g.findtext("TotalProb")))
        for g in root.findall("SpacegroupList/Spacegroup")
    ]
    top = max((p for _, p in likely if p is not None), default=None)
    out["alternatives"] = [
        {"space_group": name, "score": p}
        for name, p in likely
        if name != out.get("space_group") and p is not None and p >= 0.5 * top
    ]
    return out


def element_name(said: str) -> str:
    """POINTLESS's name of a symmetry element without its operator: "2-fold l", or
    "2-fold (1 −1 0)" for one along no axis of the lattice."""
    found = re.match(r"(\d-fold)\s+([a-z])?\s*\(\s*(-?\d+)\s*(-?\d+)\s*(-?\d+)\s*\)", said.strip())
    if not found:
        return re.sub(r"\s+", " ", said.split("{")[0]).strip()
    fold, along, *direction = found.groups()
    return f"{fold} {along}" if along else f"{fold} ({' '.join(direction).replace('-', '−')})"


LIKELY = 0.5  # what a symmetry element scores to get a star from POINTLESS or DIALS


def read_elements(xml: Path) -> list[dict]:
    """How well each symmetry element of the lattice is seen in the data."""
    out = []
    for element in ET.parse(xml).getroot().iterfind("ElementScores/Element"):
        said = (element.findtext("SymmetryElementString") or "").strip()
        likelihood = _number(element.findtext("Likelihood"))
        if not said or said == "identity" or likelihood is None:
            continue
        out.append(
            {
                "element": element_name(said),
                "cc": _number(element.findtext("CC")),
                "r_meas": _number(element.findtext("R")),
                "present": likelihood > LIKELY,
            }
        )
    return out


def read_screw_axes(xml: Path) -> list[dict]:
    """How likely POINTLESS holds each screw axis, from the reflections it would leave
    absent. None for one whose reflections were not measured, where it writes 0."""
    out = []
    for zone in ET.parse(xml).getroot().iterfind("ZoneScoreList//Zone"):
        said = (zone.findtext("ZoneType") or "").strip()
        named = re.match(r"screw axis (\d)\((\d)\) \[(\w)\]", said)
        n = _number(zone.findtext("Nobs"), int)
        out.append(
            {
                "axis": screw_axis(*named.groups()) if named else said,
                "reflections": n,
                "probability": _number(zone.findtext("Prob")) if n else None,
            }
        )
    return out


class Aimless(Ccp4Program):
    program: ClassVar[str] = "aimless"
    banner: ClassVar[str] = "AIMLESS"

    def run(
        self,
        mtz: Path,
        *,
        name: str = "aimless",
        d_min: float | None = None,
        anomalous: bool = False,
        scale: bool = False,
    ) -> tuple[Path, Path, dict]:
        """The merged and unmerged MTZ, and its figures.

        Without `scale` it only merges: XDS's CORRECT has scaled the data and fitted its
        error model already, and a second scaling would be of its result.
        """
        workdir = self.runner.workdir
        xml = workdir / f"{name}.xml"
        keywords = [f"ANOMALOUS {'ON' if anomalous else 'OFF'}"]
        if not scale:
            keywords += [
                "SCALES CONSTANT",
                "SDCORRECTION NOREFINE FULL 1 0 0 PARTIAL 1 0 0",
                "CYCLES 0",
            ]
        if d_min:
            keywords.append(f"RESOLUTION HIGH {d_min:.3f}")
        keywords.append("OUTPUT MTZ MERGED UNMERGED")
        merged = self._run(
            ["hklin", mtz.name, "hklout", f"{name}.mtz", "xmlout", xml.name],
            keywords,
            workdir / f"{name}.mtz",
            f"{name}.log",
        )
        unmerged = workdir / f"{name}_unmerged.mtz"
        if not unmerged.exists():
            raise Ccp4Error(self.program, "wrote no unmerged file", 0)
        return merged, unmerged, read_aimless(xml)


# AIMLESS's names for reduce/1's shell figures. Its R-factors "Overall" are over all of a
# reflection's measurements, Friedel mates together, as mxi and xia2 give them.
FIGURES = {
    "d_res_low": "ResolutionLow",
    "d_res_high": "ResolutionHigh",
    "number_obs": "NumberObservations",
    "number_unique": "NumberReflections",
    "percent_possible": "Completeness",
    "multiplicity": "Multiplicity",
    "mean_i_over_sigma": "MeanIoverSD",
    "r_merge": "RmergeOverall",
    "r_meas": "RmeasOverall",
    "r_pim": "RpimOverall",
    "cc_half": "CChalf",
    "anom_percent_possible": "AnomalousCompleteness",
    "anom_multiplicity": "AnomalousMultiplicity",
    "cc_anom": "AnomalousCChalf",
}


def read_aimless(xml: Path) -> dict:
    """Its overall, inner and outer figures, those by resolution, its limits and cell."""
    root = ET.parse(xml).getroot()
    result = root.find("Result/Dataset")
    if result is None:
        raise Ccp4Error("aimless", "its XML holds no result", 0)
    out: dict[str, Any] = {"cell": _cell(result.find("cell")), "limits": {}}
    for ours, theirs in (("overall", "Overall"), ("inner", "Inner"), ("outer", "Outer")):
        out[ours] = {
            k: _number(
                result.findtext(f"{tag}/{theirs}"), int if k.startswith("number_") else float
            )
            for k, tag in FIGURES.items()
        }
    out["overall"]["anom_slope"] = _number(result.findtext("AnomalousNPslope"))
    symbol = (result.findtext("SpacegroupName") or "").strip()
    out["space_group"] = symbol or None
    for estimate in result.findall("ResolutionLimitEstimate"):
        if (estimate.findtext("Direction") or "").strip() == "Overall":
            key = (estimate.get("type"), _number(estimate.findtext("Threshold")))
            out["limits"][key] = _number(estimate.findtext("MaximumResolution"))
    out["shells"] = _aimless_shells(root)
    return out


def _table(root: ET.Element, graph: str) -> dict[int, dict[str, str]]:
    """The rows of one of AIMLESS's tables by resolution, by shell number."""
    for table in root.iter("CCP4Table"):
        if table.get("id") != graph:
            continue
        names = (table.findtext("headers") or "").split()
        rows = [r.split() for r in (table.findtext("data") or "").splitlines()]
        return {int(r[0]): dict(zip(names, r, strict=True)) for r in rows if len(r) == len(names)}
    return {}


def read_batches(xml: Path) -> list[tuple[int, float]]:
    """AIMLESS's Rmerge by batch, which for one sweep from XDS is its images."""
    out = []
    for row in _table(ET.parse(xml).getroot(), "Graph-StatsVsBatch").values():
        batch, r = _number(row.get("Batch"), int), _number(row.get("Rmerge"))
        if batch is not None and r is not None:
            out.append((batch, r))
    return sorted(out)


def _aimless_shells(root: ET.Element) -> list[dict]:
    """Its figures by resolution. The shells are equal steps in 1/d², given by their
    middles, so each runs half a step either side."""
    cc = _table(root, "Graph-CChalf")
    r_all = _table(root, "Graph-StatsAllVsResolution")
    complete = _table(root, "Graph-CompletenessVsResolution")
    strength = _table(root, "Graph-StatsVsResolution")
    middles = {n: _number(row.get("1/d^2")) for n, row in complete.items()}
    if len(middles) < 2 or None in middles.values():
        return []
    ordered = sorted(middles)
    step = (middles[ordered[-1]] - middles[ordered[0]]) / (ordered[-1] - ordered[0])
    out = []
    for n in ordered:
        low, high = middles[n] - step / 2, middles[n] + step / 2
        row = {
            **strength.get(n, {}),
            **r_all.get(n, {}),
            **complete[n],
            **{k: v for k, v in cc.get(n, {}).items() if k.startswith("CC")},
        }
        out.append(
            {
                "d_res_low": (1 / low) ** 0.5 if low > 1e-6 else None,
                "d_res_high": (1 / high) ** 0.5,
                "number_obs": _number(row.get("Nmeas"), int),
                "number_unique": _number(row.get("Nref"), int),
                "percent_possible": _number(row.get("%poss")),
                "multiplicity": _number(row.get("Mlplct")),
                "mean_i_over_sigma": _number(row.get("Mn(I/sd)")),
                "r_merge": _number(row.get("RmrgOv")),
                "r_meas": _number(row.get("RmeasOv")),
                "r_pim": _number(row.get("RpimOv")),
                "cc_half": _number(row.get("CC1/2")),
                "anom_percent_possible": _number(row.get("AnoCmp")),
                "anom_multiplicity": _number(row.get("AnoMlt")),
                "cc_anom": _number(row.get("CCanom")),
            }
        )
    return out


class Ctruncate(Ccp4Program):
    program: ClassVar[str] = "ctruncate"
    banner: ClassVar[str] = "ctruncate"

    def run(self, merged: Path, *, output: str = "truncated.mtz") -> tuple[Path, float | None]:
        """Amplitudes beside the intensities (French and Wilson), and the Wilson B."""
        args = [
            *("-hklin", merged.name, "-hklout", output),
            *("-colin", "/*/*/[IMEAN,SIGIMEAN]"),
            *("-colano", "/*/*/[I(+),SIGI(+),I(-),SIGI(-)]"),
        ]
        mtz = self._run(args, [], self.runner.workdir / output, "ctruncate.log")
        text = (self.runner.workdir / "ctruncate.log").read_text(errors="replace")
        found = re.search(r"Estimate of Wilson B factor:\s*(-?[\d.]+)", text)
        return mtz, float(found.group(1)) if found else None


TWINNED = 0.44  # ⟨|L|⟩ of a twin fraction of 0.1, below which CTRUNCATE holds data twinned


def read_l_test(ctruncate: str) -> dict:
    """CTRUNCATE's L-test, from its log: ⟨|L|⟩ (`mean`), and the curves of its plot, which
    are the share of reflections with |L| below each value."""
    out: dict[str, Any] = {}
    if found := re.search(r"^L statistic =\s*([\d.]+)", ctruncate, re.M):
        out["mean"] = float(found.group(1))
    table = re.search(
        r"^\$TABLE: L test for twinning:.*?\|L\|\s+N\(L\)\s+Untwinned\s+Twinned\s*\$\$\s*\$\$"
        r"(.*?)\$\$",
        ctruncate,
        re.M | re.S,
    )
    rows = [line.split() for line in table.group(1).splitlines()] if table else []
    columns = list(zip(*(map(float, r) for r in rows if len(r) == 4), strict=True))
    if columns:
        out |= {
            k: list(v) for k, v in zip(("l", "observed", "untwinned", "twin"), columns, strict=True)
        }
    return out


class Freerflag(Ccp4Program):
    program: ClassVar[str] = "freerflag"
    banner: ClassVar[str] = "FREERFLAG"

    def run(self, mtz: Path, *, fraction: float = 0.05, output: str = "merged.mtz") -> Path:
        """The same data with a free set, `FreeR_flag`, over all the possible reflections."""
        return self._run(
            ["hklin", mtz.name, "hklout", output],
            [f"FREERFRAC {fraction:g}", "UNIQUE"],
            self.runner.workdir / output,
            "freerflag.log",
        )
