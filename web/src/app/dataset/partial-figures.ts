import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { fixed } from '../format';

interface Figure {
  value: string;
  label: string;
}

/**
 * A running reduction's summary so far, from `summary_partial` (web design, 5.4):
 * a partial is never a result, so it is drawn inside a dashed box with its step.
 * The `reduce/1` view will take its place when it exists (section 12).
 */
@Component({
  selector: 'r-partial-figures',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (figures().length) {
      <div class="part">
        <p>In progress{{ step() ? ', after ' + step() : '' }}</p>
        <div class="kf">
          @for (f of figures(); track f.label) {
            <div><b>{{ f.value }}</b><span>{{ f.label }}</span></div>
          }
        </div>
      </div>
    }
  `,
})
export class PartialFigures {
  readonly partial = input<Record<string, unknown> | null>(null);
  readonly step = input<string | null>(null);

  protected readonly figures = computed(() => reduceFigures(this.partial()));
}

type Tree = Record<string, unknown>;

function at(tree: unknown, ...path: string[]): unknown {
  let here = tree;
  for (const key of path) {
    if (!here || typeof here !== 'object') return undefined;
    here = (here as Tree)[key];
  }
  return here;
}

/** The figures a reduction has reached: symmetry, cell, indexing, mosaicity, resolution. */
export function reduceFigures(partial: unknown): Figure[] {
  const out: Figure[] = [];
  const symbol = at(partial, 'cell_symmetry', 'space_group', 'symbol');
  if (typeof symbol === 'string') {
    const number = at(partial, 'cell_symmetry', 'space_group', 'number');
    out.push({ value: symbol, label: number ? `space group (No. ${number})` : 'space group' });
  }
  const cell = at(partial, 'cell_symmetry', 'cell');
  const len = ['a', 'b', 'c'].map((k) => at(cell, k, 'value'));
  if (len.every((v) => typeof v === 'number')) {
    const ang = ['alpha', 'beta', 'gamma'].map((k) => fixed(at(cell, k, 'value'), 1)).join(' ');
    out.push({ value: len.map((v) => fixed(v, 2)).join(' '), label: `cell a b c (Å) · ${ang}°` });
  }
  const indexed = at(partial, 'processing', 'fraction_indexed');
  if (typeof indexed === 'number') {
    out.push({ value: `${Math.round(indexed * 100)}%`, label: 'spots indexed' });
  }
  const mosaicity = at(partial, 'processing', 'mosaicity');
  if (typeof at(mosaicity, 'value') === 'number') {
    const unit = at(mosaicity, 'unit');
    const definition = at(mosaicity, 'definition');
    out.push({
      value: `${fixed(at(mosaicity, 'value'), 3)}${unit === 'deg' || unit === 'degree' || unit === 'degrees' ? '°' : unit ? ` ${unit}` : ''}`,
      label: definition ? `mosaicity (${definition})` : 'mosaicity',
    });
  }
  const dHigh = at(partial, 'resolution', 'd_high');
  if (typeof dHigh === 'number') {
    out.push({ value: `${fixed(dHigh, 2)} Å`, label: 'resolution so far' });
  }
  const complete = at(partial, 'statistics', 'overall', 'percent_possible');
  if (typeof complete === 'number') {
    out.push({ value: `${fixed(complete, 1)}%`, label: 'completeness' });
  }
  return out;
}
