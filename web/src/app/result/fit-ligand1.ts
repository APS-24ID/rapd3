/**
 * The `fit-ligand/1` summary, as the contract defines it
 * (`rapd3.contract.summaries.FitLigand1`): DIMPLE's figures and density.
 *
 * Written here, as `reduce1.ts` is, and read the same way: every part may be missing,
 * a missing figure is empty.
 */
export interface BeforeAfter {
  before?: number | null;
  after?: number | null;
}

export interface FreeSet {
  /** reference: a project's free set, copied and extended; fresh: the reduction's own */
  kind: 'reference' | 'fresh';
  file_name?: string | null;
  copied?: number | null;
  extended?: number | null;
  indexing?: 'checked' | 'reindexed' | 'unchecked' | null;
  reindexed?: string | null;
}

export interface Blob {
  /** orthogonal Å */
  position: [number, number, number];
  peak_sigma: number;
  /** Å³ */
  volume: number;
  score: number;
  nearest?: { chain: string; number: string; name: string; distance: number }[];
}

export interface FitLigand1 {
  model?: {
    file_name: string;
    placement: 'rigid_body' | 'molecular_replacement';
    program: string;
  } | null;
  refinement?: {
    r_work: BeforeAfter;
    r_free: BeforeAfter;
    rmsd_bonds?: number | null;
    rmsd_angles?: number | null;
    d_high?: number | null;
    cycles?: number | null;
    program: string;
    version?: string | null;
  } | null;
  free_set?: FreeSet | null;
  /** largest score first */
  blobs?: Blob[];
  negative?: { reason: string; message: string } | null;
}

export const FIT_NEGATIVE: Record<string, string> = {
  no_model: 'No model',
  cell_mismatch: 'The cell does not match the model’s',
  model_did_not_fit: 'The model did not fit',
};
