import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  PendingTasks,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { ActivatedRoute } from '@angular/router';

import { type ProcessingJob, type ResultDocument, resultFile } from '../api/client';
import { HUB, OPEN_STREAM } from '../hub';
import type { EventStream } from '../live/stream';
import { programName } from '../ui/programs';
import type { Block } from './blocks';
import type { ResultFiles } from './files';
import { type ImageBlock, Images } from './images';

/** The question of a job that draws pictures of another job's fit. */
export const PICTURES = 'picture-fit';
const FINAL = new Set(['succeeded', 'negative', 'failed', 'cancelled', 'lost']);

/** The job that draws a fit's pictures: the newest that takes the fit's result and was not cancelled. */
export function pictureJobOf(jobs: ProcessingJob[], fit: string): ProcessingJob | null {
  return (
    jobs
      .filter(
        (j) =>
          j.question === PICTURES &&
          j.state !== 'cancelled' &&
          (j.inputs ?? []).some((i) => i['kind'] === 'result' && i['job_id'] === fit),
      )
      .at(-1) ?? null
  );
}

/** "3 more could not be drawn.", from a `picture-fit/1` summary; empty when all were. */
export function notDrawn(summary: Record<string, unknown> | undefined): string {
  const n = summary?.['not_drawn'];
  return typeof n === 'number' && n > 0 ? `${n} more could not be drawn.` : '';
}

/**
 * A fit's pictures, which a job of its own draws after it. They come from that job's
 * result; while it is still at work the page says so and waits for it.
 */
@Component({
  selector: 'r-fit-pictures',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [Images],
  template: `
    @if (images().length) {
      <r-images [blocks]="images()" [files]="files()" [heading]="heading()">
        @if (missing(); as m) { <p class="sub" style="margin: 8px 0 0">{{ m }}</p> }
      </r-images>
    } @else if (said(); as s) {
      <section class="card" [attr.aria-label]="heading()">
        <h2>{{ heading() }}</h2>
        <p class="sub" style="margin: 0" role="status">{{ s }}</p>
      </section>
    }
  `,
})
export class FitPictures {
  readonly dataset = input.required<string>();
  /** The fit's job. */
  readonly job = input.required<string>();
  readonly pipeline = input.required<string>();

  private readonly hub = inject(HUB);
  private readonly openStream = inject(OPEN_STREAM);
  private readonly tasks = inject(PendingTasks);
  private readonly fragment = inject(ActivatedRoute).snapshot.fragment;
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private stream?: EventStream;
  private reading = 0;

  private readonly drawing = signal<ProcessingJob | null>(null);
  private readonly drawn = signal<ResultDocument | null>(null);

  protected readonly heading = computed(() => `${programName(this.pipeline())}’s pictures`);
  protected readonly images = computed(() =>
    ((this.drawn()?.blocks ?? []) as unknown as Block[]).filter((b): b is ImageBlock => b.type === 'image'),
  );
  protected readonly files = computed(() => {
    const d = this.drawn();
    return d ? filesOf(d, (name) => this.hub.resultText(d.result_id, name)) : null;
  });
  protected readonly missing = computed(() => notDrawn(this.drawn()?.summary));
  protected readonly said = computed(() => {
    const job = this.drawing();
    if (!job) return '';
    if (!FINAL.has(job.state)) return 'The pictures are being drawn. They appear here when they are ready.';
    return job.state === 'succeeded' ? '' : 'The pictures could not be drawn.';
  });

  constructor() {
    effect(() => {
      const [dataset, job] = [this.dataset(), this.job()];
      untracked(() => {
        this.drawing.set(null);
        this.drawn.set(null);
        void this.tasks.run(() => this.read(dataset, job));
      });
    });
    inject(DestroyRef).onDestroy(() => {
      this.reading++;
      this.stream?.close();
    });
  }

  private async read(dataset: string, fit: string): Promise<void> {
    const mine = ++this.reading;
    this.stream?.close();
    try {
      const { data, seq } = await this.hub.processing(dataset);
      if (mine !== this.reading) return;
      const job = pictureJobOf(data.jobs, fit);
      this.drawing.set(job);
      if (!job) return;
      if (job.result_id && job.state === 'succeeded') {
        const drawn = await this.hub.result(job.result_id);
        if (mine !== this.reading) return;
        this.drawn.set(drawn);
        if (this.fragment === 'pictures') setTimeout(() => this.host.scrollIntoView?.());
      } else if (!FINAL.has(job.state)) {
        this.stream = this.openStream({
          after: seq,
          datasetId: dataset,
          kinds: ['job.finished', 'job.lost'],
          onEvent: (event) => {
            if (event.job_id === job.job_id) void this.tasks.run(() => this.read(dataset, fit));
          },
        });
      }
    } catch {
      // the fit itself is there; its pictures stay unshown
    }
  }
}

/** A result's files, as its page reads them. */
export function filesOf(doc: ResultDocument, text: (name: string) => Promise<string>): ResultFiles {
  return { files: doc.files, href: (name) => resultFile(doc.result_id, name), text };
}
