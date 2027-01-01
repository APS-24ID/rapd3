"""find-structure on made crystals: a crystal is known by its intensities, however it is
indexed, and another molecule in the same cell is not taken for it."""

import gzip
import hashlib
import random

import gemmi
import numpy as np
import pytest

from rapd3.runner.job import run_job
from rapd3_pipelines.find_structure import FindStructure, intensities, model

RESIDUES = ("ALA", "SER", "GLU", "LEU", "LYS", "TRP", "GLY", "ASP")


def _crystal(seed, cell=(40, 52, 61, 90, 90, 90), space_group="P 21 21 21", n=60, extras=True):
    """A chain of residues at random places, with a ligand, a zinc and waters."""
    rng = random.Random(seed)
    st = gemmi.Structure()
    st.name = f"X{seed}"
    st.cell = gemmi.UnitCell(*cell)
    st.spacegroup_hm = space_group
    st.add_model(gemmi.Model(1))
    chain = gemmi.Chain("A")

    def add(name, number, atoms, het="A"):
        residue = gemmi.Residue()
        residue.name, residue.seqid, residue.het_flag = name, gemmi.SeqId(str(number)), het
        at = gemmi.Fractional(rng.random(), rng.random(), rng.random())
        centre = st.cell.orthogonalize(at)
        for atom_name, element in atoms:
            atom = gemmi.Atom()
            atom.name, atom.element, atom.b_iso = atom_name, gemmi.Element(element), 20
            off = [rng.uniform(-1.5, 1.5) for _ in range(3)]
            atom.pos = centre + gemmi.Position(*off)
            residue.add_atom(atom)
        chain.add_residue(residue)

    main = [("N", "N"), ("CA", "C"), ("C", "C"), ("O", "O"), ("CB", "C")]
    for i in range(1, n + 1):
        add(rng.choice(RESIDUES), i, main)
    if extras:
        add("TLA", 301, [("C1", "C"), ("O1", "O")], "H")
        add("ZN", 302, [("ZN", "Zn")], "H")
        for i in range(401, 406):
            add("HOH", i, [("O", "O")], "H")
    st[0].add_chain(chain)
    st.setup_entities()
    return st


def _write(st, path, protein="A PROTEIN", accession=None):
    doc = st.make_mmcif_document()
    block = doc.sole_block()
    entity = block.find("_entity.", ["id", "type"])
    ids = [(row.str(0), row.str(1)) for row in entity]
    entity.erase()
    loop = block.init_loop("_entity.", ["id", "type", "pdbx_description", "formula_weight"])
    for i, kind in ids:
        loop.add_row([i, kind, gemmi.cif.quote(protein), "9000"])
    if accession:
        block.set_pair("_struct_ref.pdbx_db_accession", accession)
    path.write_bytes(gzip.compress(doc.as_string().encode()))
    return path


def _data(st, path, op="h,k,l", noise=0.05):
    """The crystal's merged intensities, as another could have indexed them."""
    rng = np.random.default_rng(1)
    grid = intensities.calculated(st, 2.8)
    space_group = st.find_spacegroup()
    hkl = gemmi.make_miller_array(st.cell, space_group, 2.9, 30)
    values = grid[tuple((hkl % np.array(grid.shape)).T)].astype(float)
    values *= 1 + noise * rng.standard_normal(len(values))
    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = space_group
    mtz.set_cell_for_all(st.cell)
    mtz.add_dataset("d")
    mtz.add_column("IMEAN", "J")
    mtz.set_data(np.column_stack([hkl, values]).astype(np.float32))
    if op != "h,k,l":
        mtz.reindex(gemmi.Op(op))
        mtz.ensure_asu()
    mtz.write_to_file(str(path))
    return path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(tmp_path, data, models, **settings):
    merged = {"as": "merged", "kind": "result", "job_id": "6b1f80000000000000000001"}
    merged |= {"role": "merged", "record_hash": "ab" * 32, "sha256": _sha(data), "path": str(data)}
    inputs, given = [merged], []
    for n, (entry, path, group) in enumerate(models, 1):
        file = {"kind": "project_file", "project_id": "7" * 24, "name": path.name}
        inputs.append({"as": f"candidate.{n}", **file, "sha256": _sha(path), "path": str(path)})
        given.append({"entry": entry} | ({"group": group} if group else {}))
    job = {
        "job_id": "6b1f80000000000000000003",
        "requester": {"kind": "person", "id": "x"},
        "settings": {"candidates": given} | settings,
        "inputs": inputs,
    }
    return run_job(FindStructure, job, tmp_path / "work")


@pytest.fixture
def crystal(tmp_path):
    st = _crystal(1)
    return st, _write(st, tmp_path / "1aaa.cif.gz")


