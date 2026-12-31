"""A stand-in for `sherd place`: writes what sherd writes, small, made with gemmi.

`sherd place data.mtz model output_dir [options]` writes report.json with sherd's own
keys (as sherd 0.0.1 writes them), report.html, a log, and the model and map of
fake_dimple.py. Environment: FAKE_SHERD_STATUS is ok, suspect or bad_rfree;
FAKE_SHERD_MR=1 places the model by phaser; FAKE_SHERD_FAIL stops it, as no_solution,
timeout (Phaser gave no answer), too_big or broken; FAKE_SHERD_CODE is the status it then
exits with.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fake_dimple import BLOB, write_map, write_model  # noqa: E402

NONE = "Phaser: Sorry - No solution with all components; see phaser.log"
SLOW = "Command '['phaser']' timed out after 600 seconds"
TOO_BIG = "model (66 kDa) does not fit the data's asymmetric unit"


def site(n: int, label: str, place: tuple, electrons: float) -> dict:
    return {
        "site": n,
        "label": label,
        "reason": "38 Å³",
        "z": 23.0,
        "polder_z": None if n == 2 else 23.9,
        "centroid": list(place),
        "peak": list(place),
        "site_volume": 37.7,
        "site_electrons": electrons,
        "anomalous": 1.3,
        "near": "A 36(SER)",
        "distance": 2.75,
    }


def main(argv: list[str]) -> int:
    out = Path(argv[3])
    out.mkdir(parents=True, exist_ok=True)
    report = {
        "status": "failed",
        "warnings": [],
        "notes": [],
        "data": {"resolution": 1.5, "quality": {"l_test": 0.514}},
        "model": {"removed": ["A 301 TLA"]},
        "mr": {},
        "refinement": {},
        "sites": [],
        "programs": {"sherd": "0.0.1", "servalcat": "0.4.142"},
    }
    (out / "final.log").write_text("servalcat's log\n")
    if fail := os.environ.get("FAKE_SHERD_FAIL"):
        error = {
            "no_solution": f"RuntimeError: no MR solution: whole: {NONE}; chains: {NONE}",
            "timeout": f"RuntimeError: no MR solution: whole: {NONE}; chains: {SLOW}",
            "too_big": f"RuntimeError: {TOO_BIG}",
            "broken": "ValueError: no polymer in the reference model",
        }[fail]
        if fail in ("no_solution", "timeout"):
            second = NONE if fail == "no_solution" else SLOW
            report["mr"] = {"tried": [{"error": NONE}, {"error": second}]}
        report["notes"] = [error]
        (out / "report.json").write_text(json.dumps(report))
        print(f"status   failed\nerror    {error}")
        return int(os.environ.get("FAKE_SHERD_CODE", "1"))
    report["status"] = status = os.environ.get("FAKE_SHERD_STATUS", "ok")
    report["refinement"] = {
        "final": {
            "r": 0.18,  # Servalcat's own, on the stronger reflections
            "rfree": 0.21,
            "r_f": 0.2,
            "rfree_f": 0.55 if status == "bad_rfree" else 0.23,
            "cycles": 10,
            "r_work": [0.25, 0.2, 0.18],
            "geometry": {
                "bonds": {"rmsd": 0.012},
                "angles": {"rmsd": float("nan")},
                "outliers": {"bonds": 0, "angles": 9, "torsions": 1},
                "worst": [{"kind": "angles", "z": 10.1, "atoms": ["A/LYS 163/N"]}],
            },
        },
        "twin": False,
        "chains": {"A": {"cc": 0.98, "b": 17.6, "residues": 207}},
    }
    if os.environ.get("FAKE_SHERD_MR"):
        report["mr"] = {"program": "phaser", "tfz": 20.0}
    if status == "suspect":
        report["warnings"] = ["chain A does not fit its density"]
    if status != "bad_rfree":
        # sherd's order: what may be a ligand first, though the second has more electrons
        report["sites"] = [
            site(1, "ligand", BLOB, 15.4),
            site(2, "protein", (5.0, 5.0, 5.0), 40.0),
        ]
    (out / "report.json").write_text(json.dumps(report))
    (out / "report.html").write_text("<!doctype html><html><body>sherd</body></html>")
    write_model(out / "final.mmcif")
    write_map(out / "final.mtz")
    print(f"status   {status}")
    return 0 if status == "ok" else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
