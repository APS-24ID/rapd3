import { NgTemplateOutlet } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { AssessView, assessTitle } from './assess-view';
import type { Assess1 } from './assess1';
import { type Block, BlockView } from './blocks';
import { CharacteriseView, characteriseTitle } from './characterise-view';
import type { Characterise1 } from './characterise1';
import type { ResultFiles } from './files';
import { FitLigandView, fitTitle } from './fit-ligand-view';
import type { FitLigand1 } from './fit-ligand1';
import { PICTURES, notDrawn } from './fit-pictures';
import { type ImageBlock, Images } from './images';
import { Maps, mapFiles } from './maps';
import { ReduceView, reduceTitle } from './reduce-view';
import type { Reduce1 } from './reduce1';
import { noticing, withoutRemarks } from './remarks';
import { Report } from './report';

/** The view of each summary version this site knows: a new question is a contract release. */
const VIEWS: Record<string, { title: (summary: never) => string }> = {
  'reduce/1': { title: reduceTitle },
  'characterise/1': { title: characteriseTitle },
  'fit-ligand/1': { title: fitTitle },
  'assess/1': { title: assessTitle },
  [`${PICTURES}/1`]: { title: () => 'Pictures of the fit' },
};

/** A result's heading: what a user came for. */
export function resultTitle(question: string, version: string, summary: Record<string, unknown>): string {
  return VIEWS[version]?.title(summary as never) ?? `${question} result`;
}

/**
 * What a result says: its question's view of the summary, which leads with the key
 * figures; after those what is worth noticing, the program's report and the pipeline's
 * display blocks in its order; then the view's tables. The result page shows it, and the
 * page a share link opens.
 */
@Component({
  selector: 'r-result-body',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [NgTemplateOutlet, ReduceView, CharacteriseView, FitLigandView, AssessView, BlockView, Images, Maps, Report],
  template: `
    @switch (version()) {
      @case ('reduce/1') {
        <r-reduce-view [summary]="reduce()"><ng-container [ngTemplateOutlet]="middle" /></r-reduce-view>
      }
      @case ('characterise/1') {
        <r-characterise-view [summary]="characterise()"><ng-container [ngTemplateOutlet]="middle" /></r-characterise-view>
      }
      @case ('fit-ligand/1') {
        <r-fit-ligand-view [summary]="fit()"><ng-container [ngTemplateOutlet]="middle" /></r-fit-ligand-view>
      }
      @case ('picture-fit/1') {
        <ng-container [ngTemplateOutlet]="middle" />
        @if (missing(); as m) { <p class="sub">{{ m }}</p> }
      }
      @case ('assess/1') {
        <r-assess-view [summary]="assess()"><ng-container [ngTemplateOutlet]="middle" /></r-assess-view>
      }
      @default {
        <p class="note">This site has no view of a {{ version() }} summary yet. What else the result holds follows.</p>
        <ng-container [ngTemplateOutlet]="middle" />
      }
    }

    <ng-template #middle>
      @if (notices().length) {
        <section class="card look" aria-label="Worth noticing">
          <h2>Worth noticing</h2>
          <ul>
            @for (n of notices(); track n) { <li>{{ n }}</li> }
          </ul>
        </section>
      }
      @if (report(); as r) {
        <r-report [heading]="r.heading" [read]="r.read" />
      } @else if (drawable()) {
        <r-maps [files]="files()!" [summary]="fit()" />
      }
      <ng-content />
      @for (row of rows(); track $index) {
        @if (row.images) {
          <r-images [blocks]="row.images" [files]="files()" />
        } @else {
          <div [class.g2]="row.blocks.length > 1">
            @for (b of row.blocks; track $index) {
              <r-block [block]="b" />
            }
          </div>
        }
      }
    </ng-template>
  `,
  styles: `
    .look { border-left: 3px solid var(--link); }
    .look ul { margin: 0; padding-left: 18px; }
    .look li { padding: 2px 0; overflow-wrap: anywhere; }
    r-block { display: block; min-width: 0; }
  `,
})
export class ResultBody {
  readonly question = input('');
  readonly version = input.required<string>();
  readonly summary = input.required<Record<string, unknown>>();
  readonly blocks = input.required<Block[]>();
  /** The result's files that this page may read. */
  readonly files = input<ResultFiles | null>(null);

  protected readonly reduce = computed(() => this.summary() as Reduce1);
  protected readonly characterise = computed(() => this.summary() as Characterise1);
  protected readonly fit = computed(() => this.summary() as unknown as FitLigand1);
  protected readonly assess = computed(() => this.summary() as unknown as Assess1);
  protected readonly missing = computed(() => notDrawn(this.summary()));
  protected readonly notices = computed(() => noticing(this.version(), this.summary(), this.blocks()));
  protected readonly report = computed(() => {
    const files = this.files();
    const file = files?.files.find((f) => f.role === 'report');
    if (!files || !file) return null;
    return {
      heading: this.question() === 'fit-ligand' ? 'The model in its maps' : 'The program’s report',
      read: () => files.text(file.name),
    };
  });
  /** A fit with no report of its own, whose model and maps this page draws. */
  protected readonly drawable = computed(
    () => this.version() === 'fit-ligand/1' && !this.report() && mapFiles(this.files()) !== null,
  );
  protected readonly rows = computed(() => {
    const left = withoutRemarks(this.blocks());
    // shown above, by the report or by this page
    return blockRows(this.report() || this.drawable() ? left.filter((b) => b.type !== 'viewer3d') : left);
  });
}

export interface BlockRow {
  blocks: Block[];
  /** The row's blocks when they are all pictures, which share a card. */
  images?: ImageBlock[];
}

/** The most columns a table may have to stand beside another block. */
const NARROW = 5;
/** The longest text to do so, in characters. */
const SHORT = 600;

function wide(b: Block): boolean {
  if (b.type === 'table') return (b as Extract<Block, { type: 'table' }>).columns.length > NARROW;
  if (b.type === 'text') return (b as Extract<Block, { type: 'text' }>).text.length > SHORT;
  return b.type === 'viewer3d';
}

/**
 * Blocks in their order, in rows: pictures that follow one another together, blocks that
 * need the page's width alone, and the others in two columns.
 */
export function blockRows(blocks: Block[]): BlockRow[] {
  const rows: (BlockRow & { kind: string })[] = [];
  for (const b of blocks) {
    const kind = b.type === 'image' ? 'image' : wide(b) ? 'wide' : 'half';
    const last = rows.at(-1);
    if (last && last.kind === kind && kind !== 'wide') last.blocks.push(b);
    else rows.push({ kind, blocks: [b] });
  }
  return rows.map(({ kind, blocks: own }) =>
    kind === 'image' ? { blocks: own, images: own as ImageBlock[] } : { blocks: own },
  );
}
