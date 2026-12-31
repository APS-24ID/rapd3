/**
 * The `assess/1` summary, as the contract defines it
 * (`rapd3.contract.summaries.Assess1`): whether the crystal is a known structure.
 *
 * Written here, as `reduce1.ts` is, and read the same way: every part may be missing.
 */
export interface Candidate {
  source: 'pdb' | 'own';
  entry?: string | null;
  job_id?: string | null;
  /** the PDB entry an own model began as */
  origin?: string | null;
  protein?: string | null;
  space_group?: string | null;
  /** of the edge that differs most, a fraction */
  cell_difference?: number | null;
  /** of the intensities, 10 to 3 Å */
  correlation?: number | null;
  indexing?: string | null;
  problem?: string | null;
}

export interface KnownStructure1 {
  looked_in: 'own' | 'table' | 'search';
  table_date?: string | null;
  within?: number | null;
  /** best first */
  candidates?: Candidate[];
  chosen?: number | null;
  clear?: boolean | null;
  removed?: string[];
  waters_kept?: boolean | null;
}

export interface Assess1 {
  known_structure?: KnownStructure1 | null;
  negative?: { reason: string; message: string } | null;
}
