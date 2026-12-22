"""mxi's summary as `reduce/1` (rapd3-result-summary.md section 3).

Pure functions over what `read_summary` returns, so they are tested with output
recorded from real runs.
"""

from typing import Any

import gemmi

Steps = list[dict[str, Any]]

# Shells in mxi scale's merging summary, by the name reduce/1 gives them.
SHELLS = {"overall": "overall", "low": "inner", "high": "outer"}


def no_signal(summary: dict, cc_half_limit: float) -> str | None:
    """Why the scaled data hold no signal, or None if they do.

    The lowest-resolution shell is the strongest: if even its CC½ is below the limit
    that cuts the resolution, no resolution would pass. (mxi then keeps every shell,
    since CC½ never falls through the limit.) Where there is no CC½, as with too few
    repeated measurements, the mean I/σ(I) must reach 1.
    """
    statistics = summary.get("statistics") or {}
    cc_half = (statistics.get("inner") or {}).get("cc_half")
    if cc_half is not None:
        if cc_half >= cc_half_limit:
            return None
        said = round(cc_half, 2) + 0.0  # never "-0.00"
        return f"No measurable signal: CC½ is {said:.2f} even in the lowest-resolution shell."
    i_over_sigma = (statistics.get("overall") or {}).get("mean_i_over_sigma")
    if i_over_sigma is None or i_over_sigma >= 1:
        return None
    return f"No measurable signal: the mean I/σ(I) is {round(i_over_sigma, 1) + 0.0:.1f}."


def step(steps: Steps, name: str) -> dict | None:
    """The last record of a step, e.g. "scale" for mxi_scale."""
    found = [s for s in steps if s.get("program") == f"mxi_{name}"]
    return found[-1] if found else None


def _rows(table: dict) -> list[dict]:
    columns = table["columns"]
    n = len(table[columns[0]])
    return [{c: table[c][i] for c in columns} for i in range(n)]


def _shell(row: dict) -> dict:
    return {
        "d_res_low": row["d_max"],
        "d_res_high": row["d_min"],
        "number_obs": row.get("observations"),
        "number_unique": row.get("unique"),
        "percent_possible": row.get("completeness"),
        "multiplicity": row.get("multiplicity"),
        "mean_i_over_sigma": row.get("i_over_sigma"),
        "r_merge": row.get("rmerge"),
        "r_meas": row.get("rmeas"),
        "r_pim": row.get("rpim"),
        "cc_half": row.get("cc_half"),
        "anom_percent_possible": row.get("anom_completeness"),
        "anom_multiplicity": row.get("anom_multiplicity"),
        "cc_anom": row.get("cc_anom"),
        "anom_slope": row.get("anom_slope"),
    }


def statistics(steps: Steps) -> dict | None:
    scale = step(steps, "scale")
    if not scale or "merging_summary" not in scale:
        return None
    by_name = {r["shell"]: r for r in _rows(scale["merging_summary"])}
    if not all(name in by_name for name in SHELLS):
        return None
    stats = {ours: _shell(by_name[theirs]) for theirs, ours in SHELLS.items()}
    stats["shells"] = [
        _shell(r)
        for r in _rows(scale.get("merging_by_resolution") or {"columns": ["d_min"], "d_min": []})
    ]
    stats["isa"] = isa(scale.get("error_model_a"), scale.get("error_model_b"))
    return stats


def isa(a: float | None, b: float | None) -> float | None:
    """ISa from mxi's error model, sigma'^2 = a^2 [sigma^2 + (b I)^2] (mxi's
    docs/scaling.md): I / sigma' tends to 1 / (a b) as I grows. `a` is the error
    model's a for the part with signal, as mxi reports it."""
    if not a or not b or a <= 0 or b <= 0:
        return None
    return 1.0 / (a * b)


