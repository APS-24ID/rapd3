/**
 * What a card says of a finished result (the dataset page): its headline, a few key
 * figures, and a line or two worth reading before opening it. All of it is from the
 * summary, so any pipeline that answers a question gets the same card.
 */
import type { ProcessingJob } from '../api/client';
import { integrations } from '../compare/compare';
import { count, fixed } from '../format';
import type { Assess1 } from '../result/assess1';
import { candidateName, chosenOf, lookedIn } from '../result/assess-view';
import { type Characterise1, latticeName } from '../result/characterise1';
import type { FitLigand1 } from '../result/fit-ligand1';
import { PICTURES } from '../result/fit-pictures';
import type { Figure } from '../result/plot';
import type { Reduce1 } from '../result/reduce1';
import { smallCurve } from '../result/reduce-view';
import { remarks } from '../result/remarks';
import { cellLine, nearestResidue, percent, spaceGroup } from '../result/words';

export interface Card {
  headline: string;
  /** Beside the headline, and as large. */
  beside: string;
  line: string;
  figures: { value: string; label: string }[];
  curve: Figure | null;
  table: { title: string; heads: string[]; /** columns of figures, from the left */ numbers: number; rows: string[][] } | null;
  says: string[];
}

/** The most lines under a card's figures. */
const LINES = 2;
const SITES = 3;

/** `to` is where the curves of cards beside each other end, in Å. Null for a summary this site does not know. */
export function cardOf(version: string, summary: Record<string, unknown>, to: number | null = null): Card | null {
  switch (version) {
    case 'reduce/1':
      return ofReduction(summary as Reduce1, to);
    case 'fit-ligand/1':
      return ofFit(summary as unknown as FitLigand1);
    case 'characterise/1':
      return ofSnapshot(summary as Characterise1);
    case 'assess/1':
      return ofAssessment(summary as unknown as Assess1);
    default:
      return null;
  }
}

function ofReduction(s: Reduce1, to: number | null): Card {
  const cs = s.cell_symmetry;
  const o = s.statistics?.overall;
  const u = s.statistics?.outer;
  const figures: Card['figures'] = [];
  const outer = (text: string) => (text && text !== '–' ? `, outer ${text}` : '');
  if (o?.mean_i_over_sigma != null) {
    figures.push({ value: fixed(o.mean_i_over_sigma, 1), label: `I/σ(I)${outer(fixed(u?.mean_i_over_sigma, 1))}` });
  }
  if (u?.cc_half != null) figures.push({ value: fixed(u.cc_half, 2), label: 'CC½, outer shell' });
  if (o?.percent_possible != null) {
    figures.push({ value: percent(o.percent_possible), label: `complete${outer(percent(u?.percent_possible))}` });
  }
  if (o?.r_pim != null) {
    figures.push({ value: fixed(o.r_pim, 3), label: `Rpim${o.multiplicity != null ? `, ×${fixed(o.multiplicity, 0)}` : ''}` });
  }

  // the outer shell's completeness is already among the figures
  const says = remarks('reduce/1', s as Record<string, unknown>)
    .filter((r) => r.about !== 'outer shell')
    .map((r) => r.text);
  if (!says.length && cs?.laue_group) {
    const sure = cs.laue_confidence != null ? `, confidence ${fixed(cs.laue_confidence, 2)}` : '';
    says.push(`Laue group ${cs.laue_group}${sure}.`);
  }
  const indexed = s.processing?.fraction_indexed;
  if (!says.length && indexed != null) says.push(`${percent(100 * indexed)} of spots indexed.`);

  return {
    headline: cs ? spaceGroup(cs.space_group.symbol) : '',
    beside: s.resolution ? `${fixed(s.resolution.d_high, 2)} Å` : '',
    line: cs ? cellLine(cs.cell) : '',
    figures,
    curve: smallCurve(s.statistics?.shells ?? [], to),
    table: null,
    says: says.slice(0, LINES),
  };
}

const TRUST: Record<string, string> = {
  ok: 'sherd trusts this model.',
  suspect: 'sherd does not trust this model.',
  bad_rfree: 'sherd does not trust this model: R-free is too high.',
};

function ofFit(s: FitLigand1): Card {
  const r = s.refinement;
  const m = s.model;
  const blobs = s.blobs ?? [];
  const figures: Card['figures'] = [];
  if (r?.d_high != null) figures.push({ value: `${fixed(r.d_high, 2)} Å`, label: 'resolution' });
  if (r?.cycles != null) figures.push({ value: String(r.cycles), label: 'cycles' });
  if (r?.rmsd_bonds != null) figures.push({ value: `${fixed(r.rmsd_bonds, 3)} Å`, label: 'RMSD bonds' });
  if (r?.rmsd_angles != null) figures.push({ value: `${fixed(r.rmsd_angles, 2)}°`, label: 'RMSD angles' });

  const more = blobs.length - SITES;
  const extras = (s as { extras?: Record<string, unknown> }).extras;
  const status = extras?.['sherd.status'];
  // what sherd takes each blob for, in the blobs' own order
  const looks = Array.isArray(extras?.['sherd.looks_like']) ? (extras['sherd.looks_like'] as unknown[]) : [];
  const first = [
    blobs.length ? '' : 'No unmodelled density above the threshold.',
    more > 0 ? `${more} more site${more > 1 ? 's' : ''}.` : '',
    TRUST[String(status)] ?? (blobs.length ? 'No verdict on binding: judge from the density.' : ''),
  ]
    .filter(Boolean)
    .join(' ');
  return {
    headline: r?.r_free.after != null ? `R-free ${fixed(r.r_free.after, 3)}` : '',
    beside: r?.r_work.after != null ? `R ${fixed(r.r_work.after, 3)}` : '',
    line: m ? `${m.file_name}, placed by ${m.placement === 'rigid_body' ? 'rigid body' : 'molecular replacement'}` : '',
    figures,
    curve: null,
    table: blobs.length
      ? {
          title: 'Unmodelled density',
          heads: ['Peak', 'Volume', 'Nearest'],
          numbers: 2,
          rows: blobs.slice(0, SITES).map((b, i) => [
            `${fixed(b.peak_sigma, 1)}σ`,
            `${fixed(b.volume, 0)} Å³`,
            [nearestResidue(b), looks[i]].filter((t) => typeof t === 'string' && t).join(': '),
          ]),
        }
      : null,
    says: [first, s.free_set?.kind === 'fresh' ? 'R-free is on a free set not matched to the model.' : ''].filter(Boolean),
  };
}

