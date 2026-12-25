"""Stand-ins for the DIALS programs a snapshot's strategy runs, and for rapd3-strategy.

FAKE_DIALS_INDEXED (JSON) is the fraction of each wedge's spots `dials.index` gives an
index, by the experiments it writes (0.95 for any other; null makes it stop, as DIALS
does when it finds no lattice); FAKE_DIALS_CELL the cell of what it finds, by the same
name; FAKE_DIALS_STOP a step that stops with an error; FAKE_STRATEGY_FAIL what
rapd3-strategy says as it stops.
"""

import json
import os
import sys
from pathlib import Path

CELL = [57.70, 57.66, 149.80]


def _env(name: str) -> dict:
    return json.loads(os.environ.get(name, "{}"))


def main(program: str, args: list[str]) -> int:
    given = dict(a.split("=", 1) for a in args if "=" in a)
    if program != "dials.version" and args != ["--version"]:  # asked outside the job's folder
        with open("calls.txt", "a") as f:
            f.write(" ".join([program, *args]) + "\n")
    if program == "rapd3-strategy":
        return strategy(args)
    step = program.removeprefix("dials.")
    if step == os.environ.get("FAKE_DIALS_STOP"):
        print(f"Sorry: {step} went wrong")
        return 1
    if step == "version":
        print("DIALS 3.21.0")
    elif step == "import":
        first, last = map(int, given["image_range"].split(","))
        start, width = map(float, given["geometry.scan.oscillation"].split(","))
        images = range(last - first + 1)
        doc = {
            "experiment": [{"identifier": "x", "imageset": 0, "scan": 0}],
            "imageset": [{"template": args[0], "single_file_indices": [0]}],
            "scan": [
                {
                    "image_range": [first, last],
                    "properties": {
                        "epochs": [0.0 for _ in images],
                        "exposure_time": [0.05 for _ in images],
                        "oscillation": [start + i * width for i in images],
                    },
                }
            ],
            "beam": [{"direction": [0.0, 0.0, 1.0], "wavelength": 1.0}],
            "detector": [
                {
                    "panels": [
                        {
                            "fast_axis": [1.0, 0.0, 0.0],
                            "slow_axis": [0.0, -1.0, 0.0],
                            "origin": [-150.0, 160.0, -200.0],
                        }
                    ]
                }
            ],
        }
        Path(given["output.experiments"]).write_text(json.dumps(doc))
    elif step == "find_spots":
        Path(given["output.reflections"]).touch()
    elif step == "index":
        out = given["output.experiments"]
        fractions = _env("FAKE_DIALS_INDEXED").get(out, 0.95)
        if fractions is None:
            print("Sorry: No suitable lattice could be found.")
            return 1
        for i, wedge in enumerate(a for a in args if a.startswith("wedge")):
            f = fractions[i] if isinstance(fractions, list) else fractions
            assert Path(wedge).is_file()
            indexed = round(100 * f)
            print(f"|          {i} |        {indexed:4d} |      {100 - indexed:4d} |  1 |")
        a, b, c = _env("FAKE_DIALS_CELL").get(out, CELL)
        crystal = {"real_space_a": [a, 0, 0], "real_space_b": [0, b, 0], "real_space_c": [0, 0, c]}
        Path(out).write_text(json.dumps({"crystal": [crystal]}))
        Path(given["output.reflections"]).touch()
    elif step == "refine_bravais_settings":
        found = {
            "9": {"bravais": "tP", "cb_op": "a,b,c", "recommended": True},
            "1": {"bravais": "aP", "cb_op": "a,b,c", "recommended": True},
        }
        Path("bravais_summary.json").write_text(json.dumps(found))
        Path("bravais_setting_9.expt").write_text("{}")
    elif step == "reindex":
        Path(given["output.reflections"]).touch()
    elif step == "refine":
        Path("refined.expt").write_text("{}")
        Path("refined.refl").touch()
    elif step == "integrate":
        Path("integrated.expt").write_text("{}")
        Path("integrated.refl").touch()
    return 0


def strategy(args: list[str]) -> int:
    if args == ["--version"]:
        print("0.0.1.dev0")
        return 0
    if said := os.environ.get("FAKE_STRATEGY_FAIL"):
        print(f"rapd3-strategy: {said}")
        return 1
    plan = {
        "start": 211.0,
        "range": 94.0,
        "oscillation": 0.1,
        "images": 940,
        "exposure": 0.02,
        "transmission": 0.0625,
        "time": 18.8,
        "distance": 173.04,
        "isigma_limit": 1.6,
        "cc_half_limit": None,
        "multiplicity": 3.52,
        "symmetry": "4",
        "completeness": 0.99663,
        "anomalous_pairs": 0.92695,
        "limited_by": ["multiplicity aim"],
        "notes": ["spots need 173 mm to stay apart"],
        "warnings": [],
    }
    found = {
        "schema": "rapd3-strategy/plan/1",
        "plans": {"native": plan, "anomalous": {**plan, "range": 360.0, "images": 3600}},
        "warnings": ["spots need 173 mm to stay apart", "no flux: no dose is computed"],
    }
    Path(args[args.index("--json") + 1]).write_text(json.dumps(found))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
