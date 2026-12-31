"""What `rapd-integrate` has found so far, as `reduce/1` (rapd3-result-summary.md 3)."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rapd3.runner.pipeline import Context
from rapd3_pipelines import plots
from rapd3_pipelines import reduction as r
from rapd3_pipelines.nxmx import Geometry
from rapd3_pipelines.reduction import space_group
from rapd3_pipelines.wrappers import ccp4
from rapd3_pipelines.wrappers import xds as x

__all__ = ["Found", "space_group"]


@dataclass
class Found:
    images: tuple[int, int]
    requested: float | None = None
    geometry: Geometry | None = None
    indexed: tuple[int, int] | None = None
    header: dict = field(default_factory=dict)  # of XDS_ASCII.HKL
    shells: list[dict] = field(default_factory=list)  # CORRECT's
    significant: float | None = None  # where CC½ stops being significant
    edge: float | None = None  # the end of the first integration's last shell
    second_pass: str | None = None  # why the second integration failed, if it did
    symmetry: dict = field(default_factory=dict)  # POINTLESS's
    merging: dict | None = None  # AIMLESS's
    was_cut: bool = False  # by AIMLESS's limits, after the first cut
    wilson_b: float | None = None
    _chosen: dict = field(default_factory=dict)  # the limits of the first merging

    def cut(self, cc_half: float, i_over_sigma: float) -> float | None:
        """The lower of the two resolutions where CC½ and I/σ(I) fall to their limits."""
        limits = self.merging["limits"] if self.merging else {}
        self._chosen = {
            ("cc_half", cc_half): limits.get(("CChalf", cc_half))
            or _falls_to(self.merging["shells"], "cc_half", cc_half),
            ("i_over_sigma", i_over_sigma): limits.get(("I/sd", i_over_sigma))
            or _falls_to(self.merging["shells"], "mean_i_over_sigma", i_over_sigma),
        }
        return max((d for d in self._chosen.values() if d), default=None)

    def summary(self, ctx: Context) -> dict[str, Any]:
        return {
            "statistics": self._statistics(),
            "resolution": self._resolution(),
            "cell_symmetry": self._cell_symmetry(),
            "processing": self._processing(ctx),
            "extras": self._extras(),
        }

    def _statistics(self) -> dict | None:
        if not self.merging:
            return None
        low = self.merging["overall"]["d_res_low"]
        shells = [r.shell(v) for v in self.merging["shells"]]
        for v in shells:
            if v.get("d_res_low", low) >= low or "d_res_low" not in v:
                v["d_res_low"] = low
        shells = [v for v in shells if v["d_res_low"] >= v["d_res_high"]]
        return {k: r.shell(self.merging[k]) for k in ("overall", "inner", "outer")} | {
            "shells": shells,
            "isa": self.header.get("isa"),
        }

    def _resolution(self) -> dict | None:
        if not self.merging:
            return None
        d_high = self.merging["overall"]["d_res_high"]
        if self.requested is not None:
            rule: dict[str, Any] = {"kind": "requested"}
        elif self.was_cut:
            (kind, threshold), _ = max(self._chosen.items(), key=lambda i: i[1] or 0)
            rule = {"kind": kind, "threshold": threshold}
        elif self.significant is not None and not self._reached_edge():
            rule = {"kind": "program_default", "program": "XDS"}
        else:
            rule = {"kind": "detector_edge"}
        estimates = [
            {"criterion": kind, "threshold": threshold, "d": d}
            for (kind, threshold), d in self._chosen.items()
        ]
        estimates.append({"criterion": "cc_half_significance", "d": self.significant})
        return {"d_high": d_high, "rule": rule, "estimates": estimates}

    def _reached_edge(self) -> bool:
        """Whether the first integration's last shell was still significant."""
        return self.edge is not None and self.significant <= self.edge + 0.005

    def _cell_symmetry(self) -> dict | None:
        cell, group = self.header.get("cell"), self.header.get("space_group")
        if self.merging:
            cell = self.merging["cell"] or cell
            group = self.merging["space_group"] or self.symmetry.get("space_group") or group
        if not cell or not group:
            return None
        out: dict[str, Any] = {"cell": r.cell(cell), "space_group": space_group(group)}
        if self.symmetry:
            out |= {
                "reindex": self.symmetry.get("reindex"),
                "laue_group": self.symmetry.get("laue_group"),
                "laue_confidence": self.symmetry.get("laue_probability"),
                "alternatives": [
                    {"space_group": space_group(a["space_group"]), "score": a["score"]}
                    for a in self.symmetry.get("alternatives") or []
                ],
            }
        return out

    def _processing(self, ctx: Context) -> dict:
        first, last = self.images
        names = {"xds_par": "xds"}
        out: dict[str, Any] = {
            "images_used": {"first": first, "last": last, "count": last - first + 1},
            "timing": r.timing(ctx, names),
        }
        if self.indexed and self.indexed[1]:
            out["fraction_indexed"] = min(1.0, self.indexed[0] / self.indexed[1])
        h, g = self.header, self.geometry
        if h.get("reflecting_range_esd"):
            out["mosaicity"] = {
                "value": h["reflecting_range_esd"],
                "unit": "degrees",
                "definition": "xds.reflecting_range_esd",
            }
        if h.get("distance") and g:
            geometry: dict[str, Any] = {
                "distance": {"refined": h["distance"], "header": g.distance}
            }
            centre = x.beam_centre(h | {"pixel": g.pixel})
            if centre:
                given = x.beam_centre(
                    {
                        "beam": list(g.beam),
                        "origin": list(g.origin),
                        "distance": g.distance,
                        "pixel": g.pixel,
                    }
                )
                geometry["beam_centre"] = {"refined": _mm(centre, g), "header": _mm(given, g)}
            out["geometry"] = geometry
        if self.wilson_b is not None:
            out["wilson_b"] = self.wilson_b
        return out

    def _extras(self) -> dict:
        out: dict[str, Any] = {}
        if self.header.get("variance_model"):
            out["xds.variance_model"] = self.header["variance_model"]
        if self.second_pass:
            out["rapd.second_pass_failed"] = self.second_pass
        return out


