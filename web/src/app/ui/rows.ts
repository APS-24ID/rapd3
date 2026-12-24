import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { Dataset, JobPlace, Processing, ProcessingJob } from '../api/client';
import { masterKey } from '../datasets/datasets-state';
import { count, dateTime, fileName, fixed } from '../format';
import { StateChip } from './state-chip';

/** One pipeline's work on a dataset: the job that stands for it, and how many others. */
export interface Link {
  pipeline: string;
  state: string;
  label: string;
  resultId: string | null;
  others: number;
}

/** A dataset's name on a page: its file's, without the folders. */
export function nameOf(d: Dataset): string {
  return fileName(masterKey(d)) || d.dataset_id;
}

/** Why no worker has taken a job, as the hub put it. */
export function waitingFor(p: JobPlace): string | null {
  const message = (p.job.waiting as { message?: unknown } | null)?.message;
  return typeof message === 'string' ? message : null;
}

/** How many images it holds: as collected, or the range given with it. */
export function imagesOf(d: Dataset): number | null {
  if (d.wedges?.length) return d.wedges.reduce((sum, w) => sum + w.images, 0);
  return d.first != null && d.last != null ? d.last - d.first + 1 : null;
}

/**
 * Each pipeline's latest job, in the order the pipelines first ran. One that runs comes
 * before a later one still queued. A job cancelled is
 * passed over for one before it that was not: it says nothing of the data.
 */
export function chain(jobs: ProcessingJob[]): { link: Link; job: ProcessingJob }[] {
  const of = new Map<string, ProcessingJob[]>();
  for (const j of jobs) of.set(j.pipeline, [...(of.get(j.pipeline) ?? []), j]);
  return [...of].map(([pipeline, all]) => {
    const job =
      all.filter((j) => j.state === 'running').at(-1) ??
      all.filter((j) => j.state !== 'cancelled').at(-1) ??
      all[all.length - 1];
    const step = job.state === 'running' && job.step ? `, after ${job.step}` : '';
    return {
      job,
      link: {
        pipeline,
        state: job.state,
        label: `${pipeline} ${job.state}${step}`,
        resultId: job.result?.result_id ?? null,
        others: all.length - 1,
      },
    };
  });
}

/** What the processing says of a dataset so far, in a few words for each pipeline. */
export function findings(jobs: ProcessingJob[]): string[] {
  // Integrations a rule ran for comparison say the same again: their page sets them out.
  const answered = jobs.some((j) => j.question === 'reduce' && j.standard && j.result);
  const beside = (j: ProcessingJob) =>
    answered && j.question === 'reduce' && !j.standard && j.requester?.['kind'] === 'rule';
  return chain(jobs.filter((j) => !beside(j)))
    .map(({ job }) => said(job))
    .filter(Boolean);
}

function said(job: ProcessingJob): string {
  const r = job.result;
  if (r?.superseded_by) return 'its result was wrong';
  if (r?.outcome === 'negative') return r.negative_message ?? r.negative_reason ?? 'negative';
  if (r) {
    return [
      r.space_group,
      r.d_high != null ? `${fixed(r.d_high, 2)} Å` : '',
      r.percent_possible != null ? `${fixed(r.percent_possible, 1)}% complete` : '',
      r.lattice ? `lattice ${r.lattice}` : '',
      r.r_free != null ? `R-free ${fixed(r.r_free, 3)}` : '',
    ]
      .filter(Boolean)
      .join(' · ');
  }
  if (job.state === 'failed' || job.state === 'lost') return job.reason ?? '';
  if (job.state === 'running') {
    const symmetry = job.partial?.['cell_symmetry'] as { space_group?: { symbol?: string } } | undefined;
    const symbol = symmetry?.space_group?.symbol;
    return symbol ? `${symbol} so far` : '';
  }
  return '';
}

/** Datasets with their processing, a row each (web design, 5.3). */
@Component({
  selector: 'r-rows',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, StateChip],
  template: `
    <div class="tb">
      <table class="t">
        <thead>
          <tr>
            <th scope="col">Collected</th>
            <th scope="col">Dataset</th>
            @if (beamlines()) { <th scope="col" class="hs">Beamline</th> }
            @if (!narrow()) { <th scope="col" class="n hs">Images</th> }
            <th scope="col">Processing</th>
          </tr>
        </thead>
        <tbody>
          @for (r of rows(); track r.dataset.dataset_id) {
            <tr>
              <td class="mono when">{{ when(r.dataset.created) }}</td>
              <td class="name">
                <a [routerLink]="['/datasets', r.dataset.dataset_id]">{{ r.name }}</a>
                @if (r.sample) { <span class="sub">{{ r.sample }}</span> }
                @if (r.dataset.kind === 'snapshot') { <span class="chip tag">snapshot</span> }
                @if (r.dataset.state !== 'complete') { <r-state [state]="r.dataset.state" /> }
              </td>
              @if (beamlines()) { <td class="hs">{{ r.dataset.beamline }}</td> }
              @if (!narrow()) { <td class="n hs">{{ r.images }}</td> }
              <td>
                <div class="chain">
                  @for (l of r.chain; track l.pipeline) {
                    @if (l.resultId) {
                      <a [routerLink]="['/results', l.resultId]"><r-state [state]="l.state" [label]="l.label" /></a>
                    } @else {
                      <r-state [state]="l.state" [label]="l.label" />
                    }
                    @if (l.others) { <span class="sub" title="other runs of {{ l.pipeline }}">+{{ l.others }}</span> }
                  } @empty {
                    <span class="sub">no processing</span>
                  }
                </div>
                @for (f of r.findings; track $index) { <div class="found" [title]="f">{{ f }}</div> }
              </td>
            </tr>
          }
        </tbody>
      </table>
    </div>
  `,
  styles: `
    .when { white-space: nowrap; }
    .name { overflow-wrap: anywhere; min-width: 110px; }
    .name r-state { margin-left: 6px; }
    .name .sub { margin-left: 6px; }
    .chain { display: flex; flex-wrap: wrap; gap: 4px 6px; align-items: center; }
    .chain r-state { min-width: 0; --chip-wrap: normal; }
    .chain a:hover { text-decoration: none; filter: brightness(1.15); }
    .found { margin-top: 4px; overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  `,
})
export class Rows {
  readonly datasets = input.required<Processing[]>();
  /** Whether to say which beamline each is from. */
  readonly beamlines = input(false);
  /** For a card beside others: without the images. */
  readonly narrow = input(false);
  /** Names of samples by id, to say which each dataset is of. */
  readonly samples = input<ReadonlyMap<string, string>>(new Map());

  protected readonly when = dateTime;
  protected readonly rows = computed(() =>
    this.datasets().map((p) => ({
      dataset: p.dataset,
      name: nameOf(p.dataset),
      sample: this.samples().get(p.dataset.sample_id ?? ''),
      images: count(imagesOf(p.dataset)),
      chain: chain(p.jobs).map((c) => c.link),
      findings: findings(p.jobs),
    })),
  );
}