function ofSnapshot(s: Characterise1): Card {
  const l = s.lattice?.lattice;
  const all = s.images ?? [];
  const spots = all.reduce((sum, i) => sum + i.spots, 0);
  const indexed = all.reduce((sum, i) => sum + (i.indexed ?? 0), 0);
  const plan = s.strategy?.native;
  const says = remarks('characterise/1', s as Record<string, unknown>).map((r) => r.text);
  if (plan) {
    const reach = plan.d_cc_half != null ? `, to about ${fixed(plan.d_cc_half, 2)} Å` : '';
    says.push(`Plan: ${count(plan.images)} images of ${plan.oscillation}°, from ${fixed(plan.start, 0)}° for ${fixed(plan.range, 0)}°${reach}.`);
    if (s.strategy!.assumed_limits?.length) says.push('Not to collect by yet: some of the beamline’s limits are guesses.');
  }
  return {
    headline: l ? latticeName(l.lattice) : '',
    beside: s.resolution_estimate ? `about ${fixed(s.resolution_estimate.d, 1)} Å` : '',
    line: l ? cellLine(l.cell) : '',
    figures: [
      { value: String(all.length), label: all.length === 1 ? 'image' : 'images' },
      { value: count(spots), label: 'spots' },
      ...(spots ? [{ value: percent((100 * indexed) / spots), label: 'of spots indexed' }] : []),
    ],
    curve: null,
    table: all.length
      ? {
          title: 'Images',
          heads: ['Angle', 'Spots', 'Indexed'],
          numbers: 3,
          rows: all.map((i) => [
            `${Number((((i.omega % 360) + 360) % 360).toFixed(1))}°`,
            count(i.spots),
            i.indexed != null && i.spots ? percent((100 * i.indexed) / i.spots) : '–',
          ]),
        }
      : null,
    says: says.slice(0, LINES),
  };
}

const upperFirst = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

/** The fit that follows says whether it is right, so until then it is only what was compared. */
function ofAssessment(s: Assess1): Card {
  const k = s.known_structure;
  const c = chosenOf(k);
  const all = k?.candidates ?? [];
  const compared = all.filter((a) => a.correlation != null).length;
  return {
    headline: c ? upperFirst(c.protein ?? candidateName(c)) : '',
    beside: c?.protein ? candidateName(c) : '',
    line: k ? `From ${lookedIn(k)}` : '',
    figures: [
      ...(c?.correlation != null ? [{ value: fixed(c.correlation, 2), label: 'correlation of the intensities' }] : []),
      ...(k ? [{ value: String(compared), label: compared === 1 ? 'structure compared' : 'structures compared' }] : []),
    ],
    curve: null,
    table: all.length
      ? {
          title: 'Best matches',
          heads: ['Correlation', 'Structure', 'Protein'],
          numbers: 1,
          rows: all.slice(0, SITES).map((a) => [fixed(a.correlation, 2), candidateName(a), a.protein ?? '']),
        }
      : null,
    says: c && !k!.clear ? ['Not a clear match: judge it by the R-free of the fit made with its model.'] : [],
  };
}

/**
 * The jobs that get a card, in the order people want them: a snapshot, the standard
 * reduction, the search for a known structure, the fits, then the comparisons in the comparison page's order. A job that
 * draws pictures of a fit has none of its own: the fit's card leads to them.
 */
export function carded(jobs: ProcessingJob[]): ProcessingJob[] {
  const compared = integrations(jobs).map((j) => j.pipeline);
  const rank = (j: ProcessingJob) => {
    if (j.question === 'characterise') return 0;
    if (j.question === 'reduce') return j.standard ? 1 : 10 + compared.indexOf(j.pipeline);
    if (j.question === 'assess') return 2;
    return j.question === 'fit-ligand' ? 3 : 100;
  };
  return jobs.filter((j) => j.question !== PICTURES).sort((a, b) => rank(a) - rank(b));
}

/** Where the cards' curves end: at the best resolution any reduction reached. */
export function curvesEnd(jobs: ProcessingJob[]): number | null {
  const reached = jobs.map((j) => (j.question === 'reduce' ? j.result?.d_high : null)).filter((d): d is number => d != null);
  return reached.length ? Math.min(...reached) : null;
}