def resolution(
    steps: Steps, *, rule: str, cc_half_limit: float, d_min: float | None
) -> dict | None:
    """The limit used, what set it, and mxi's estimates.

    `rule` is the pipeline's setting: cc_half (mxi scale --d-min-auto) or none.
    A requested d_min wins over both. mxi applies the CC½ limit only where CC½
    falls to it; otherwise the data run to the detector's edge.
    """
    stats = statistics(steps)
    scale = step(steps, "scale")
    if stats is None or scale is None:
        return None
    d_high = stats["overall"]["d_res_high"]
    estimate = scale.get("resolution_cc_half")
    if d_min is not None:
        chosen = {"kind": "requested"}
    elif rule == "cc_half" and estimate is not None and abs(estimate - d_high) < 0.005:
        chosen = {"kind": "cc_half", "threshold": cc_half_limit}
    elif rule == "cc_half":
        chosen = {"kind": "detector_edge"}
    else:
        chosen = {"kind": "program_default", "program": "mxi"}
    estimates = [{"criterion": "cc_half", "threshold": cc_half_limit, "d": estimate}]
    if scale.get("resolution_cc_half_significance") is not None:
        estimates.append(
            {
                "criterion": "cc_half_significance",
                "threshold": None,
                "d": scale["resolution_cc_half_significance"],
            }
        )
    return {"d_high": d_high, "rule": chosen, "estimates": estimates}


def _space_group(symbol: str) -> dict:
    sg = gemmi.SpaceGroup(symbol)
    return {"number": sg.number, "symbol": sg.hm}


def cell_symmetry(steps: Steps) -> dict | None:
    sym, scale = step(steps, "symmetry"), step(steps, "scale")
    if not sym or not sym.get("space_group"):
        return None
    source = scale or sym
    cell = source.get("two_theta_cell") or source.get("cell")
    su = source.get("two_theta_cell_esd") if source.get("two_theta_cell") else None
    if not cell:
        return None
    names = ("a", "b", "c", "alpha", "beta", "gamma")
    confidence = None
    subgroups = sym.get("subgroups")
    if subgroups:
        for row in _rows(subgroups):
            if row.get("patterson_group") == sym.get("laue_group"):
                confidence = row.get("likelihood")
                break
    reindex = sym.get("reindex")
    return {
        "cell": {n: {"value": cell[i], "su": su[i] if su else None} for i, n in enumerate(names)},
        "space_group": _space_group(sym["space_group"]),
        "reindex": None if reindex in (None, "", "a,b,c") else reindex,
        "laue_group": sym.get("laue_group"),
        "laue_confidence": confidence,
        "ambiguous_screw_axes": [],
        "alternatives": [
            {"space_group": _space_group(s), "score": None}
            for s in sym.get("indistinguishable_by_absences") or []
        ],
    }


def processing(
    steps: Steps, *, timing: dict[str, float], pixel_mm: tuple[float, float] | None
) -> dict:
    out: dict[str, Any] = {"timing": timing}
    imp = step(steps, "import")
    if imp and imp.get("sweeps"):
        first, last = imp["sweeps"]["first_image"][0], imp["sweeps"]["last_image"][-1]
        out["images_used"] = {"first": first, "last": last, "count": last - first + 1}
    index = step(steps, "index")
    if index and index.get("indexed_fraction") is not None:
        out["fraction_indexed"] = index["indexed_fraction"]
    integrate = step(steps, "integrate")
    if integrate and integrate.get("profile_model"):
        sigma_m = integrate["profile_model"]["sigma_m_deg"]
        if sigma_m:
            out["mosaicity"] = {"value": sigma_m[0], "unit": "degrees", "definition": "mxi.sigma_m"}
    refine = step(steps, "refine")
    if index and refine and refine.get("geometry"):
        out["geometry"] = geometry(refine["geometry"], index.get("geometry_given") or {}, pixel_mm)
    return out


def geometry(refined: dict, header: dict, pixel_mm: tuple[float, float] | None) -> dict:
    """Refined distance, beam centre and wavelength beside the header values."""
    out: dict[str, Any] = {}
    if refined.get("distance") is not None:
        out["distance"] = {"refined": refined["distance"], "header": header.get("distance")}
    if refined.get("wavelength") is not None:
        out["wavelength"] = {"refined": refined["wavelength"], "header": header.get("wavelength")}
    centre, given = refined.get("beam_centre_px"), header.get("beam_centre_px")
    if centre and pixel_mm:

        def mm(px):
            return [px[0] * pixel_mm[0], px[1] * pixel_mm[1]]

        out["beam_centre"] = {"refined": mm(centre), "header": mm(given) if given else None}
    return out


def extras(steps: Steps) -> dict:
    out = {}
    scale = step(steps, "scale") or {}
    for key in ("error_model_a", "error_model_b", "outliers", "two_theta_rmsd_deg"):
        if scale.get(key) is not None:
            out[f"mxi.{key}"] = scale[key]
    find = step(steps, "find") or {}
    if find.get("spots") is not None:
        out["mxi.spots"] = find["spots"]
    return out


