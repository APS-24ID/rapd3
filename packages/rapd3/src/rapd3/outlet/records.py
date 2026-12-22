"""The outlet's records, made from rapd3's documents (ADR 0016).

PROPOSAL: version 1 of each kind, as agreed with rapd3's maintainer on 2026-12-22,
pending remote's developers. The JSON Schemas beside this file (`schemas/`) are the
published definitions; `tests/test_outlet.py` checks what the outlet writes against
them.

Each function takes rapd3's documents as MongoDB holds them and returns the record
without its `seq` and `written`, which the outlet adds as it writes. Ids stay BSON
object ids in the database, as in rapd3's own; times are rapd3's ISO 8601 strings.
"""

from typing import Any

VERSION = 1

# The outlet's kinds, with their collections in the outlet's database and the
# address of each record's page on rapd3's website, under the base address a reader
# is configured with.
KINDS = {
    "dataset": {"collection": "datasets", "page": "/datasets/{_id}"},
    "job": {"collection": "jobs", "page": "/datasets/{dataset_id}"},
    "result_summary": {"collection": "result_summaries", "page": "/results/{_id}"},
}

# What the dataset record copies from the sender's signal, kept in rapd3's `meta`.
FROM_SIGNAL = (
    "beamline",
    "run_number",
    "puck",
    "sample_position",
    "sample_id",
    "crystal",
    "point",
    "expected_frames",
    "frames_written",
)


def _whose(dataset: dict | None) -> dict:
    """What every record says of its dataset, and each notice repeats: the detector's
    series id, by which outside systems identify the data, its session and its group."""
    meta = (dataset or {}).get("meta") or {}
    return {
        "series_unique_id": meta.get("series_unique_id"),
        "session_id": meta.get("session_id"),
        "group": meta.get("group_name"),
    }


def dataset_record(dataset: dict) -> dict:
    meta = dataset.get("meta") or {}
    original = next((loc for loc in dataset.get("locations") or [] if loc.get("original")), {})
    return {
        "_id": dataset["_id"],
        "v": VERSION,
        "created": dataset["created"],
        "kind": dataset.get("kind"),
        "state": dataset.get("state"),
        "source": dataset.get("source"),
        "source_dataset_id": dataset.get("source_dataset_id"),
        **_whose(dataset),
        "storage": original.get("storage"),
        "key": original.get("key"),
        **{name: meta.get(name) for name in FROM_SIGNAL},
        "first": dataset.get("first"),
        "last": dataset.get("last"),
    }


def job_record(job: dict, dataset: dict | None, result: dict | None, changed: str | None) -> dict:
    """`changed`: when the job's last finished step was reported, as the outlet saw it."""
    message = job.get("reason")
    if job.get("state") == "negative" and result is not None:
        negative = (result.get("document") or {}).get("summary", {}).get("negative") or {}
        message = negative.get("message") or result.get("negative_reason")
    step = job.get("step")
    return {
        "_id": job["_id"],
        "v": VERSION,
        "dataset_id": job.get("dataset_id"),
        **_whose(dataset),
        "pipeline": job["pipeline"],
        "question": job["question"],
        "standard": bool(job.get("standard")),
        "attempt": job.get("attempt", 1),
        "state": job["state"],
        "queued_at": job.get("queued_at"),
        "started_at": job.get("started_at"),
        "ended_at": job.get("ended_at"),
        "progress": None if step is None else {"step": step, "changed": changed},
        "outcome": {"message": message, "result_id": job.get("result_id")},
    }


def summary_record(result: dict, job: dict | None, dataset: dict | None) -> dict:
    document = result.get("document") or {}
    summary = document.get("summary") or {}
    name = document.get("summary_version") or f"{result['question']}/1"
    negative = summary.get("negative")
    return {
        "_id": result["_id"],
        "v": VERSION,
        "created": result["created"],
        "job_id": result["job_id"],
        "dataset_id": result.get("dataset_id"),
        **_whose(dataset),
        "pipeline": (job or {}).get("pipeline"),
        "summary": name,
        "outcome": result["outcome"],
        "negative": (
            {"reason": negative.get("reason"), "message": negative.get("message")}
            if negative
            else None
        ),
        "figures": FIGURES.get(name, lambda _s: {})(summary),
    }


# The figures of each summary: what a reader shows for it.


def _get(d: Any, *path: str) -> Any:
    for name in path:
        if not isinstance(d, dict):
            return None
        d = d.get(name)
    return d


SHELL = {
    "completeness": "percent_possible",
    "multiplicity": "multiplicity",
    "i_over_sigma": "mean_i_over_sigma",
    "r_merge": "r_merge",
    "r_meas": "r_meas",
    "r_pim": "r_pim",
    "cc_half": "cc_half",
    "cc_anom": "cc_anom",
    "unique": "number_unique",
}


def _shell(shell: Any) -> dict | None:
    if not isinstance(shell, dict):
        return None
    return {name: shell.get(field) for name, field in SHELL.items()}


