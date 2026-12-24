import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  PendingTasks,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import type { HubEvent, ProcessingJob } from '../api/client';
import { DATASET_KINDS, type DatasetState, apply, fromRead } from '../dataset/dataset-state';
import { masterKey } from '../datasets/datasets-state';
import { fileName, images } from '../format';
import { HUB, LiveMark, OPEN_STREAM } from '../hub';
import type { EventStream } from '../live/stream';
import { Plot } from '../result/plot';
import { reasonText } from '../result/reduce-view';
import type { Reduce1 } from '../result/reduce1';
import { StateChip } from '../ui/state-chip';
import { type Column, best, columns, curves, integrations, notLikeForLike, rows, took } from './compare';

/**
 * A dataset's integrations side by side (ADR 0024), filling in as each runs: the state,
 * then the stream, as the dataset page does; each result's summary is read once.
 */
@Component({
  selector: 'r-compare-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, StateChip, Plot],
  template: `
    <main>
      <p class="crumb">
        <a routerLink="/datasets">Datasets</a> ›
        <a [routerLink]="['/datasets', id()]">{{ title() }}</a> › Integrations
      </p>
      @if (error(); as e) {
        <p class="note problem" role="alert">{{ e }}</p>
      }
      @if (state(); as s) {
        <h1>Integrations compared</h1>
        <p class="sub">
          {{ title() }}
          @if (s.dataset.first != null) { · images {{ range(s.dataset.first, s.dataset.last) }} }
          @if (progress(); as p) { · {{ p }} }
        </p>

        @if (cols().length === 0) {
          <section class="card"><p class="sub">This dataset has not been integrated.</p></section>
        } @else {
          @if (winner(); as w) {
            <p class="winner" role="status">
              <b>{{ w.keys.length ? (progress() ? 'Best so far' : 'Best') : 'No best' }}</b> {{ w.text }}
            </p>
          }
          @if (notes().length) {
            <section class="note" aria-label="Not like for like">
              <b>Not all of this is like for like</b>
              <ul>
                @for (n of notes(); track n) { <li>{{ n }}</li> }
              </ul>
            </section>
          }
          <section class="card" aria-label="Side by side">
            <div class="hd">
              <h2>Side by side</h2>
              <span class="sub">overall, with the outer shell in brackets</span>
            </div>
            <div class="tb">
              <table class="t cmp" [class.many]="cols().length > 4">
                <thead>
                  <tr>
                    <td></td>
                    @for (c of cols(); track c.key) {
                      <th scope="col">
                        <span class="name">
                          <i [class.dashed]="c.treatment" [style.color]="c.colour"></i>{{ c.pipeline }}
                        </span>
                        @if (c.treatment) { <span class="treat">{{ c.treatment }}</span> }
                        @else if (c.job.standard) { <span class="treat">standard</span> }
                        @if (winner()?.keys?.includes(c.key)) {
                          <span class="best">★ {{ winner()!.keys.length > 1 ? 'joint best' : 'best' }}</span>
                        }
                      </th>
                    }
                  </tr>
                  <tr class="states">
                    <th scope="row">Result</th>
                    @for (c of cols(); track c.key) {
                      <td>
                        @if (c.resultId) {
                          <a [routerLink]="['/results', c.resultId]"><r-state [state]="c.job.state" [label]="label(c)" /></a>
                        } @else {
                          <r-state [state]="c.job.state" [label]="label(c)" />
                        }
                        @if (why(c); as w) { <p class="why">{{ w }}</p> }
                      </td>
                    }
                  </tr>
                </thead>
                <tbody>
                  @for (r of table(); track r.label) {
                    <tr>
                      <th scope="row" [attr.title]="r.hint ?? null">{{ r.label }}</th>
                      @for (cell of r.cells; track $index) {
                        <td [class.sofar]="!cols()[$index].finished">
                          @if (cell.text) {
                            {{ cell.text }}
                            @if (cell.outer) { <span class="outer">({{ cell.outer }})</span> }
                            @if (cell.sub) { <span class="under">{{ cell.sub }}</span> }
                          } @else {
                            <span class="none" aria-label="not given">–</span>
                          }
                        </td>
                      }
                    </tr>
                  }
                </tbody>
              </table>
            </div>
            @if (sofar()) {
              <p class="sub foot">Figures in italics are of a job that has not finished, and may change.</p>
            }
          </section>

          @if (plots().length) {
            <section class="card" aria-label="By resolution">
              <h2>By resolution</h2>
              <div class="plots">
                @for (p of plots(); track p.title) {
                  <figure>
                    <figcaption>{{ p.title }}</figcaption>
                    <r-plot [figure]="p.figure" />
                  </figure>
                }
              </div>
            </section>
          }
        }
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    :host { --c4: #7a3fb5; --c5: #c2187a; }
    @media (prefers-color-scheme: dark) { :host { --c4: #c39bf0; --c5: #ff7ab8; } }
    .note ul { margin: 4px 0 0; padding-left: 18px; }
    .note li + li { margin-top: 4px; }
    .cmp { width: auto; min-width: min(100%, 640px); }
    .cmp th, .cmp td { white-space: nowrap; padding-right: 18px; font-variant-numeric: tabular-nums; }
    .cmp thead th { vertical-align: top; color: var(--ink); font-size: 13px; border-bottom: 0; }
    .cmp thead td { border-bottom: 0; }
    .cmp tr > :first-child { position: sticky; left: 0; background: var(--panel); z-index: 1; }
    .cmp .states th, .cmp .states td { vertical-align: top; color: var(--mute); font-size: 12px; border-bottom: 1px solid var(--line); }
    .cmp tbody th { border-bottom: 1px solid var(--soft); vertical-align: top; padding-top: 8px; }
    .cmp tbody tr:last-child th { border-bottom: 0; }
    .name i { display: inline-block; width: 16px; border-top: 3px solid currentColor; margin-right: 6px; vertical-align: middle; }
    .name i.dashed { border-top-style: dashed; }
    .treat { display: block; font-weight: 400; color: var(--mute); font-size: 12px; margin-left: 22px; }
    .why { margin: 4px 0 0; white-space: normal; max-width: 210px; color: var(--ink); }
    .winner { background: var(--panel); border: 1px solid var(--line); border-left: 4px solid var(--ok); border-radius: 8px; padding: 9px 12px; margin: 10px 0 0; }
    .winner b { color: var(--ok); margin-right: 4px; }
    .best { display: block; margin-left: 22px; color: var(--ok); font-size: 12px; }
    .outer { color: var(--mute); }
    .many th, .many td { padding-right: 12px; }
    .many .outer { display: block; font-size: 12px; }
    @media (max-width: 600px) { .cmp tbody th { white-space: normal; min-width: 92px; max-width: 92px; } }
    .under { display: block; color: var(--mute); font-size: 12px; }
    .none { color: var(--mute); }
    .sofar { font-style: italic; color: var(--mute); }
    .foot { margin: 10px 0 0; }
    .plots { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 16px; }
    .plots figure { margin: 0; min-width: 0; }
    .plots figcaption { font-weight: 600; font-size: 13px; margin-bottom: 4px; }
  `,
})
export class ComparePage {
  readonly id = input.required<string>();

