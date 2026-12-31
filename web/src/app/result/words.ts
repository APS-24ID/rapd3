/** Crystallographers' figures in words, shared by the cards and the result pages. */
import { fixed } from '../format';
import type { Blob } from './fit-ligand1';
import type { Cell } from './reduce1';

const LOW = '₀₁₂₃₄₅₆₇₈₉';

/** "P 41 21 2" as it is written: P4₁2₁2. */
export function spaceGroup(symbol: string): string {
  return symbol
    .split(' ')
    .map((t) => t.replace(/^([2346])([1-5])(?=\/|$)/, (_, axis, screw) => axis + LOW[Number(screw)]))
    .join('');
}

/** A share of 100 without decimals, unless that would round it up to a whole it is not. */
export function percent(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '–';
  const short = value.toFixed(0);
  return `${short === '100' && value < 99.95 ? value.toFixed(1) : short}%`;
}

/** A cell in a line: "57.8 · 57.8 · 150.0 Å", with its angles when they are not all 90°. */
export function cellLine(cell: Cell): string {
  const edges = [cell.a, cell.b, cell.c].map((v) => fixed(v.value, 1)).join(' · ');
  const angles = [cell.alpha, cell.beta, cell.gamma].map((v) => v.value);
  const square = angles.every((v) => Math.abs(v - 90) < 0.05);
  return `${edges} Å${square ? '' : `, ${angles.map((v) => fixed(v, 1)).join(' · ')}°`}`;
}

/** The residue nearest a site: "Ser A36". */
export function nearestResidue(blob: Blob): string {
  const r = blob.nearest?.[0];
  return r ? `${r.name[0]}${r.name.slice(1).toLowerCase()} ${r.chain}${r.number}` : '';
}

/** A sentence begun lower, to follow a colon; a name in capitals keeps them. */
export function lowerFirst(text: string): string {
  return /^[A-Z][a-z' ’]/.test(text) ? text[0].toLowerCase() + text.slice(1) : text;
}