CELL = ("a", "b", "c", "alpha", "beta", "gamma")


def _cell(cell: Any) -> dict | None:
    return {k: _get(cell, k, "value") for k in CELL} if cell else None


def reduce_1(summary: dict) -> dict:
    cs = summary.get("cell_symmetry") or {}
    group = cs.get("space_group")
    stats = summary.get("statistics") or {}
    processing = summary.get("processing") or {}
    mosaicity = processing.get("mosaicity")
    images = processing.get("images_used")
    return {
        "space_group": {"number": group["number"], "symbol": group["symbol"]} if group else None,
        "cell": _cell(cs.get("cell")),
        "d_high": _get(summary, "resolution", "d_high"),
        "d_low": _get(stats, "overall", "d_res_low"),
        "overall": _shell(stats.get("overall")),
        "outer": _shell(stats.get("outer")),
        "isa": stats.get("isa"),
        "mosaicity": (
            {k: mosaicity.get(k) for k in ("value", "unit", "definition")} if mosaicity else None
        ),
        "wilson_b": processing.get("wilson_b"),
        "images_used": {"first": images["first"], "last": images["last"]} if images else None,
    }


def fit_ligand_1(summary: dict) -> dict:
    refinement = summary.get("refinement") or {}
    return {
        "r_work": _before_after(refinement.get("r_work")),
        "r_free": _before_after(refinement.get("r_free")),
        "d_high": refinement.get("d_high"),
        "placement": _get(summary, "model", "placement"),
        "free_set": _get(summary, "free_set", "kind"),
    }


def _before_after(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    return {"before": value.get("before"), "after": value.get("after")}


def characterise_1(summary: dict) -> dict:
    """The lattice is the highest symmetry the cell fits, in its conventional setting."""
    lattice = summary.get("lattice") or {}
    images = summary.get("images") or []
    return {
        "lattice": _get(lattice, "lattice", "lattice"),
        "cell": _cell(_get(lattice, "lattice", "cell")),
        "indexed_fraction": lattice.get("indexed_fraction"),
        "d_estimate": _get(summary, "resolution_estimate", "d"),
        "mosaicity": summary.get("mosaicity"),
        "angles_from": summary.get("angles_from"),
        "images": [
            {k: image.get(k) for k in ("image", "omega", "width", "spots", "indexed")}
            for image in images
        ],
    }


FIGURES = {
    "reduce/1": reduce_1,
    "fit-ligand/1": fit_ligand_1,
    "characterise/1": characterise_1,
}


# What a notice shows of its record at once, before the record is read: a few figures,
# rounded for display. The record holds them all, unrounded.


def show(kind: str, record: dict) -> dict | None:
    if kind == "job":
        if record["state"] in ("negative", "failed", "lost", "cancelled"):
            return {"message": record["outcome"]["message"]}
        progress = record["progress"]
        return {"after": progress["step"]} if record["state"] == "running" and progress else None
    if kind == "result_summary":
        said = {"summary": record["summary"]}
        if record["negative"]:
            return said | {"message": record["negative"]["message"]}
        return said | SHOWN.get(record["summary"], lambda _f: {})(record["figures"])
    return None


def _round(value: Any, digits: int) -> Any:
    return None if value is None else round(value, digits)


def _show_cell(cell: dict | None) -> list | None:
    return [_round(cell[k], 2) for k in CELL] if cell else None


def _show_reduce_1(figures: dict) -> dict:
    overall = figures["overall"] or {}
    return {
        "space_group": _get(figures, "space_group", "symbol"),
        "cell": _show_cell(figures["cell"]),
        "d_high": _round(figures["d_high"], 2),
        "completeness": _round(overall.get("completeness"), 1),
        "multiplicity": _round(overall.get("multiplicity"), 1),
        "i_over_sigma": _round(overall.get("i_over_sigma"), 1),
        "cc_half": _round(overall.get("cc_half"), 3),
        "r_meas": _round(overall.get("r_meas"), 3),
        "isa": _round(figures["isa"], 1),
    }


def _show_fit_ligand_1(figures: dict) -> dict:
    return {
        "r_work": _round(_get(figures, "r_work", "after"), 3),
        "r_free": _round(_get(figures, "r_free", "after"), 3),
        "d_high": _round(figures["d_high"], 2),
    }


def _show_characterise_1(figures: dict) -> dict:
    return {
        "lattice": figures["lattice"],
        "cell": _show_cell(figures["cell"]),
        "indexed": _round(figures["indexed_fraction"], 3),
        "d_estimate": _round(figures["d_estimate"], 2),
        "strategy": None,  # rapd3 plans none from a snapshot yet (ADR 0018)
    }


SHOWN = {
    "reduce/1": _show_reduce_1,
    "fit-ligand/1": _show_fit_ligand_1,
    "characterise/1": _show_characterise_1,
}
