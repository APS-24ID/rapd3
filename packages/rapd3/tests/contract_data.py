"""Synthetic results for the contract's tests: small real files and documents."""

import copy
from pathlib import Path

import gemmi
import numpy as np

from rapd3.contract.result import file_sha256, seal

CELL = gemmi.UnitCell(40, 50, 60, 90, 90, 90)


def _mtz(columns: list[tuple[str, str]], rows: list[list[float]], batches: int = 0):
    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = gemmi.find_spacegroup_by_name("P 21 21 21")
    mtz.set_cell_for_all(CELL)
    mtz.add_dataset("x")
    for label, kind in columns:
        mtz.add_column(label, kind)
    for n in range(1, batches + 1):
        b = gemmi.Mtz.Batch()
        b.number = n
        b.dataset_id = 1
        mtz.batches.append(b)
    mtz.set_data(np.array(rows, dtype=np.float32))
    return mtz


def write_merged(path: Path, *, free_r: bool = True) -> Path:
    columns = [("IMEAN", "J"), ("SIGIMEAN", "Q")] + ([("FreeR_flag", "I")] if free_r else [])
    rows = [
        [1, 2, 3, 10.0, 1.0] + ([0.0] if free_r else []),
        [2, 0, 1, 5.0, 1.0] + ([1.0] if free_r else []),
    ]
    _mtz(columns, rows).write_to_file(str(path))
    return path


def write_unmerged(path: Path, *, batches: int = 2) -> Path:
    columns = [("M/ISYM", "Y"), ("BATCH", "B"), ("I", "J"), ("SIGI", "Q")]
    rows = [[1, 2, 3, 1, 1, 10.0, 1.0], [2, 0, 1, 1, 2, 5.0, 1.0]]
    _mtz(columns, rows, batches).write_to_file(str(path))
    return path


def write_map_coefficients(path: Path) -> Path:
    columns = [("FWT", "F"), ("PHWT", "P"), ("DELFWT", "F"), ("PHDELWT", "P")]
    _mtz(columns, [[1, 2, 3, 10.0, 30.0, 1.0, 90.0]]).write_to_file(str(path))
    return path


def write_model(path: Path) -> Path:
    st = gemmi.Structure()
    st.cell = CELL
    st.spacegroup_hm = "P 21 21 21"
    model = gemmi.Model(1)
    chain = gemmi.Chain("A")
    residue = gemmi.Residue()
    residue.name = "GLY"
    residue.seqid = gemmi.SeqId("1")
    atom = gemmi.Atom()
    atom.name = "CA"
    atom.element = gemmi.Element("C")
    atom.pos = gemmi.Position(1, 2, 3)
    residue.add_atom(atom)
    chain.add_residue(residue)
    model.add_chain(chain)
    st.add_model(model)
    st.setup_entities()
    st.make_mmcif_document().write_file(str(path))
    return path


def shell(low: float, high: float) -> dict:
    return {
        "d_res_low": low,
        "d_res_high": high,
        "number_obs": 1000,
        "number_unique": 250,
        "percent_possible": 99.5,
        "multiplicity": 4.0,
        "mean_i_over_sigma": 12.5,
        "r_merge": 0.05,
        "r_meas": 0.06,
        "r_pim": 0.03,
        "cc_half": 0.998,
    }


def value(v: float) -> dict:
    return {"value": v, "su": 0.01}


REDUCE_SUMMARY = {
    "statistics": {
        "overall": shell(40.0, 1.8),
        "inner": shell(40.0, 4.9),
        "outer": shell(1.85, 1.8),
        "shells": [shell(40.0, 4.9), shell(4.9, 2.5), shell(2.5, 1.8)],
    },
    "resolution": {
        "d_high": 1.8,
        "rule": {"kind": "cc_half", "threshold": 0.3},
        "estimates": [{"criterion": "cc_half", "threshold": 0.3, "d": 1.8}],
    },
    "cell_symmetry": {
        "cell": {
            "a": value(40),
            "b": value(50),
            "c": value(60),
            "alpha": value(90),
            "beta": value(90),
            "gamma": value(90),
        },
        "space_group": {"number": 19, "symbol": "P 21 21 21"},
        "alternatives": [{"space_group": {"number": 16, "symbol": "P 2 2 2"}, "score": 0.1}],
    },
    "processing": {
        "images_used": {"first": 1, "last": 3600, "count": 3600},
        "fraction_indexed": 0.92,
        "mosaicity": {"value": 0.05, "unit": "degrees", "definition": "mxi.sigma_m"},
        "timing": {"find": 32.1, "integrate": 17.6},
    },
    "extras": {"mxi.isa": 25.3},
}

