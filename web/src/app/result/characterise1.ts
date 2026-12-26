/**
 * The `characterise/1` summary, as the contract defines it
 * (`rapd3.contract.summaries.Characterise1`; ADR 0018).
 *
 * Written here, as `reduce1.ts` is, and read the same way: every part may be missing,
 * a missing figure is empty. Lengths in Å, angles in degrees.
 */
import type { Cell } from './reduce1';

export interface SnapshotImage {
  image: number;
  omega: number;
  width: number;
  spots: number;
  /** of its spots, those its wedge's lattice indexed; empty where its wedge was not indexed */
  indexed?: number | null;
}

export interface LatticeChoice {
  /** a Bravais lattice: aP, mP, mC, oP, oC, oI, oF, tP, tI, hP, hR, cP, cI, cF */
  lattice: string;
  cell: Cell;
  /** degrees the P1 cell is bent to fit it */
  distortion: number;
}

export interface Lattice {
  /** the refined cell in P1 */
  cell: Cell;
  lattice: LatticeChoice;
  /** highest symmetry first */
  alternatives?: LatticeChoice[];
  indexed_fraction: number;
  from_images: number[];
}

/** One collection a strategy proposes, and what it is predicted to give. */
export interface CollectionPlan {
  start: number;
  range: number;
  oscillation: number;
  images: number;
  /** seconds an image */
  exposure: number;
  /** percent */
  transmission: number;
  /** mm */
  distance: number;
  /** seconds in all */
  time: number;
  /** Å, where CC½ falls to 0.3 */
  d_cc_half?: number | null;
  /** Å, where ⟨I/σ⟩ falls to 2 */
  d_i_over_sigma?: number | null;
  completeness?: number | null;
  anom_completeness?: number | null;
  multiplicity?: number | null;
  limited_by?: string[];
  notes?: string[];
}

/** How to collect from the crystal, planned from the snapshot (ADR 0025). */
export interface Strategy {
  native: CollectionPlan;
  anomalous: CollectionPlan;
  /** the symmetry the range is planned for */
  point_group: string;
  lattice: string;
  from_images: number[];
  /** the beamline's limits that are guesses: not given by the site, or given as guesses */
  assumed_limits?: string[];
  notes?: string[];
}

export const LIMITS: Record<string, string> = {
  distance_limits: 'detector distance',
  min_exposure: 'shortest exposure',
  max_speed: 'goniometer speed',
  min_transmission: 'lowest transmission',
  min_oscillation: 'finest image width',
  max_time: 'longest collection',
};

export interface Characterise1 {
  images?: SnapshotImage[];
  lattice?: Lattice | null;
  resolution_estimate?: { d: number; method: string } | null;
  mosaicity?: number | null;
  /** signal: the collection's angles; master: the master file's, a pair read as 90° apart */
  angles_from?: 'signal' | 'master' | null;
  strategy?: Strategy | null;
  /** why there is none */
  strategy_missing?: string | null;
  negative?: { reason: string; message: string } | null;
  extras?: Record<string, unknown>;
}

export const CHARACTERISE_NEGATIVE: Record<string, string> = {
  no_diffraction: 'No diffraction',
  too_few_spots: 'Too few spots',
  could_not_index: 'Could not index',
};

const SYSTEMS: Record<string, string> = {
  a: 'triclinic',
  m: 'monoclinic',
  o: 'orthorhombic',
  t: 'tetragonal',
  h: 'hexagonal',
  c: 'cubic',
};
const CENTRING: Record<string, string> = {
  P: 'primitive',
  C: 'C-centred',
  I: 'body-centred',
  F: 'face-centred',
  R: 'rhombohedral',
};

/** "tP" in words: "tetragonal primitive"; hR is "rhombohedral". */
export function latticeWords(lattice: string): string {
  if (lattice === 'hR') return 'rhombohedral';
  const system = SYSTEMS[lattice[0]];
  const centring = CENTRING[lattice[1]];
  return system && centring ? `${system} ${centring}` : lattice;
}
