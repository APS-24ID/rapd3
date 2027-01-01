"""A snapshot's images as pictures: the first image of each wedge, with its spots and rings.

They are extras. One that cannot be made is left out and logged, and none is begun once
the others have taken `BUDGET_S`, so a slow disk cannot hold up the answer for long.
"""

import logging
import time
from pathlib import Path

from rapd3.runner.pipeline import OutFile
from rapd3_pipelines import diffraction
from rapd3_pipelines.mxi_characterise.wedges import Wedge

log = logging.getLogger(__name__)

MOST = 4  # pictures of one snapshot
POINTS = 8000  # spots marked over all of them: about half of what a result's blocks may take
BUDGET_S = 30.0


def draw(
    master: Path,
    folder: Path,
    wedges: list[Wedge],
    numbers: list[list[int]],
    strong: list[Path],
    indexed: dict[int, Path],
    refined: set[int],
    beam_centre: tuple[float, float] | None = None,
) -> tuple[list[OutFile], list[dict]]:
    """The files and the blocks that show them.

    `indexed`: by wedge, the indexing the pipeline settled on, whose spots are marked as
    indexed or not. `refined`: the wedges whose lattice is good enough for its beam centre
    to be used; for the others it is `beam_centre` (mm), or the image file's."""
    files, blocks = [], []
    most = min(5000, POINTS // max(1, min(len(wedges), MOST)))
    began = time.monotonic()
    for k, wedge in enumerate(wedges[:MOST]):
        n = numbers[k][0]
        if time.monotonic() - began > BUDGET_S:
            log.warning("no picture of image %d or after: the others took too long", n)
            break
        try:
            picture = diffraction.shrink(diffraction.read_frame(master, n))
            path = folder / f"image{n}.png"
            diffraction.write_png(path, diffraction.grey(picture.counts))
        except Exception as error:  # an extra: the result is worth more than its pictures
            log.warning("no picture of image %d: %r", n, error)
            continue
        label = f"Image {n}"
        block = {
            "type": "image",
            "title": f"{label}, {wedge.start % 360:g}°",
            "role": "other",
            "label": label,
        }
        try:
            groups, found = diffraction.marks(
                picture, indexed.get(k, strong[k]), n, indexed=k in indexed, most=most
            )
            if groups:
                block["marks"] = groups
            if found > most:
                block["caption"] = f"The {most} strongest of its {found} spots are marked."
        except Exception as error:
            log.warning("no spots marked on image %d: %r", n, error)
        try:
            panel = diffraction.read_panel(indexed[k] if k in refined else strong[k])
            if beam_centre and k not in refined:
                panel.centre = tuple(
                    mm / size for mm, size in zip(beam_centre, panel.pixel, strict=True)
                )
            if circles := diffraction.rings(picture, panel):
                block["rings"] = circles
        except Exception as error:
            log.warning("no rings on image %d: %r", n, error)
        files.append(OutFile("other", path, "png", label=label))
        blocks.append(block)
    return files, blocks