def _mm(centre: tuple[float, float], g: Geometry) -> list[float]:
    """From XDS's pixels, whose first is centred at 1, to NXmx's millimetres."""
    return [(centre[i] - 0.5) * g.pixel[i] for i in (0, 1)]


def _falls_to(shells: list[dict], key: str, limit: float) -> float | None:
    """The high edge of the last shell before the figure falls below `limit`."""
    last = None
    for v in shells:
        if v.get(key) is None or v[key] < limit:
            break
        last = v["d_res_high"]
    return last


def blocks(xds: Path, workdir: Path, *, was_cut: bool) -> list[dict]:
    """What the summary does not hold: XDS's figures image by image, from its last
    integration, AIMLESS's R by batch, the L-test, and how the symmetry was chosen."""

    def images(title: str, ytitle: str, column: str, digits: int = 3):
        found = x.by_image((xds / "INTEGRATE.LP").read_text(errors="replace"))
        return plots.image_series(title, ytitle, found.get(column, {}), digits=digits)

    def rmerge():
        rows = ccp4.read_batches(workdir / ("aimless_cut.xml" if was_cut else "aimless.xml"))
        if not rows:
            return None
        # AIMLESS thins a long run itself, so a batch stands for those after it
        every = -(-len(rows) // plots.POINTS)
        parts = [rows[i : i + every] for i in range(0, len(rows), every)]
        trace = {
            "x": [round(sum(b for b, _ in p) / len(p), 1) for p in parts],
            "y": [round(sum(v for _, v in p) / len(p), 3) for p in parts],
        }
        return plots.by_image("Rmerge by batch", "Rmerge (AIMLESS)", [trace], xtitle="Batch")

    def l_test():
        return ccp4.read_l_test((workdir / "ctruncate.log").read_text(errors="replace"))

    def twinning():
        test = l_test()
        if "observed" not in test:
            return None
        names = {"observed": "Observed", "untwinned": "Untwinned", "twin": "Perfect twin"}
        return plots.plot(
            "Twinning: the L-test",
            {"title": {"text": "|L|"}, "range": [0, 1]},
            {"title": {"text": "Share of reflections"}, "range": [0, 1]},
            [
                {"name": name, "x": test["l"], "y": test[key]}
                | ({} if key == "observed" else {"line": {"dash": "dash"}})
                for key, name in names.items()
            ],
        )

    def remark():
        mean = l_test().get("mean")
        if mean is None:
            return None
        said = "Perhaps twinned" if mean < ccp4.TWINNED else "Not twinned"
        return plots.noticing(
            [f"{said}, by the L-test: ⟨|L|⟩ is {mean:.3f} (0.5 untwinned, 0.375 a perfect twin)."]
        )

    xml = workdir / "pointless.xml"
    return plots.gather(
        remark,
        lambda: images("Scale by image", "XDS scale", "SCALE"),
        lambda: images("Strong spots by image", "Strong spots", "NSTRONG", 1),
        lambda: images("Mosaicity by image", "Mosaicity (°, SIGMAR)", "SIGMAR", 4),
        rmerge,
        twinning,
        lambda: r.symmetry_table(ccp4.read_elements(xml), "r_meas", "Rmeas"),
        lambda: plots.table(
            "Screw axes",
            ["Axis", "Reflections", "Probability"],
            [[a["axis"], a["reflections"], a["probability"]] for a in ccp4.read_screw_axes(xml)],
        ),
    )
