/**
 * What is worth noticing in a result, by fixed rules from its summary alone, so that
 * results of any pipeline are remarked on alike. A pipeline adds its own remarks in a
 * `text` block titled "Worth noticing", a line each.
 */
import { fixed } from '../format';
import type { Block } from './blocks';
import type { Characterise1 } from './characterise1';
import type { FitLigand1 } from './fit-ligand1';
import type { Reduce1 } from './reduce1';
import { lowerFirst, nearestResidue, percent, spaceGroup } from './words';

export interface Remark {
  about: 'outer shell' | 'symmetry' | 'anisotropy' | 'site' | 'free set' | 'strategy';
  text: string;
}

/** Outer shells with less than this share of their reflections are remarked on. */
const HALF = 50;
/** Å between the best and the worst direction, below which data are hardly anisotropic. */
const HARDLY = 0.1;
/** How many times the next peak the strongest must be to stand out. */
const STANDS_OUT = 2;

/** Pairs of space groups that no merged data can tell apart: enantiomorphs, and two more. */
const SAME_DATA = [
  [76, 78], [91, 95], [92, 96], [144, 145], [151, 153], [152, 154], [169, 170], [171, 172],
  [178, 179], [180, 181], [212, 213], [23, 24], [197, 199],
];
const sameData = (a: number, b: number) => SAME_DATA.some((p) => a !== b && p.includes(a) && p.includes(b));

export function remarks(version: string, summary: Record<string, unknown>): Remark[] {
  if (summary['negative']) return [];
  switch (version) {
    case 'reduce/1':
      return ofReduction(summary as Reduce1);
    case 'fit-ligand/1':
      return ofFit(summary as unknown as FitLigand1);
    case 'characterise/1':
      return ofSnapshot(summary as Characterise1);
    default:
      return [];
  }
}

function ofReduction(s: Reduce1): Remark[] {
  const out: Remark[] = [];
  const outer = s.statistics?.outer?.percent_possible;
  if (outer != null && outer < HALF) {
    out.push({ about: 'outer shell', text: `The outer shell is only ${percent(outer)} complete.` });
  }

  const cs = s.cell_symmetry;
  if (cs) {
    const others = cs.alternatives ?? [];
    const equal = others.filter((a) => sameData(cs.space_group.number, a.space_group.number));
    const rest = others.filter((a) => !equal.includes(a) && a.space_group.number !== cs.space_group.number);
    const named = (list: typeof others) => list.map((a) => spaceGroup(a.space_group.symbol));
    if (equal.length) {
      const all = and([spaceGroup(cs.space_group.symbol), ...named(equal)]);
      out.push({ about: 'symmetry', text: `${all} fit equally well. A model settles it.` });
    }
    if (rest.length) {
      out.push({ about: 'symmetry', text: `The program also gives ${and(named(rest))} as possible.` });
    }
    if (cs.ambiguous_screw_axes?.length) {
      out.push({ about: 'symmetry', text: `The data do not settle these screw axes: ${cs.ambiguous_screw_axes.join(', ')}.` });
    }
  }

  const limits = (s.anisotropic?.resolution.anisotropic ?? []).map((a) => a.d);
  if (limits.length > 1) {
    const program = s.anisotropic!.program;
    const [best, worst] = [Math.min(...limits), Math.max(...limits)];
    const each = `${and(limits.map((d) => fixed(d, 2)))} Å by ${program}’s limits`;
    out.push({
      about: 'anisotropy',
      text:
        worst - best < HARDLY
          ? `Hardly anisotropic: ${each}, so the ordinary data serve as well.`
          : `Anisotropic: ${each}, ${fixed(worst - best, 2)} Å between the best direction and the worst. Compare the two treatments.`,
    });
  }
  return out;
}

function ofFit(s: FitLigand1): Remark[] {
  const out: Remark[] = [];
  const [first, next] = [...(s.blobs ?? [])].sort((a, b) => b.peak_sigma - a.peak_sigma);
  if (first && next && first.peak_sigma >= STANDS_OUT * next.peak_sigma) {
    const beside = nearestResidue(first);
    out.push({
      about: 'site',
      text:
        `One site stands out: ${fixed(first.peak_sigma, 1)}σ${beside ? ` beside ${beside}` : ''}, ${fixed(first.volume, 0)} Å³. ` +
        `The next highest is ${fixed(next.peak_sigma, 1)}σ.`,
    });
  }
  if (s.free_set?.kind === 'fresh') {
    out.push({
      about: 'free set',
      text:
        'The free set is not matched to the model, so R-free may read too low: the model may have been refined ' +
        'against reflections now in the free set.',
    });
  }
  return out;
}

function ofSnapshot(s: Characterise1): Remark[] {
  if (s.strategy || !s.strategy_missing) return [];
  return [{ about: 'strategy', text: `No collection plan: ${lowerFirst(s.strategy_missing)}` }];
}

function and(names: string[]): string {
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : (names[0] ?? '');
}

const TITLE = 'Worth noticing';
const own = (b: Block) => b.type === 'text' && b.title === TITLE;

/** A result's remarks: by the rules, then the pipeline's own. */
export function noticing(version: string, summary: Record<string, unknown>, blocks: Block[]): string[] {
  const said = blocks
    .filter(own)
    .flatMap((b) => String((b as { text?: unknown }).text ?? '').split('\n'))
    .map((line) => line.replace(/^\s*[-•*]\s+/, '').trim())
    .filter(Boolean);
  return [...new Set([...remarks(version, summary).map((r) => r.text), ...said])];
}

/** The blocks that are left to draw once the remarks are taken out. */
export function withoutRemarks(blocks: Block[]): Block[] {
  return blocks.filter((b) => !own(b));
}
