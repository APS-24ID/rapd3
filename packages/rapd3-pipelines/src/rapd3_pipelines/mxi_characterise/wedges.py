"""A snapshot's wedges: which images were taken where, and mxi's experiments for each.

A snapshot pair is two 1° images 90° apart, written by the detector as one series:
its master file says the second image follows the first (start, start + 1°), and
its start has been seen to differ from where the collection was asked to start. So
the angles come from the collection, as the sender gave them in the job's settings
(ADR 0018). Without them, the master's are used: two images are taken as a pair 90°
apart, and more as one wedge of consecutive images.
"""

import copy

from pydantic import BaseModel, ConfigDict, Field

# Where a pair's second image is, from its first, when only the master is known.
PAIR_OFFSET = 90.0


class Wedge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: float = Field(description="the rotation at the wedge's first image's start, degrees")
    width: float = Field(gt=0, description="each image's rotation, degrees")
    images: int = Field(ge=1, description="consecutive images of the master file")


class NoAngles(ValueError):
    """Neither the job nor the master says where the images were taken."""


def from_master(starts: list[float]) -> list[Wedge]:
    """The wedges the master's per-image start angles imply (`starts`, as mxi
    imported them), a two-image master read as a pair 90° apart."""
    if len(starts) < 2:
        raise NoAngles("the master gives one image and no rotation width, and the job no wedges")
    width = starts[1] - starts[0]
    if width <= 0:
        raise NoAngles(f"the master's images do not turn forward ({starts[0]}°, {starts[1]}°)")
    if len(starts) == 2:
        return [
            Wedge(start=starts[0], width=width, images=1),
            Wedge(start=starts[0] + PAIR_OFFSET, width=width, images=1),
        ]
    return [Wedge(start=starts[0], width=width, images=len(starts))]


def image_numbers(wedges: list[Wedge], first: int) -> list[list[int]]:
    """Each wedge's image numbers in the master file, the first wedge from `first`."""
    out, n = [], first
    for w in wedges:
        out.append(list(range(n, n + w.images)))
        n += w.images
    return out


def experiment_list(imported: dict, wedges: list[Wedge], k: int, first: int) -> dict:
    """mxi's experiment list (DIALS JSON) for wedge k alone, its angles set.

    `imported` is `mxi import`'s list for the whole snapshot: one experiment, one
    scan and one image set, images numbered from `first`. A one-image scan carries
    its width as a second start angle, which mxi reads (it gives none otherwise).
    """
    out = copy.deepcopy(imported)
    scan, iset, experiment = imported["scan"][0], imported["imageset"][0], imported["experiment"][0]
    numbers = image_numbers(wedges, first)[k]
    w = wedges[k]
    props = scan["properties"]
    idx = [n - scan["image_range"][0] for n in numbers]
    out["scan"] = [
        {
            "batch_offset": scan.get("batch_offset", 0),
            "image_range": [numbers[0], numbers[-1]],
            "valid_image_ranges": {},
            "properties": {
                "epochs": [props["epochs"][i] for i in idx],
                "exposure_time": [props["exposure_time"][i] for i in idx],
                "oscillation": [w.start + i * w.width for i in range(w.images + 1)],
            },
        }
    ]
    image_set = copy.deepcopy(iset)
    if "single_file_indices" in image_set:
        image_set["single_file_indices"] = [n - 1 for n in numbers]
    out["imageset"] = [image_set]
    one = copy.deepcopy(experiment)
    one.update(imageset=0, scan=0, identifier=f"{experiment.get('identifier', 'wedge')}-{k}")
    out["experiment"] = [one]
    return out
