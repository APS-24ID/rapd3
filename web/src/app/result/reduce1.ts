/**
 * The `reduce/1` summary, as the contract defines it (`rapd3.contract.summaries.Reduce1`
 * and its parts in `rapd3.contract.parts`; rapd3-result-summary.md, section 3).
 *
 * The hub sends a result's summary as a plain object, its shape named by
 * `summary_version`, so these types are written here rather than generated. A
 * figure a program did not report is `null`; every part is optional, because a
 * negative result is filled only as far as its job got, and a document may leave
 * out a field the contract fills by default (a list, or an unreported figure), so
 * every reader takes a missing field as empty. Units: lengths in Å,
 * angles in degrees, completeness in percent, R values and CCs as fractions.
 */

export interface Shell {
  d_res_low: number;
  d_res_high: number;
  number_obs?: number | null;
  number_unique?: number | null;
  percent_possible?: number | null;
  /** within an anisotropic cut's surface, for data with one */
  percent_possible_ellipsoidal?: number | null;
  multiplicity?: number | null;
  mean_i_over_sigma?: number | null;
  r_merge?: number | null;
  r_meas?: number | null;
  r_pim?: number | null;
  cc_half?: number | null;
  anom_percent_possible?: number | null;
  anom_multiplicity?: number | null;
  cc_anom?: number | null;
  anom_slope?: number | null;
}

export interface Statistics {
  overall: Shell;
  inner: Shell;
  outer: Shell;
  /** low to high resolution */
  shells?: Shell[];
  /** ISa: the I/σ(I) the error model allows strong reflections; absent in older results */
  isa?: number | null;
}

export interface Rule {
  kind: 'cc_half' | 'i_over_sigma' | 'detector_edge' | 'requested' | 'program_default' | string;
  threshold?: number | null;
  program?: string | null;
}

export interface Estimate {
  criterion: string;
  threshold?: number | null;
  d?: number | null;
}

export interface Resolution {
  d_high: number;
  rule: Rule;
  estimates?: Estimate[];
  anisotropic?: { direction: [number, number, number]; d: number }[] | null;
}

export interface Value {
  value: number;
  su?: number | null;
}

export interface Cell {
  a: Value;
  b: Value;
  c: Value;
  alpha: Value;
  beta: Value;
  gamma: Value;
}

export interface SpaceGroup {
  number: number;
  symbol: string;
}

export interface CellSymmetry {
  cell: Cell;
  space_group: SpaceGroup;
  reindex?: string | null;
  laue_group?: string | null;
  laue_confidence?: number | null;
  ambiguous_screw_axes?: string[];
  alternatives?: { space_group: SpaceGroup; score: number | null }[];
  pseudo_symmetry?: string | null;
}

export interface Refined {
  refined: number;
  header?: number | null;
}

export interface RefinedXY {
  refined: [number, number];
  header?: [number, number] | null;
}

export interface Processing {
  images_used?: { first: number; last: number; count: number | null } | null;
  images_rejected?: { first: number; last: number; reason: string | null }[];
  fraction_indexed?: number | null;
  mosaicity?: { value: number; unit: string; definition: string } | null;
  geometry?: { distance?: Refined | null; beam_centre?: RefinedXY | null; wavelength?: Refined | null } | null;
  wilson_b?: number | null;
  /** seconds for each step */
  timing?: Record<string, number>;
}

export interface Negative {
  reason: string;
  message: string;
}

/** The same measurements treated a second way, as STARANISO's cut beside an isotropic one. */
export interface Treatment {
  program: string;
  version?: string | null;
  statistics: Statistics;
  resolution: Resolution;
}

export interface Reduce1 {
  negative?: Negative | null;
  extras?: Record<string, unknown>;
  statistics?: Statistics | null;
  resolution?: Resolution | null;
  cell_symmetry?: CellSymmetry | null;
  processing?: Processing | null;
  anisotropic?: Treatment | null;
}

/** The negative reasons `reduce/1` knows, in words; another is shown as "other". */
export const NEGATIVE_REASONS: Record<string, string> = {
  no_diffraction: 'No diffraction',
  too_few_spots: 'Too few spots',
  could_not_index: 'Could not index',
  could_not_integrate: 'Could not integrate',
  too_few_reflections: 'Too few reflections',
  scaling_failed: 'Scaling failed',
  no_signal: 'No measurable signal',
  merge_failed: 'Merging failed',
};