FIT_SUMMARY = {
    "model": {
        "sha256": "a" * 64,
        "project_id": "p1",
        "file_name": "apo.cif",
        "placement": "rigid_body",
        "program": "refmac5",
    },
    "refinement": {
        "r_work": {"before": 0.30, "after": 0.20},
        "r_free": {"before": 0.32, "after": 0.24},
        "rmsd_bonds": 0.01,
        "rmsd_angles": 1.5,
        "d_high": 1.8,
        "cycles": 8,
        "program": "refmac5",
        "version": "5.8.0430",
    },
    "free_set": {"kind": "fresh"},
    "blobs": [
        {
            "position": [1.0, 2.0, 3.0],
            "peak_sigma": 6.1,
            "volume": 40.0,
            "score": 120.0,
            "nearest": [{"chain": "A", "number": "42A", "name": "TYR", "distance": 3.1}],
        },
        {"position": [4.0, 5.0, 6.0], "peak_sigma": 4.2, "volume": 12.0, "score": 30.0},
    ],
}


def cell(a, b, c, alpha=90.0, beta=90.0, gamma=90.0) -> dict:
    keys = ("a", "b", "c", "alpha", "beta", "gamma")
    return {k: value(v) for k, v in zip(keys, (a, b, c, alpha, beta, gamma), strict=True)}


CHARACTERISE_SUMMARY = {
    "images": [
        {"image": 1, "omega": 290.0, "width": 1.0, "spots": 1030, "indexed": 1028},
        {"image": 2, "omega": 380.0, "width": 1.0, "spots": 923, "indexed": None},
    ],
    "lattice": {
        "cell": cell(57.7, 57.66, 149.8, 89.88, 89.96, 90.03),
        "lattice": {"lattice": "tP", "cell": cell(57.68, 57.68, 149.8), "distortion": 0.12},
        "alternatives": [
            {"lattice": "oP", "cell": cell(57.66, 57.7, 149.8), "distortion": 0.12},
            {"lattice": "oC", "cell": cell(81.5, 81.6, 149.8), "distortion": 0.12},
            {"lattice": "mP", "cell": cell(57.66, 149.8, 57.7, 90, 90.03, 90), "distortion": 0.1},
            {
                "lattice": "aP",
                "cell": cell(57.66, 57.7, 149.8, 89.88, 89.96, 90.03),
                "distortion": 0.0,
            },
        ],
        "indexed_fraction": 0.998,
        "from_images": [1],
    },
    "resolution_estimate": {"d": 2.0, "method": "spot extent (mxi index)"},
    "angles_from": "signal",
}


def file_ref(path: Path, role: str, fmt: str, storage: str = "results", **extra) -> dict:
    sha, size = file_sha256(path)
    return {
        "role": role,
        "name": path.name,
        "sha256": sha,
        "size": size,
        "format": fmt,
        "where": {"kind": "storage", "storage": storage, "path": path.name},
        **extra,
    }


def _execution(pipeline: str, outcome: str = "succeeded") -> dict:
    return {
        "pipeline": pipeline,
        "pipeline_version": "1.0.0",
        "rapd3_version": "0.0.1",
        "worker": {"id": "w1", "host": "gpu1"},
        "started": "2026-12-13T20:00:00+00:00",
        "ended": "2026-12-13T20:00:50+00:00",
        "outcome": outcome,
        "programs": [{"name": "mxi", "version": "1.3.5", "command": ["mxi", "process", "x"]}],
    }


def _request(question: str, pipeline: str) -> dict:
    return {
        "requester": {"kind": "rule", "id": "standard-reduce"},
        "at": "2026-12-13T20:00:00+00:00",
        "question": question,
        "pipeline": pipeline,
        "settings_given": {},
        "settings": {"d_min": None, "gpu": True},
    }