def reduce_summary(
    steps: Steps,
    *,
    rule: str,
    cc_half_limit: float,
    d_min: float | None,
    timing: dict[str, float],
    pixel_mm: tuple[float, float] | None,
) -> dict:
    """As much of reduce/1 as the steps so far give."""
    return {
        "statistics": statistics(steps),
        "resolution": resolution(steps, rule=rule, cc_half_limit=cc_half_limit, d_min=d_min),
        "cell_symmetry": cell_symmetry(steps),
        "processing": processing(steps, timing=timing, pixel_mm=pixel_mm),
        "extras": extras(steps),
    }


POINTS = 360  # the most points a plot by image takes, as mxi's report bins by the degree


def _binned(values: list, first: int, points: int = POINTS) -> tuple[list, list]:
    """Image numbers and the mean of each bin, for a value given image by image."""
    n = len(values)
    width = max(1, -(-n // points))
    xs, ys = [], []
    for start in range(0, n, width):
        part = [v for v in values[start : start + width] if v is not None]
        if part:
            xs.append(first + start + (min(width, n - start) - 1) / 2)
            ys.append(round(sum(part) / len(part), 3))
    return xs, ys


def _by_image(title: str, ytitle: str, traces: list[dict], *, ymin: float | None = 0) -> dict:
    yaxis: dict = {"title": {"text": ytitle}}
    if ymin is not None:
        top = max((y for t in traces for y in t["y"] if y is not None), default=1)
        yaxis["range"] = [ymin, top * 1.05 if top > 0 else 1]
    return {
        "type": "plot",
        "title": title,
        "figure": {
            "data": [{"type": "scatter", "mode": "lines", **t} for t in traces],
            "layout": {"xaxis": {"title": {"text": "Image"}}, "yaxis": yaxis},
        },
    }


def _named(traces: list[dict], sweeps: int) -> list[dict]:
    """Each trace named by its sweep, where there is more than one."""
    return [t if sweeps > 1 else {k: v for k, v in t.items() if k != "name"} for t in traces]


def blocks(steps: Steps, by_image: list[dict] | None = None) -> list[dict]:
    """mxi's figures image by image, which the reduce/1 summary does not hold.

    The statistics by resolution are the summary's, drawn by the site's view of
    reduce/1 for any pipeline, so they are not repeated here. From spot finding,
    the spots on each image; from scaling, the mean inverse scale and I/σ(I) of
    the reflections scaled on each image (`by_image`, read from the scaled file);
    from refinement, the cell over the scan.
    """
    out = []
    find = step(steps, "find") or {}
    per_image = find.get("spots_per_image") or []
    firsts = find.get("first_image") or [1] * len(per_image)
    traces = []
    for n, (spots, first) in enumerate(zip(per_image, firsts, strict=False)):
        x, y = _binned(list(spots), int(first))
        traces.append({"name": f"Sweep {n + 1}", "x": x, "y": y})
    if traces:
        out.append(_by_image("Spots by image", "Spots", _named(traces, len(traces))))
    sweeps = by_image or []
    if sweeps:
        scale = [
            {"name": f"Sweep {n + 1}", "x": w["image"], "y": w["inverse_scale"]}
            for n, w in enumerate(sweeps)
        ]
        isigma = [
            {"name": f"Sweep {n + 1}", "x": w["image"], "y": w["i_over_sigma"]}
            for n, w in enumerate(sweeps)
        ]
        out.append(_by_image("Scale by image", "Mean inverse scale", _named(scale, len(scale))))
        out.append(
            _by_image("I/σ(I) by image", "Mean I/σ(I), unmerged", _named(isigma, len(isigma)))
        )
    refine = step(steps, "refine") or {}
    cells = refine.get("cell_over_scan") or []
    if len(cells) == 1 and cells[0].get("image"):
        c = cells[0]
        traces = []
        for k in ("a", "b", "c"):
            values = [v for v in c.get(k) or [] if v is not None]
            if values:
                mean = sum(values) / len(values)
                change = [None if v is None else round(100 * (v / mean - 1), 4) for v in c[k]]
                traces.append({"name": f"{k} ({mean:.2f} Å)", "x": c["image"], "y": change})
        if traces:
            title, ytitle = "Cell over the scan", "Change from the mean (%)"
            out.append(_by_image(title, ytitle, traces, ymin=None))
    return out
