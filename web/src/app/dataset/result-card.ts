import {
  ChangeDetectionStrategy,
  Component,
  PendingTasks,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import type { KnownStructure, ProcessingJob, ResultSummary } from '../api/client';
import { took } from '../compare/compare';
import { fixed } from '../format';
import { HUB } from '../hub';
import { Plot } from '../result/plot';
import { cardOf } from './card';
import { knownText } from './dataset-state';

/**
 * A finished job's result, to be read at a glance. Its summary is read once; until it
 * comes, and if it does not, the card shows the few figures the page already has.
 */
@Component({
  selector: 'r-result-card',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Plot],
  template: `
    @if (job().result?.superseded_by; as by) {
      <p class="note problem">This result was wrong. <a [routerLink]="['/results', by]">Another</a> corrects it.</p>
    }
    @if (known(); as k) {
      <p class="note" role="status"><b>{{ verdict(k) }}</b></p>
    }
    @if (card(); as c) {
      <p class="big">{{ c.headline }} <span>{{ c.beside }}</span></p>
      <p class="sub cell">{{ c.line }}</p>
      @if (c.figures.length) {
        <div class="kf">
          @for (f of c.figures; track f.label) {
            <div><b>{{ f.value }}</b><span>{{ f.label }}</span></div>
          }
        </div>
      }
      @if (c.curve; as curve) {
        <figure>
          <figcaption class="sub">CC½ by resolution (Å)</figcaption>
          <r-plot [figure]="curve" [small]="true" label="CC½ by resolution" />
        </figure>
      }
      @if (c.table; as t) {
        <h3>{{ t.title }}</h3>
        <table class="t">
          <thead>
            <tr>
              @for (h of t.heads; track h) { <th scope="col" [class.n]="$index < t.numbers">{{ h }}</th> }
            </tr>
          </thead>
          <tbody>
            @for (row of t.rows; track $index) {
              <tr>
                @for (v of row; track $index) { <td [class.n]="$index < t.numbers">{{ v }}</td> }
              </tr>
            }
          </tbody>
        </table>
      }
      @for (s of c.says; track s) { <p class="say">{{ s }}</p> }
    } @else if (few().length) {
      <div class="kf">
        @for (f of few(); track f.label) {
          <div><b>{{ f.value }}</b><span>{{ f.label }}</span></div>
        }
      </div>
    }
    @if (pictures(); as p) {
      <p class="say">
        @switch (p.state) {
          @case ('succeeded') {
            <a [routerLink]="['/results', id()]" fragment="pictures">With pictures</a> of its largest sites.
          }
          @case ('queued') { Its pictures are waiting to be drawn. }
          @case ('running') { Its pictures are being drawn. }
          @default { Its pictures could not be drawn. }
        }
      </p>
    }
    <ng-content />
    <p class="foot sub">
      <span [title]="programs()">{{ made() }}</span>
      <a [routerLink]="['/results', id()]">Full result</a>
    </p>
  `,
  styles: `
    :host { display: flex; flex-direction: column; flex: 1; min-width: 0; }
    .big { font-size: 23px; font-weight: 650; margin: 10px 0 0; line-height: 1.2; }
    .big span { margin-left: 10px; }
    .cell { margin: 2px 0 10px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
    .kf > div { min-width: 0; flex: 1 1 40%; padding: 6px 10px; }
    .kf b { font-size: 17px; }
    figure { margin: 12px 0 0; }
    figcaption { font-size: 12px; margin-bottom: 4px; }
    .say { margin: 10px 0 0; font-size: 13px; }
    .say + .say { margin-top: 4px; }
    .foot { display: flex; justify-content: space-between; gap: 10px; margin: auto 0 0; padding-top: 12px; font-size: 12px; }
    .foot a { white-space: nowrap; }
  `,
})
export class ResultCard {
  readonly id = input.required<string>();
  readonly job = input.required<ProcessingJob>();
  /** Where its curve ends, in Å, as the other cards' do. */
  readonly to = input<number | null>(null);
  /** The job that draws pictures of this fit, if there is one. */
  readonly pictures = input<ProcessingJob | null>(null);

  /** What the hub says of the structure this result found, once its model has been fitted. */
  readonly known = input<KnownStructure | null>(null);
  protected readonly verdict = knownText;

  private readonly hub = inject(HUB);
  private readonly tasks = inject(PendingTasks);
  private readonly read = signal<ResultSummary | null>(null);

  protected readonly card = computed(() => {
    const r = this.read();
    return r && cardOf(r.summary_version, r.summary, this.to());
  });

  protected readonly few = computed(() => {
    const r = this.job().result;
    if (!r) return [];
    if (r.lattice) return [{ value: r.lattice, label: 'lattice' }];
    if (r.r_free != null) return [{ value: fixed(r.r_free, 3), label: 'R-free' }];
    return [
      { value: r.space_group ?? '', label: 'space group' },
      { value: r.d_high != null ? `${fixed(r.d_high, 2)} Å` : '', label: 'resolution' },
      { value: r.percent_possible != null ? `${fixed(r.percent_possible, 1)}%` : '', label: 'completeness' },
    ].filter((f) => f.value);
  });

  protected readonly programs = computed(() =>
    (this.read()?.programs ?? []).map((p) => `${p.name} ${p.version ?? ''}`.trim()).join(', '),
  );
  /** "2 min 51 s · v1.3.6 · on studio-1" */
  protected readonly made = computed(() => {
    const version = this.read()?.programs[0]?.version;
    const worker = this.job().worker;
    return [took(this.job(), 0), version ? `v${version.replace(/^v/, '')}` : '', worker ? `on ${worker}` : '']
      .filter(Boolean)
      .join(' · ');
  });

  constructor() {
    effect(() => {
      const id = this.id();
      untracked(() => {
        this.read.set(null);
        void this.tasks.run(async () => {
          try {
            const got = await this.hub.resultSummary(id);
            if (id === this.id()) this.read.set(got);
          } catch {
            // the figures the page has stay, and the full result is a link away
          }
        });
      });
    });
  }
}
