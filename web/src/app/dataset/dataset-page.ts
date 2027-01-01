import { NgTemplateOutlet } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  effect,
  PendingTasks,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import type { Dataset, HubEvent, KnownStructure, ProcessingJob } from '../api/client';
import { integrations } from '../compare/compare';
import { between, clock, dateTime, fileName, images, seconds } from '../format';
import { HUB, LiveMark, OPEN_STREAM } from '../hub';
import type { EventStream } from '../live/stream';
import { masterKey } from '../datasets/datasets-state';
import { DatasetPictures } from '../timeline/dataset-pictures';
import { PICTURES, pictureJobOf } from '../result/fit-pictures';
import { besideName, programName } from '../ui/programs';
import { StateChip } from '../ui/state-chip';
import { carded, curvesEnd } from './card';
import {
  DATASET_KINDS,
  type DatasetState,
  FINAL_STATES,
  apply,
  fromRead,
  stepsOf,
  related,
  waitsForLabel,
  wedgesText,
  withFigures,
} from './dataset-state';
import { PartialFigures } from './partial-figures';
import { ResultCard } from './result-card';

/**
 * A dataset and its processing, live (web design, 5.4): first the state, then the
 * stream from the seq the state was read at (section 6).
 */
@Component({
  selector: 'r-dataset-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [NgTemplateOutlet, RouterLink, StateChip, PartialFigures, DatasetPictures, ResultCard],
  template: `
    <main>
      <p class="crumb"><a routerLink="/datasets">Datasets</a> › {{ title() }}</p>
      @if (error(); as e) {
        <p class="note problem" role="alert">{{ e }}</p>
      }
      @if (state(); as s) {
        <div class="hd">
          <h1>{{ title() }}</h1>
          <r-state [state]="s.dataset.state" />
        </div>
        @if (s.dataset.kind === 'snapshot') {
          <p style="margin: 2px 0 4px">
            <b>Snapshot</b>
            @if (s.dataset.wedges?.length) {
              · {{ wedges(s.dataset.wedges!) }}
            }
          </p>
        }
        <p class="sub">
          @if (s.dataset.first != null) {
            images {{ range(s.dataset.first, s.dataset.last) }} ·
          }
          recorded {{ when(s.dataset.created) }}
          @if (s.dataset.source) {
            · from {{ s.dataset.source }}
          }
          · <span class="mono">{{ s.dataset.dataset_id }}</span>
        </p>

        <r-dataset-pictures [datasetId]="s.dataset.dataset_id" [called]="title()" [state]="s.dataset.state" />

        @if (relatives(); as rel) {
          <section class="card" [attr.aria-label]="rel.title">
            <h2>{{ rel.title }}</h2>
            @if (rel.datasets.length) {
              <ul class="plain">
                @for (d of rel.datasets; track d.dataset_id) {
                  <li>
                    <a [routerLink]="['/datasets', d.dataset_id]">{{ nameOf(d) }}</a>
                    <span class="sub"> · {{ when(d.created) }}</span>
                  </li>
                }
              </ul>
            } @else {
              <p class="sub">{{ rel.none }}</p>
            }
          </section>
        }

        @if (s.jobs.length === 0) {
          <section class="card"><p class="sub">No processing yet.</p></section>
        }
        @if (compared() > 1) {
          <p style="margin: 14px 0 0"><a class="btn" [routerLink]="['/datasets', id(), 'compare']">Compare its {{ compared() }} integrations</a></p>
        }
        <div class="cards">
          @for (job of cards(); track job.job_id) {
            <section class="card" [attr.aria-label]="job.pipeline">
              <div class="hd">
                <h2>
                  {{ program(job.pipeline) }}&ngsp;@if (job.standard) {<span class="chip tag">standard</span>&ngsp;}
                  <span class="sub pipe">{{ beside(job.pipeline) }}</span>
                </h2>
                <r-state [state]="job.state" [label]="stateLabel(job)" />
              </div>
              @if (job.state === 'succeeded' && job.result_id) {
                <r-result-card [id]="job.result_id" [job]="job" [to]="curvesEnd()" [pictures]="pictures(job)" [known]="known(job)">
                  <details>
                    <summary>How it ran</summary>
                    <ng-container [ngTemplateOutlet]="ran" [ngTemplateOutletContext]="{ $implicit: job }" />
                  </details>
                </r-result-card>
              } @else {
                <ng-container [ngTemplateOutlet]="ran" [ngTemplateOutletContext]="{ $implicit: job }" />
              }
            </section>
          }
        </div>

        <ng-template #ran let-job>
          <p class="sub times">
            @if (job.worker) {
              {{ job.worker }} ·
            }
            attempt {{ job.attempt }} · queued {{ time(job.queued_at) }}
            @if (job.started_at) {
              · started {{ time(job.started_at) }}
            }
            @if (job.ended_at) {
              · ended {{ time(job.ended_at) }}
            }
          </p>

          @if (job.state === 'queued') {
            @if (waitsFor(job); as w) {
              <p class="sub">Waits for {{ w }}.</p>
            }
            @if (waitingMessage(job); as m) {
              <p class="note">{{ m }}</p>
            }
          }

          @if (steps(job); as list) {
            @if (list.length || job.state === 'running') {
              <ol class="steps">
                @for (st of list; track st.at) {
                  <li>
                    <span class="w"><r-state state="succeeded" label="done" /></span>
                    <b>{{ st.step }}</b>
                    <span class="s">
                      @if (st.problem) {
                        <span class="problem">{{ st.problem }}</span>
                      }
                    </span>
                    <span class="n">{{ secs(st.seconds) }}</span>
                  </li>
                }
                @if (job.state === 'running') {
                  <li>
                    <span class="w"><r-state state="running" label="running" /></span>
                    <b>{{ list.length ? 'next step' : 'first step' }}</b>
                    <span class="s">on {{ job.worker }}</span>
                    <span class="n">{{ secs(sinceLast(job, list)) }}…</span>
                  </li>
                }
              </ol>
            }
          }

          @if (job.state === 'running' || job.state === 'queued') {
            <r-partial-figures [partial]="job.partial" [step]="job.step" />
          }

          @if (job.reason && job.state !== 'succeeded') {
            <p class="note">{{ job.reason }}</p>
          }

          @if (job.state !== 'succeeded' && job.result; as r) {
            @if (r.superseded_by) {
              <p class="note problem">This result was wrong. <a [routerLink]="['/results', r.superseded_by]">Another</a> corrects it.</p>
            }
            @if (r.outcome === 'negative') {
              <p class="note">{{ r.negative_message ?? r.negative_reason }}</p>
            }
            <p class="to"><a [routerLink]="['/results', r.result_id]">{{ r.outcome === 'negative' ? 'Negative result' : 'Result' }}</a></p>
          }
          @if (usedBy(job); as by) {
            <p class="sub to">Used by {{ by }}.</p>
          }
        </ng-template>

        <section class="card">
          <div class="hd">
            <h2>Events for this dataset</h2>
            <span class="sub">newest first</span>
          </div>
          <div class="tb">
            <table class="t">
              <thead>
                <tr><th>Time</th><th>Event</th><th>Detail</th></tr>
              </thead>
              <tbody>
                @for (e of newestFirst(); track e.seq) {
                  <tr>
                    <td class="mono">{{ time(e.at) }}</td>
                    <td class="mono">{{ e.kind }}</td>
                    <td>{{ detail(e) }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        </section>
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 340px), 1fr)); gap: 14px; margin-top: 14px; }
    .cards .card { margin: 0; display: flex; flex-direction: column; }
    .cards h2 { margin: 0; }
    .pipe { font-weight: 400; font-size: 12px; margin-left: 4px; }
    .times { margin: 4px 0 8px; }
    .to { margin: 10px 0 0; }
    details { margin-top: 10px; font-size: 13px; }
    summary { cursor: pointer; color: var(--link); }
  `,
})
export class DatasetPage {
  readonly id = input.required<string>();

