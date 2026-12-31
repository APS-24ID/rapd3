import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { AssessView, assessTitle } from './assess-view';
import type { Assess1 } from './assess1';
import { type Block, BlockView } from './blocks';
import { CharacteriseView, characteriseTitle } from './characterise-view';
import type { Characterise1 } from './characterise1';
import { FitLigandView, fitTitle } from './fit-ligand-view';
import type { FitLigand1 } from './fit-ligand1';
import { ReduceView, reduceTitle } from './reduce-view';
import type { Reduce1 } from './reduce1';

/** The view of each summary version this site knows: a new question is a contract release. */
const VIEWS: Record<string, { title: (summary: never) => string }> = {
  'reduce/1': { title: reduceTitle },
  'characterise/1': { title: characteriseTitle },
  'fit-ligand/1': { title: fitTitle },
  'assess/1': { title: assessTitle },
};

/** A result's heading: what a user came for. */
export function resultTitle(question: string, version: string, summary: Record<string, unknown>): string {
  return VIEWS[version]?.title(summary as never) ?? `${question} result`;
}

/**
 * What a result says: its question's view of the summary, then the pipeline's display
 * blocks in its order. The result page shows it, and the page a share link opens.
 */
@Component({
  selector: 'r-result-body',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [ReduceView, CharacteriseView, FitLigandView, AssessView, BlockView],
  template: `
    @switch (version()) {
      @case ('reduce/1') {
        <r-reduce-view [summary]="reduce()" />
      }
      @case ('characterise/1') {
        <r-characterise-view [summary]="characterise()" />
      }
      @case ('fit-ligand/1') {
        <r-fit-ligand-view [summary]="fit()" />
      }
      @case ('assess/1') {
        <r-assess-view [summary]="assess()" />
      }
      @default {
        <p class="note">This site has no view of a {{ version() }} summary yet. What else the result holds follows.</p>
      }
    }

    @for (run of blockRuns(); track $index) {
      @if (run.length > 1) {
        <div class="plot-grid">
          @for (b of run; track $index) {
            <r-block [block]="b" />
          }
        </div>
      } @else {
        <r-block [block]="run[0]" />
      }
    }
  `,
  styles: `
    .plot-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: 0 14px; align-items: start; }
    .plot-grid > r-block { display: block; min-width: 0; }
  `,
})
export class ResultBody {
  readonly version = input.required<string>();
  readonly summary = input.required<Record<string, unknown>>();
  readonly blocks = input.required<Block[]>();

  protected readonly reduce = computed(() => this.summary() as Reduce1);
  protected readonly characterise = computed(() => this.summary() as Characterise1);
  protected readonly fit = computed(() => this.summary() as unknown as FitLigand1);
  protected readonly assess = computed(() => this.summary() as unknown as Assess1);
  /** The blocks in order, plots that follow one another together: they share a grid. */
  protected readonly blockRuns = computed(() => plotRuns(this.blocks()));
}

/** Blocks in their order, in runs: each run of plots together, every other block alone. */
export function plotRuns(blocks: Block[]): Block[][] {
  const runs: Block[][] = [];
  for (const b of blocks) {
    const last = runs.at(-1);
    if (b.type === 'plot' && last && last[0].type === 'plot') last.push(b);
    else runs.push([b]);
  }
  return runs;
}