def make_data(folder: Path) -> dict:
    """A tiny 'dataset' on disk, and its input record."""
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for name, content in (("x_master.h5", b"master"), ("x_000001.h5", b"frames" * 100)):
        (folder / name).write_bytes(content)
        sha, size = file_sha256(folder / name)
        files.append({"name": name, "sha256": sha, "size": size})
    return {
        "kind": "dataset",
        "dataset_id": "d1",
        "master": str(folder / "x_master.h5"),
        "first": 1,
        "last": 3600,
        "files": files,
    }


def make_reduce(results: Path, data: Path) -> tuple[dict, dict[str, Path]]:
    """A sealed reduce/1 result, its files written under `results`."""
    results.mkdir(parents=True, exist_ok=True)
    paths = {
        "merged.mtz": write_merged(results / "merged.mtz"),
        "scaled.mtz": write_unmerged(results / "scaled.mtz"),
        "mxi.log": results / "mxi.log",
        "report.html": results / "report.html",
    }
    paths["mxi.log"].write_text("mxi 1.3.5\nfinished\n")
    paths["report.html"].write_text("<html><body><p>ok</p></body></html>")
    doc = {
        "result_id": "r1",
        "job_id": "j1",
        "question": "reduce",
        "summary_version": "reduce/1",
        "summary": copy.deepcopy(REDUCE_SUMMARY),
        "blocks": [
            {
                "type": "keyvalue",
                "title": "Overall",
                "items": [{"label": "Resolution", "value": 1.8, "unit": "Å"}],
            },
            {"type": "text", "title": "Log tail", "text": "finished"},
        ],
        "files": [
            file_ref(paths["merged.mtz"], "merged", "mtz"),
            file_ref(paths["scaled.mtz"], "unmerged", "mtz"),
            file_ref(paths["mxi.log"], "log", "text"),
            file_ref(paths["report.html"], "report", "html"),
        ],
        "provenance": {
            "request": _request("reduce", "mxi-reduce"),
            "execution": _execution("mxi-reduce"),
            "lineage": [],
            "inputs": [make_data(data)],
            "input_hash": "0" * 64,
        },
        "supersedes": None,
    }
    return seal(doc), paths


def make_fit(
    results: Path, reduced: dict, project_file: Path | None = None
) -> tuple[dict, dict[str, Path]]:
    """A sealed fit-ligand/1 result built on `reduced`'s merged file and a project model."""
    model_sha = file_sha256(project_file)[0] if project_file else "a" * 64
    results.mkdir(parents=True, exist_ok=True)
    paths = {
        "final.cif": write_model(results / "final.cif"),
        "final.mtz": write_map_coefficients(results / "final.mtz"),
        "dimple.log": results / "dimple.log",
    }
    paths["dimple.log"].write_text("dimple 2.6.2\n")
    merged = next(f for f in reduced["files"] if f["role"] == "merged")
    doc = {
        "result_id": "r2",
        "job_id": "j2",
        "question": "fit-ligand",
        "summary_version": "fit-ligand/1",
        "summary": copy.deepcopy(FIT_SUMMARY)
        | {"model": FIT_SUMMARY["model"] | {"sha256": model_sha}},
        "blocks": [{"type": "viewer3d", "title": "Model and maps"}],
        "files": [
            file_ref(paths["final.cif"], "model", "mmcif"),
            file_ref(paths["final.mtz"], "map_coefficients", "mtz"),
            file_ref(paths["dimple.log"], "log", "text"),
        ],
        "provenance": {
            "request": _request("fit-ligand", "dimple-refine"),
            "execution": _execution("dimple-refine"),
            "lineage": [reduced["job_id"]],
            "inputs": [
                {
                    "kind": "result",
                    "job_id": reduced["job_id"],
                    "role": "merged",
                    "sha256": merged["sha256"],
                    "record_hash": reduced["record_hash"],
                },
                {
                    "kind": "project_file",
                    "project_id": "p1",
                    "name": "apo.cif",
                    "sha256": model_sha,
                },
            ],
            "input_hash": "0" * 64,
        },
        "supersedes": None,
    }
    return seal(doc), paths