  private readonly hub = inject(HUB);
  private readonly openStream = inject(OPEN_STREAM);
  private readonly mark = inject(LiveMark);
  private readonly tasks = inject(PendingTasks);
  private stream?: EventStream;
  private reading = 0;

  protected readonly state = signal<DatasetState | null>(null);
  /** A snapshot's later runs of its sample, or a run's earlier snapshots (ADR 0018). */
  protected readonly relatives = signal<{ title: string; none: string; datasets: Dataset[] } | null>(null);
  protected readonly error = signal<string | null>(null);
  /** Ticks each second while a job runs, for the time on its current step. */
  protected readonly now = signal(Date.now());

  protected readonly title = computed(() => {
    const s = this.state();
    return s ? fileName(masterKey(s.dataset)) || 'Dataset' : 'Dataset';
  });
  protected readonly compared = computed(() => integrations(this.state()?.jobs ?? []).length);
  protected readonly cards = computed(() => carded(this.state()?.jobs ?? []));
  protected readonly curvesEnd = computed(() => curvesEnd(this.state()?.jobs ?? []));
  protected readonly newestFirst = computed(() => [...(this.state()?.events ?? [])].reverse());

  protected readonly time = clock;
  protected readonly when = dateTime;
  protected readonly range = images;
  protected readonly secs = seconds;
  protected readonly program = programName;
  protected readonly beside = besideName;
  protected readonly wedges = wedgesText;
  protected readonly nameOf = (d: Dataset) => fileName(masterKey(d)) || d.dataset_id;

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

  protected steps(job: ProcessingJob) {
    const s = this.state();
    return s ? stepsOf(s, job) : [];
  }

  protected sinceLast(job: ProcessingJob, steps: { at: string }[]): number | null {
    return between(steps.length ? steps[steps.length - 1].at : job.started_at, this.now());
  }

