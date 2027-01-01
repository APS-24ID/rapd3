"""A stand-in for DIMPLE: writes what DIMPLE writes, small, made with gemmi.

`dimple [options] data.mtz model output_dir` makes output_dir with dimple.log in
DIMPLE's own format (its sections and keys as DIMPLE 2.7 writes them), the
final REFMAC log, the find-blobs log, final.mmcif (a few residues in a 30 Å P1
cell) and final.mtz (map coefficients FWT/PHWT, DELFWT/PHDELWT with a peak at
the first blob). Environment: FAKE_DIMPLE_FAIL=<message> stops with DIMPLE's
"Error: <message>." and status 1; FAKE_DIMPLE_MR=1 places the model by phaser;
FAKE_DIMPLE_VERSION sets the version; FAKE_DIMPLE_NEED_CCP4=1 fails unless
$CCP4 is set, as the real launcher does.
"""

import math
import os
import sys
from pathlib import Path

BLOB = (12.0, 15.0, 14.0)
CELL = (30.0, 30.0, 30.0, 90.0, 90.0, 90.0)


def write_model(path: Path) -> None:
    import gemmi

    st = gemmi.Structure()
    st.cell = gemmi.UnitCell(*CELL)
    st.spacegroup_hm = "P 1"
    model = gemmi.Model("1")
    chain = gemmi.Chain("A")
    for i, (name, x) in enumerate((("GLY", 10.0), ("SER", 13.0), ("LYS", 16.0)), start=1):
        res = gemmi.Residue()
        res.name, res.seqid = name, gemmi.SeqId(str(i))
        for atom_name, element, dz in (("N", "N", 0.0), ("CA", "C", 1.2), ("C", "C", 2.4)):
            atom = gemmi.Atom()
            atom.name, atom.element = atom_name, gemmi.Element(element)
            atom.pos = gemmi.Position(x, 12.0, 12.0 + dz)
            atom.occ, atom.b_iso = 1.0, 20.0
            res.add_atom(atom)
        chain.add_residue(res)
    water = gemmi.Residue()
    water.name, water.seqid, water.het_flag = "HOH", gemmi.SeqId("101"), "H"
    o = gemmi.Atom()
    o.name, o.element, o.pos, o.occ, o.b_iso = "O", gemmi.Element("O"), gemmi.Position(*BLOB), 1, 30
    water.add_atom(o)
    chain.add_residue(water)
    model.add_chain(chain)
    st.add_model(model)
    st.setup_entities()
    st.make_mmcif_document().write_file(str(path))


def write_map(path: Path) -> None:
    """Coefficients for a map that is a single Gaussian peak at BLOB, plus noise."""
    import gemmi
    import numpy as np

    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = gemmi.find_spacegroup_by_name("P 1")
    mtz.set_cell_for_all(gemmi.UnitCell(*CELL))
    mtz.add_dataset("fake")
    for label, kind in (("FWT", "F"), ("PHWT", "P"), ("DELFWT", "F"), ("PHDELWT", "P")):
        mtz.add_column(label, kind)
    rows = []
    frac = [BLOB[i] / CELL[i] for i in range(3)]
    rng = np.random.default_rng(1)
    for h in range(-6, 7):
        for k in range(-6, 7):
            for l in range(0, 7):  # noqa: E741
                if (h, k, l) == (0, 0, 0) or (l == 0 and (k < 0 or (k == 0 and h < 0))):
                    continue
                s2 = (h * h + k * k + l * l) / 900.0
                amp = 100 * math.exp(-2 * s2 * 10)
                phase = -360.0 * (h * frac[0] + k * frac[1] + l * frac[2])
                rows.append([h, k, l, amp + rng.random(), phase % 360, amp, phase % 360])
    mtz.set_data(np.array(rows, dtype=np.float32))
    mtz.write_to_file(str(path))


def log(mr: bool) -> str:
    sections = [
        "# workflow log (compatible with Python configparser)",
        "",
        "[workflow]",
        "host: example",
        "version: 2.7",
        "",
        "[rwcontents]",
        "info: 1 x 1kDa in 27nm3, 50% solvent",
        "",
        "[pointless]",
        "resol: 1.5",
        "output_cell: (30.0, 30.0, 30.0, 90.0, 90.0, 90.0)",
        "",
        "[refmac5 rigid]",
        "ncyc: 10",
        "overall_r: 0.45" if mr else "overall_r: 0.25",
        "ini_overall_r: 0.5" if mr else "ini_overall_r: 0.3",
        "",
    ]
    if mr:
        sections += ["[phaser]", "info: 1 solution", "", "[refmac5 rigid]", "ncyc: 10", ""]
    sections += [
        "[refmacat jelly]",
        "stdout: 04-refmacat_jelly.log",
        "ncyc: 4",
        "overall_r: 0.25",
        "ini_overall_r: 0.31",
        "free_r: 0.28",
        "iter_overall_r: [0.31, 0.27, 0.25]",
        "iter_free_r: [0.33, 0.3, 0.28]",
        "ini_free_r: 0.33",
        "rmsBOND: [0.02, 0.015]",
        "rmsANGL: [2.5, 2.0]",
        "",
        "[refmacat restr]",
        "stdout: 05-refmacat_restr.log",
        "ncyc: 8",
        "overall_r: 0.2",
        "ini_overall_r: 0.24",
        "free_r: 0.23",
        "iter_overall_r: [0.24, 0.21, 0.2]",
        "iter_free_r: [0.27, 0.24, 0.23]",
        "ini_free_r: 0.27",
        "rmsBOND: [0.015, 0.012]",
        "rmsANGL: [2.0, 1.8]",
        "",
        "[find-blobs]",
        "stdout: 06-find-blobs.log",
        "info: Blob scores: 50 20",
        f"blobs: [[{BLOB[0]}, {BLOB[1]}, {BLOB[2]}], [5.0, 5.0, 5.0]]",
        "scores: [50.0, 20.0]",
        "",
    ]
    return "\n".join(sections)


def main(argv: list[str]) -> int:
    version = os.environ.get("FAKE_DIMPLE_VERSION", "2.7")
    if "--version" in argv:
        print(f"dimple {version}")
        return 0
    if os.environ.get("FAKE_DIMPLE_NEED_CCP4") and not os.environ.get("CCP4"):
        print("dimple: exec: /bin/ccp4-python: No such file or directory", file=sys.stderr)
        return 127
    positional = [a for a in argv if not a.startswith("-")]
    out = Path(positional[-1])
    out.mkdir(parents=True, exist_ok=True)
    print(f"     ### Dimple v{version}. ###")
    if message := os.environ.get("FAKE_DIMPLE_FAIL"):
        (out / "dimple.log").write_text("[workflow]\nversion: 2.7\n")
        print(f"\nError: {message}.", file=sys.stderr)
        return 1
    mr = bool(os.environ.get("FAKE_DIMPLE_MR"))
    (out / "dimple.log").write_text(log(mr))
    (out / "04-refmacat_jelly.log").write_text("Refmac version: 5.8.0431\n")
    (out / "05-refmacat_restr.log").write_text("Refmac version: 5.8.0431\n")
    (out / "06-find-blobs.log").write_text(
        "Searching for clusters in density map, using grid: Nuvw = ( 60, 60, 60)\n"
        "#0    100 grid points, score 50      (  12.00,  15.00,  14.00)\n"
        "#1     40 grid points, score 20      (   5.00,   5.00,   5.00)\n"
    )
    write_model(out / "final.mmcif")
    write_map(out / "final.mtz")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