def test_the_crystal_is_told_from_others_of_its_cell(tmp_path, crystal):
    st, right = crystal
    others = [(f"{n}BBB", _write(_crystal(n), tmp_path / f"{n}bbb.cif.gz"), str(n)) for n in (2, 3)]
    models = [*others, ("1AAA", right, "1")]
    done = _run(tmp_path, _data(st, tmp_path / "d.mtz"), models, missing=["4CCC"])
    assert done.outcome == "succeeded", done.problems
    known = done.document["summary"]["known_structure"]
    best, *rest = known["candidates"]
    assert (best["entry"], best["protein"], best["indexing"]) == ("1AAA", "A PROTEIN", "h,k,l")
    assert best["correlation"] > 0.8 > 0.2 > rest[0]["correlation"]
    assert rest[-1] == {"source": "pdb", "entry": "4CCC", "problem": "could not be fetched"}
    assert known["chosen"] == 0 and known["clear"] is True
    # What was bound in the entry's crystal is not carried into this one's
    assert known["removed"] == ["A 301 TLA"]
    (file,) = [f for f in done.document["files"] if f["role"] == "model"]
    names = [r.name for r in gemmi.read_structure(str(tmp_path / "work" / file["name"]))[0]["A"]]
    assert "TLA" not in names and "ZN" in names and names.count("HOH") == 5


def test_the_waters_can_be_left_out(tmp_path, crystal):
    st, right = crystal
    data = _data(st, tmp_path / "d.mtz")
    done = _run(tmp_path, data, [("1AAA", right, None)], keep_waters=False)
    (file,) = [f for f in done.document["files"] if f["role"] == "model"]
    names = [r.name for r in gemmi.read_structure(str(tmp_path / "work" / file["name"]))[0]["A"]]
    assert "HOH" not in names and "ZN" in names


def test_a_chain_s_name_is_short_enough_for_a_pdb_file():
    st = _crystal(1)
    st[0]["A"].name = "AAA"
    made, removed = model.ready(st, waters=True)
    assert [c.name for c in made[0]] == ["A"] and removed == ["AAA 301 TLA"]


def test_no_known_structure_is_a_negative_result(tmp_path, crystal):
    st, _ = crystal
    data = _data(st, tmp_path / "d.mtz")
    done = _run(tmp_path, data, [("2BBB", _write(_crystal(2), tmp_path / "2.cif.gz"), None)])
    assert done.outcome == "negative", done.problems
    summary = done.document["summary"]
    assert summary["negative"]["reason"] == "no_known_structure"
    assert summary["known_structure"]["candidates"][0]["correlation"] < 0.1
    none = _run(tmp_path / "b", data, [])
    assert none.document["summary"]["negative"]["reason"] == "no_known_structure"


def test_a_file_that_cannot_be_read_stops_nothing(tmp_path, crystal):
    st, right = crystal
    bad = tmp_path / "bad.cif.gz"
    bad.write_bytes(gzip.compress(b"data_x\nloop_\n"))
    data = _data(st, tmp_path / "d.mtz")
    done = _run(tmp_path, data, [("9ZZZ", bad, None), ("1AAA", right, None)])
    assert done.outcome == "succeeded", done.problems
    last = done.document["summary"]["known_structure"]["candidates"][-1]
    assert last["entry"] == "9ZZZ" and last["problem"]


def test_a_crystal_indexed_the_other_way_is_recognised(tmp_path):
    # P 41: the lattice has a twofold along a that the crystal has not
    st = _crystal(5, cell=(50, 50, 70, 90, 90, 90), space_group="P 41")
    for op in ("h,k,l", "k,h,-l"):
        data = intensities.read_data(_data(st, tmp_path / "d.mtz", op=op))
        assert len(intensities.indexings(data, st.cell, st.find_spacegroup())) == 2
        cc, said = intensities.compare(data, model.bare(st))
        assert cc > 0.8
        assert (said == "h,k,l") == (op == "h,k,l")


def test_a_cell_set_otherwise_is_laid_on_the_data(tmp_path):
    st = _crystal(6)
    data = intensities.read_data(_data(st, tmp_path / "d.mtz", op="l,h,k"))
    assert data.cell.a == pytest.approx(61)
    cc, said = intensities.compare(data, model.bare(st))
    assert cc > 0.8 and said != "h,k,l"
    far = gemmi.UnitCell(40, 52, 80, 90, 90, 90)
    assert intensities.indexings(data, far, st.find_spacegroup()) == []


def test_entries_of_one_protein_in_two_groups_are_no_rivals(tmp_path, crystal):
    st, right = crystal
    twin = _write(st, tmp_path / "1aab.cif.gz")
    data = _data(st, tmp_path / "d.mtz")
    done = _run(tmp_path, data, [("1AAA", right, "1"), ("1AAB", twin, "2")])
    assert done.document["summary"]["known_structure"]["clear"] is True
    assert model.molecules(_write(st, tmp_path / "a.cif.gz", accession="P1")) == "P1"