  private readonly hub = inject(HUB);
  private readonly openStream = inject(OPEN_STREAM);
  private readonly mark = inject(LiveMark);
  private readonly tasks = inject(PendingTasks);
  private stream?: EventStream;
  private reading = 0;

  protected readonly state = signal<DatasetState | null>(null);
  /** The summaries of the results read, by result: a result never changes. */
  private readonly summaries = signal<ReadonlyMap<string, Reduce1>>(new Map());
  protected readonly error = signal<string | null>(null);
  protected readonly now = signal(Date.now());

  protected readonly title = computed(() => {
    const s = this.state();
    return s ? fileName(masterKey(s.dataset)) || 'Dataset' : 'Dataset';
  });
  protected readonly cols = computed(() => columns(this.state()?.jobs ?? [], this.summaries()));
  protected readonly table = computed(() => rows(this.cols(), this.now()));
  protected readonly winner = computed(() => best(this.cols()));
  protected readonly notes = computed(() => notLikeForLike(this.cols()));
  protected readonly plots = computed(() => curves(this.cols()));
  protected readonly sofar = computed(() => this.cols().some((c) => !c.finished && (c.statistics || c.summary.cell_symmetry)));
  protected readonly progress = computed(() => {
    const jobs = integrations(this.state()?.jobs ?? []);
    const open = jobs.filter((j) => j.state === 'queued' || j.state === 'running');
    return open.length ? `${jobs.length - open.length} of ${jobs.length} finished` : null;
  });
  protected readonly range = images;

  constructor() {
    effect(() => {
      const id = this.id();
      untracked(() => void this.tasks.run(() => this.read(id)));
    });
    const tick = setInterval(() => {
      if (this.state()?.jobs.some((j) => j.state === 'running')) this.now.set(Date.now());
    }, 1000);
    inject(DestroyRef).onDestroy(() => {
      clearInterval(tick);
      this.stop();
    });
  }

  protected label(c: Column): string {
    const { state, step } = c.job;
    if (state === 'running') return step ? `running, after ${step}` : `running ${took(c.job, this.now())}`;
    return state;
  }

  /** Why there are no figures, for a column that will have none or must wait. */
  protected why(c: Column): string | null {
    const { job, summary } = c;
    if (job.result?.superseded_by) return 'This result was wrong; another corrects it.';
    if (job.state === 'negative') {
      return summary.negative ? `${reasonText(summary.negative.reason)}: ${summary.negative.message}` : job.reason;
    }
    if (job.state === 'queued') {
      const message = (job.waiting as { message?: unknown } | null)?.message;
      return typeof message === 'string' ? message : null;
    }
    return job.state === 'failed' || job.state === 'lost' ? job.reason : null;
  }

  private async read(id: string): Promise<void> {
    const mine = ++this.reading;
    this.stop();
    this.state.set(null);
    try {
      const { data, seq } = await this.hub.processing(id);
      if (mine !== this.reading) return;
      this.state.set(fromRead(data, seq));
      this.error.set(null);
      this.stream = this.openStream({
        after: seq,
        datasetId: id,
        kinds: DATASET_KINDS,
        onLive: (live) => this.mark.live.set(live),
        onEvent: (event) => this.receive(event),
      });
      await Promise.all(integrations(data.jobs).map((job) => this.readResult(job)));
    } catch (error) {
      if (mine !== this.reading) return;
      this.error.set(error instanceof Error ? error.message : String(error));
    }
  }

  private receive(event: HubEvent): void {
    this.state.update((s) => (s ? apply(s, event) : s));
    if (event.kind !== 'job.finished') return;
    const job = this.state()?.jobs.find((j) => j.job_id === event.job_id);
    if (job?.question === 'reduce') void this.tasks.run(() => this.readResult(job));
  }

  private async readResult(job: ProcessingJob): Promise<void> {
    const id = job.result_id;
    if (!id || this.summaries().has(id)) return;
    try {
      const result = await this.hub.result(id);
      this.summaries.update((have) => new Map(have).set(id, (result.summary ?? {}) as Reduce1));
    } catch {
      // the column keeps its state and the link to its result
    }
  }

  private stop(): void {
    this.stream?.close();
    this.stream = undefined;
    this.mark.live.set(null);
  }
}
