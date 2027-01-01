"""What `dials` has found so far, as `reduce/1` (rapd3-result-summary.md section 3)."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import gemmi

from rapd3.runner.pipeline import Context
from rapd3_pipelines import plots
from rapd3_pipelines import reduction as r
from rapd3_pipelines.wrappers import dials as d

EDGE = 0.02  # Å: a limit this near the end of the data is the detector's edge


@dataclass
class Found:
    images: tuple[int, int]
    requested: float | None = None
    header: dict = field(default_factory=dict)  # the geometry the images record
    fraction_indexed: float | None = None
    experiment: dict = field(default_factory=dict)  # as the last step refined it
    symmetry: dict = field(default_factory=dict)
    equally_likely: list[str] = field(default_factory=list)
    limit: float | None = None  # where CC½ falls to `cc_half_limit`
    cc_half_limit: float | None = None
    reach: float | None = None  # how far the scaled data go
    merging: dict | None = None  # what dials.merge wrote
    merged: Path | None = None

    def summary(self, ctx: Context) -> dict[str, Any]:
        table = d.read_table(self.merging["table_1_stats"]) if self.merging else {}
        statistics = self._statistics(table) if table else None
        model = self.experiment.get("error_model") or []
        extras = dict(zip(("dials.error_model_a", "dials.error_model_b"), model, strict=False))
        return {
            "statistics": statistics,
            "resolution": self._resolution(statistics),
            "cell_symmetry": self._cell_symmetry(),
            "processing": self._processing(ctx, table),
            "extras": extras or None,
        }

    def _statistics(self, table: dict) -> dict:
        plain, apart = self.merging["merging_stats"], self.merging["merging_stats_anom"]
        shells = [r.shell(s) for s in d.read_statistics(plain)[1]]
        # Only the statistics with Friedel mates apart have the anomalous completeness.
        for shell, other in zip(shells, d.read_statistics(apart)[1], strict=True):
            extra = {
                "anom_percent_possible": other["anom_percent_possible"],
                "anom_multiplicity": other["multiplicity"],
            }
            shell |= r.shell(extra)
        out: dict[str, Any] = {
            name: d.named(table, i) for i, name in enumerate(("overall", "inner", "outer"))
        }
        # The first shell has no lower edge of its own.
        for shell in shells:
            shell.setdefault("d_res_low", out["overall"]["d_res_low"])
        model = self.experiment.get("error_model")
        return out | {"shells": shells, "isa": r.isa(*model) if model else None}

    def _resolution(self, statistics: dict | None) -> dict | None:
        if not statistics:
            return None
        rule: dict[str, Any] = {"kind": "detector_edge"}
        if self.requested is not None:
            rule = {"kind": "requested"}
        elif self.limit and not (self.reach and self.limit - self.reach < EDGE):
            rule = {"kind": "cc_half", "threshold": self.cc_half_limit}
        out = {"d_high": statistics["overall"]["d_res_high"], "rule": rule}
        if self.cc_half_limit is not None:
            crossed = self.limit if rule["kind"] == "cc_half" else None
            out["estimates"] = [
                {"criterion": "cc_half", "threshold": self.cc_half_limit, "d": crossed}
            ]
        return out

    def _cell_symmetry(self) -> dict | None:
        if self.merged is None:
            return None
        mtz = gemmi.read_mtz_file(str(self.merged))
        others = [s for s in self.equally_likely if gemmi.SpaceGroup(s) != mtz.spacegroup]
        return {
            "cell": r.cell(list(mtz.cell.parameters)),
            "space_group": r.space_group(mtz.spacegroup.hm),
            "alternatives": [{"space_group": r.space_group(s)} for s in others],
            **self.symmetry,
        }

    def _processing(self, ctx: Context, table: dict) -> dict:
        first, last = self.images
        out: dict[str, Any] = {
            "images_used": {"first": first, "last": last, "count": last - first + 1},
            "timing": r.timing(ctx),
        }
        if self.fraction_indexed is not None:
            out["fraction_indexed"] = self.fraction_indexed
        if self.experiment.get("sigma_m"):
            out["mosaicity"] = {
                "value": self.experiment["sigma_m"],
                "unit": "degrees",
                "definition": "dials.sigma_m",
            }
        if self.experiment.get("distance"):
            out["geometry"] = {
                key: {"refined": self.experiment[key], "header": self.header.get(key)}
                for key in ("distance", "beam_centre")
                if self.experiment.get(key)
            }
        wilson = (table.get("Wilson B factor") or [None])[0]
        if wilson is not None:
            out["wilson_b"] = wilson
        return out


def integration_plots(log: Path) -> list:
    """For `plots.gather`: the profiles fitted image by image, from the log of
    `dials.integrate`, which xia2 runs too."""

    def images(title: str, ytitle: str, key: str):
        found = d.integrated_by_image(log.read_text(errors="replace"))
        return plots.image_series(title, ytitle, found[key])

    return [
        lambda: images("I/σ(I) by image", "Mean I/σ(I), profile-fitted", "i_over_sigma"),
        lambda: images("Profile fit by image", "Correlation with the profile", "profile_cc"),
        lambda: images("Prediction error by image", "RMSD (pixels)", "rmsd"),
    ]


def blocks(folder: Path, logs: dict[str, Path]) -> list[dict]:
    """What the summary does not hold: figures image by image, and how the symmetry was
    chosen. `logs` are the steps', by name."""

    def said(step: str) -> str:
        path = logs.get(f"dials.{step}")
        return path.read_text(errors="replace") if path else ""

    def strong():
        found = d.strong_by_image(said("find_spots"))
        return plots.image_series("Strong pixels by image", "Strong pixels", found, digits=1)

    def symmetry():
        path = folder / "dials.symmetry.json"
        if not path.is_file():  # the space group was given
            return None
        return r.symmetry_table(d.read_elements(json.loads(path.read_text())), "z_cc", "Z(CC)")

    def screws():
        # Merging looks for absences too, in the scaled data, where they are clearer
        axes = d.read_screw_axes(said("merge")) or d.read_screw_axes(said("symmetry"))
        return plots.table(
            "Screw axes",
            ["Axis", "⟨I/σ(I)⟩ of those present", "⟨I/σ(I)⟩ of those absent", "Score"],
            [[a["axis"], a["present"], a["absent"], a["score"]] for a in axes],
        )

    integrated = integration_plots(logs["dials.integrate"]) if "dials.integrate" in logs else []
    return plots.gather(strong, *integrated, symmetry, screws)