  protected stateLabel(job: ProcessingJob): string {
    if (job.state === 'running') {
      const s = between(job.started_at, this.now());
      return s === null ? 'running' : `running ${seconds(s)}`;
    }
    if (job.cancel_requested && !FINAL_STATES.has(job.state)) return `${job.state}, cancelling`;
    return job.state;
  }

  protected waitsFor(job: ProcessingJob): string | null {
    const s = this.state();
    return s ? waitsForLabel(s, job) : null;
  }

  protected waitingMessage(job: ProcessingJob): string | null {
    const w = job.waiting as { message?: unknown } | null;
    return typeof w?.message === 'string' ? w.message : null;
  }

  /** The job that draws a fit's pictures. */
  protected pictures(job: ProcessingJob): ProcessingJob | null {
    return job.question === 'fit-ligand' ? pictureJobOf(this.state()?.jobs ?? [], job.job_id) : null;
  }

  /** What the hub says of a known structure, for the card of the search that found it. */
  protected known(job: ProcessingJob): KnownStructure | null {
    const k = this.state()?.known;
    return k && k.result_id === job.result_id ? k : null;
  }

  protected usedBy(job: ProcessingJob): string {
    const jobs = this.state()?.jobs ?? [];
    return job.used_by
      .map((id) => jobs.find((j) => j.job_id === id))
      .filter((j) => j && j.question !== PICTURES) // the card speaks of its pictures itself
      .map((j) => programName(j!.pipeline))
      .join(', ');
  }

  protected detail(e: HubEvent): string {
    return describe(e, this.state()?.jobs ?? []);
  }

  private async read(id: string): Promise<void> {
    const mine = ++this.reading;
    this.stop();
    this.state.set(null);
    this.relatives.set(null);
    try {
      // the state, and the events before it, which give the steps already done
      const [{ data, seq }, past] = await Promise.all([
        this.hub.processing(id),
        this.hub.datasetEvents(id),
      ]);
      if (mine !== this.reading) return;
      this.state.set(fromRead(data, seq, past));
      this.error.set(null);
      void this.tasks.run(() => this.readRelatives(data.dataset, mine));
      this.stream = this.openStream({
        after: seq,
        datasetId: id,
        kinds: DATASET_KINDS,
        onLive: (live) => this.mark.live.set(live),
        onEvent: (event) => this.receive(id, event),
      });
    } catch (error) {
      if (mine !== this.reading) return;
      this.error.set(error instanceof Error ? error.message : String(error));
    }
  }

  private async readRelatives(dataset: Dataset, mine: number): Promise<void> {
    const ask = related(dataset);
    if (!ask) return;
    try {
      const { data } = await this.hub.datasets(ask.query);
      if (mine !== this.reading) return;
      this.relatives.set({ title: ask.title, none: ask.none, datasets: ask.pick(data.datasets) });
    } catch {
      // the links stay unshown; the dataset itself is there
    }
  }

  private receive(id: string, event: HubEvent): void {
    this.state.update((s) => (s ? apply(s, event) : s));
    if (event.kind === 'job.finished' && event.job_id) {
      void this.tasks.run(() => this.figures(id, event.job_id as string)); // once
    }
  }

  private async figures(id: string, jobId: string): Promise<void> {
    try {
      const { data } = await this.hub.processing(id);
      const job = data.jobs.find((j) => j.job_id === jobId);
      if (job) this.state.update((s) => (s ? withFigures(s, jobId, job.result, job.inputs, data.known_structure ?? null) : s));
    } catch {
      // the figures stay unshown; the result's link is there
    }
  }

  private stop(): void {
    this.stream?.close();
    this.stream = undefined;
    this.mark.live.set(null);
  }
}

/** An event in a few words, for the dataset's list of events. */
export function describe(e: HubEvent, jobs: ProcessingJob[]): string {
  const b = e as Record<string, unknown>;
  const pipeline = String(b['pipeline'] ?? jobs.find((j) => j.job_id === e.job_id)?.pipeline ?? '');
  switch (e.kind) {
    case 'job.queued':
      return [pipeline, b['standard'] ? '(standard)' : '', b['waits_for'] ? 'waits for another job' : '']
        .filter(Boolean)
        .join(' ');
    case 'job.waiting':
      return `${pipeline}: ${b['message'] ?? b['why'] ?? ''}`;
    case 'job.started':
      return `${pipeline} on ${b['worker'] ?? '?'}, attempt ${b['attempt'] ?? 1}`;
    case 'job.step':
      return `${pipeline}: ${b['step']} ${b['status'] ?? ''}${b['problem'] ? ` (${b['problem']})` : ''}`;
    case 'job.finished':
      return `${pipeline} ${b['outcome']}${b['reason'] ? `: ${b['reason']}` : ''}`;
    case 'job.lost':
      return `${pipeline} lost on ${b['worker'] ?? '?'}${b['requeued'] ? ', queued again' : ''}: ${b['reason'] ?? ''}`;
    default:
      return fileName(b['key'] as string | undefined);
  }
}
