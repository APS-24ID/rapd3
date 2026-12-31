"""Coot and Raster3D, to draw a model in its maps without a screen.

It draws what `dimple -f png` draws, from the finished model and maps, so nothing is
refined again: for each site three views, the first looking towards the middle of the
model, the others turned 90° from it.

Two things learned from trying it. Coot without a screen draws a map about the place the
view had when the map was read, so the maps are read again at each site. And Raster3D has
a fixed limit on detail, which at high resolution DIMPLE's own pictures pass: these show
the maps to a smaller distance, and smaller again for a view that is still too much. The
exit statuses do not tell a picture from none, so the files are looked for.
"""

import math
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import gemmi

from rapd3.runner.programs import Runner, probe_version
from rapd3_pipelines.wrappers.ccp4 import ccp4_environment

RADII = (12.0, 9.0, 7.0)  # Å of map about a site: the first that Raster3D can draw is kept
_HALF = 0.5**0.5
TURNS = ((0.0, 0.0, 0.0, 1.0), (0.0, _HALF, 0.0, _HALF), (_HALF, 0.0, 0.0, _HALF))
_VERSION = re.compile(r"^\s*(\d+\.\d+(?:\.\d+)*)", re.MULTILINE)

Point = tuple[float, float, float]
Quaternion = tuple[float, float, float, float]


@dataclass(frozen=True)
class Picture:
    site: int  # from 1, in the order given
    view: int  # from 1
    path: Path


def looking(at: Point, towards: Point) -> Quaternion:
    """The view from beside `at` that looks towards a point, as DIMPLE chooses it."""
    d = [b - a for a, b in zip(at, towards, strict=True)]
    length = math.sqrt(sum(x * x for x in d))
    if length == 0:
        return (0.0, 0.0, 0.0, 1.0)
    d = [x / length for x in d]
    q = (d[1], -d[0], 0.0, 1 - d[2])
    size = math.sqrt(sum(x * x for x in q))
    return tuple(x / size for x in q) if size else (0.0, 0.0, 0.0, 1.0)


def turned(q: Quaternion, by: Quaternion) -> Quaternion:
    x, y, z, w = q
    a, b, c, d = by
    return (
        w * a + x * d + y * c - z * b,
        w * b + y * d + z * a - x * c,
        w * c + z * d + x * b - y * a,
        w * d - x * a - y * b - z * c,
    )


def script(sites: list[tuple[int, Point]], middle: Point, radius: float) -> str:
    """What Coot is told: file names without folders, as it runs beside them."""
    lines = ['set_nomenclature_errors_on_read("ignore")', f"set_map_radius({radius:g})"]
    for number, site in sites:
        at = ", ".join(f"{v:.3f}" for v in site)
        lines += [
            'model = read_pdb("model.pdb")',
            f"set_rotation_centre({at})",
            "set_zoom(30.0)",
            'full = make_and_draw_map("maps.mtz", "FWT", "PHWT", "", 0, 0)',
            'difference = make_and_draw_map("maps.mtz", "DELFWT", "PHDELWT", "", 0, 1)',
        ]
        first = looking(site, middle)
        for view, by in enumerate(TURNS, start=1):
            q = ", ".join(f"{v:.6f}" for v in turned(first, by))
            lines += [
                f"set_view_quaternion({q})",
                "graphics_draw()",
                f'raster3d("{_name(number, view)}.r3d")',
            ]
        lines += [f"close_molecule({m})" for m in ("full", "difference", "model")]
    return "\n".join([*lines, "coot_real_exit(0)", ""])


def _name(site: int, view: int) -> str:
    return f"site{site}-view{view}"


class Coot:
    program: ClassVar[str] = "coot"
    minimum: ClassVar[str | None] = None

    def __init__(self, runner: Runner, *, executable: str = "coot"):
        self.runner = runner
        self.executable = executable
        # No screen, and none of this account's own Coot settings, which may need one.
        self.env = {**ccp4_environment(), "DISPLAY": "", "HOME": str(runner.workdir)}
        self.version = runner.version(self.program, lambda _p: self.probe(executable))

    @staticmethod
    def probe(executable: str = "coot") -> str | None:
        def parse(text: str) -> str | None:
            found = _VERSION.search(text)
            return found.group(1) if found else None

        return probe_version([executable, "--version"], parse)

    @staticmethod
    def problem(executable: str = "coot") -> str | None:
        """Why pictures cannot be drawn here, or None."""
        if shutil.which("render", path=ccp4_environment().get("PATH")) is None:
            return "no Raster3D: its render is not on the PATH"
        return None

    def draw(self, model: Path, maps: Path, sites: list[Point]) -> list[Picture]:
        """The pictures that could be drawn, three for each site at most."""
        folder = self.runner.workdir / "pictures"
        folder.mkdir(exist_ok=True)
        st = gemmi.read_structure(str(model))
        st.write_pdb(str(folder / "model.pdb"))
        shutil.copyfile(maps, folder / "maps.mtz")
        middle = tuple(st[0].calculate_center_of_mass().tolist())
        numbered = list(enumerate(sites, start=1))
        wanted = [(n, v) for n, _ in numbered for v in range(1, len(TURNS) + 1)]
        drawn: dict[tuple[int, int], Path] = {}
        for radius in RADII:
            left = [w for w in wanted if w not in drawn]
            if not left:
                break
            again = [(n, site) for n, site in numbered if any(n == m for m, _ in left)]
            told = folder / f"draw-{radius:g}.py"
            told.write_text(script(again, middle, radius))
            self.runner.run(
                [self.executable, "--no-graphics", "--no-guano", "--script", told.name],
                log_name=f"coot-{radius:g}.log",
                version=self.version,
                cwd=folder,
                env=self.env,
                timeout_s=300,
            )
            for n, v in left:
                scene, picture = folder / f"{_name(n, v)}.r3d", folder / f"{_name(n, v)}.png"
                if scene.exists():
                    self._render(scene, picture)
                if picture.exists() and picture.stat().st_size:
                    drawn[n, v] = picture
            for scene in folder.glob("*.r3d"):  # tens of megabytes each
                scene.unlink()
        return [Picture(n, v, drawn[n, v]) for n, v in wanted if (n, v) in drawn]

    def _render(self, scene: Path, picture: Path) -> None:
        self.runner.run(
            ["/bin/sh", "-c", 'render -png "$1" < "$0"', scene.name, picture.name],
            log_name=f"render-{picture.stem}.log",
            cwd=scene.parent,
            env=self.env,
            timeout_s=120,
        )
