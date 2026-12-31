"""A PDB entry, or an earlier refined model, made ready to be placed in other data.

What was bound in someone else's crystal must not be shown in this one as if it were
here, so small molecules are taken out. What belongs to the protein stays: hemes and
the like, metals that hold a structure together, and sugars on the chain.
"""

import gemmi

COFACTORS = frozenset(
    [
        "HEM",
        "HEC",
        "HEA",
        "HEB",
        "HAS",
        "HDD",
        "SRM",
        "CLA",
        "CHL",
        "BCL",
        "BCB",
        "BPH",
        "BPB",
        "PHO",
        "SF4",
        "FES",
        "F3S",
        "FS4",
        "CUA",
        "RET",
        "LYR",
    ]
)
METALS = frozenset(["ZN", "MG", "CA", "MN", "MN3", "FE", "FE2", "CO", "NI", "CU", "CU1", "MO", "W"])
SUGARS = frozenset(["NAG", "NDG", "BMA", "MAN", "FUC", "FUL", "GAL", "BGC", "GLC", "SIA", "XYP"])
SAME_MOLECULE = 90.0  # percent of the shorter sequence
KEPT = COFACTORS | METALS | SUGARS


def protein(path) -> str | None:
    """What an entry calls its largest molecule: read from the file, as gemmi keeps no
    names."""
    try:
        block = gemmi.cif.read(str(path)).sole_block()
    except (RuntimeError, ValueError, OSError):
        return None
    rows = block.find("_entity.", ["type", "pdbx_description", "?formula_weight"])
    best = None
    for row in rows:
        if gemmi.cif.as_string(row[0]) != "polymer":
            continue
        weight = gemmi.cif.as_number(row[2]) if row.has(2) else 0.0
        weight = weight if weight == weight else 0.0
        if best is None or weight > best[0]:
            best = (weight, " ".join(gemmi.cif.as_string(row[1]).split()))
    return (best[1] or None) if best else None


def molecules(path) -> str | None:
    """The entry's molecules by their sequence accessions, to tell entries of one protein
    from another's where nobody has grouped them."""
    try:
        block = gemmi.cif.read(str(path)).sole_block()
    except (RuntimeError, ValueError, OSError):
        return None
    found = {gemmi.cif.as_string(row[0]) for row in block.find(["_struct_ref.pdbx_db_accession"])}
    return "+".join(sorted(f for f in found if f)) or None


def read(path) -> gemmi.Structure:
    """The structure, its first model only, whole where the entry gives it in part."""
    st = gemmi.read_structure(str(path))
    st.setup_entities()
    while len(st) > 1:
        del st[-1]
    st.setup_cell_images()
    if len(st.ncs):
        st.expand_ncs(gemmi.HowToNameCopiedChain.Short)
    return st


def sequence(path) -> list[str]:
    """The residues of the longest polymer, by name."""
    chains = [[r.name for r in chain.get_polymer().first_conformer()] for chain in read(path)[0]]
    return max(chains, key=len, default=[])


def alike(a: list[str], b: list[str]) -> bool:
    """Whether two sequences are of one molecule, give or take a few residues."""
    if not a or not b:
        return False
    return gemmi.align_string_sequences(a, b, []).calculate_identity() >= SAME_MOLECULE


def bare(st: gemmi.Structure) -> gemmi.Structure:
    """Only its polymers' main conformation, to compare intensities with."""
    st = st.clone()
    st.remove_ligands_and_waters()
    st.remove_alternative_conformations()
    st.remove_hydrogens()
    st.remove_empty_chains()
    return st


def ready(st: gemmi.Structure, *, waters: bool) -> tuple[gemmi.Structure, list[str]]:
    """The model to place, and what was taken out of it besides waters, by the entry's own
    chain names."""
    st = st.clone()
    st.remove_hydrogens()
    removed = []
    for chain in st[0]:
        polymer = {(r.seqid.num, r.seqid.icode, r.name) for r in chain.get_polymer()}
        for i in reversed(range(len(chain))):
            r = chain[i]
            if (r.seqid.num, r.seqid.icode, r.name) in polymer or r.name in KEPT:
                continue
            if r.is_water():
                if not waters:
                    del chain[i]
                continue
            removed.append(f"{chain.name} {r.seqid} {r.name}")
            del chain[i]
    st.remove_empty_chains()
    st.shorten_chain_names()  # programs that write PDB files have no room for AAA
    return st, removed[::-1]
