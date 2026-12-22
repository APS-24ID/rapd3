import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  effect,
  PendingTasks,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import type { Dataset } from '../api/client';
import { dateTime, fileName, images } from '../format';
import { HUB, LiveMark, OPEN_STREAM } from '../hub';
import type { EventStream } from '../live/stream';
import { StateChip } from '../ui/state-chip';
import { LIST_KINDS, PAGE_SIZE, applyToList, masterKey } from './datasets-state';

@Component({
  selector: 'r-datasets-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, StateChip],
  template: `
    <main>
      <div class="hd">
        <h1>Recent datasets</h1>
        <span class="sub">newest first</span>
      </div>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read the datasets: {{ e }}</p>
      }
      <section class="card">
        @if (datasets(); as list) {
          @if (list.length === 0) {
            <p class="sub">No datasets{{ before() ? ' before this one' : ' yet' }}.</p>
          } @else {
            <div class="tb">
              <table class="t">
                <thead>
                  <tr>
                    <th>Collected</th>
                    <th>Master file</th>
                    <th class="n">Images</th>
                    <th>State</th>
                    <th class="hs">Source</th>
                  </tr>
                </thead>
                <tbody>
                  @for (d of list; track d.dataset_id) {
                    <tr>
                      <td class="mono">{{ when(d.created) }}</td>
                      <td>
                        <a [routerLink]="['/datasets', d.dataset_id]">{{ name(d) }}</a>
                        @if (d.kind === 'snapshot') {
                          <span class="chip tag">snapshot</span>
                        }
                      </td>
                      <td class="n">{{ range(d.first, d.last) }}</td>
                      <td><r-state [state]="d.state" /></td>
                      <td class="hs sub">{{ d.source ?? '' }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          }
        } @else if (!error()) {
          <p class="sub">Reading…</p>
        }
        <nav class="pager" aria-label="pages">
          @if (before()) {
            <a routerLink="/">Newest</a>
          }
          @if (next(); as n) {
            <a routerLink="/" [queryParams]="{ before: n }">Older</a>
          }
        </nav>
      </section>
    </main>
  `,
})
export class DatasetsPage {
  /** The page: datasets after this one, newest first (the hub's `before`). */
  readonly before = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly openStream = inject(OPEN_STREAM);
  private readonly mark = inject(LiveMark);
  private readonly tasks = inject(PendingTasks);
  private stream?: EventStream;
  private reading = 0;

  protected readonly datasets = signal<Dataset[] | null>(null);
  protected readonly next = signal<string | null>(null);
  protected readonly error = signal<string | null>(null);

  protected readonly when = dateTime;
  protected readonly range = images;
  protected readonly name = (d: Dataset) => fileName(masterKey(d)) || d.dataset_id;

  constructor() {
    effect(() => {
      const before = this.before();
      untracked(() => void this.tasks.run(() => this.read(before)));
    });
    inject(DestroyRef).onDestroy(() => this.stop());
  }

  private async read(before: string | undefined): Promise<void> {
    const mine = ++this.reading;
    this.stop();
    try {
      const { data, seq } = await this.hub.datasets({ before, limit: PAGE_SIZE });
      if (mine !== this.reading) return;
      this.datasets.set(data.datasets);
      this.next.set(data.next);
      this.error.set(null);
      this.stream = this.openStream({
        after: seq,
        kinds: LIST_KINDS,
        onLive: (live) => this.mark.live.set(live),
        onEvent: (event) => {
          const change = applyToList(this.datasets() ?? [], event);
          if (change.unknown && !before) {
            void this.tasks.run(() => this.read(before)); // a newer dataset: read again
          } else {
            this.datasets.set(change.datasets);
          }
        },
      });
    } catch (error) {
      if (mine !== this.reading) return;
      this.error.set(error instanceof Error ? error.message : String(error));
    }
  }

  private stop(): void {
    this.stream?.close();
    this.stream = undefined;
    this.mark.live.set(null);
  }
}
