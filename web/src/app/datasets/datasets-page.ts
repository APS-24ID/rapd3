import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  input,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { HUB } from '../hub';
import { follow } from '../live/follow';
import { Rows } from '../ui/rows';
import { PAGE_SIZE } from './datasets-state';

/** Every dataset with its processing, newest first, a page at a time. */
@Component({
  selector: 'r-datasets-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Rows],
  template: `
    <main>
      <div class="hd">
        <h1>{{ beamline() ? 'Datasets of beamline ' + beamline() : 'Datasets' }}</h1>
        <span class="sub">
          newest first
          @if (beamline()) { · <a routerLink="/datasets">every beamline’s</a> }
        </span>
      </div>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read the datasets: {{ e }}</p>
      }
      <section class="card" aria-label="Datasets">
        @if (page(); as p) {
          @if (p.datasets.length) {
            <r-rows [datasets]="p.datasets" [beamlines]="!beamline()" />
          } @else {
            <p class="sub">No datasets{{ before() ? ' before this one' : ' yet' }}.</p>
          }
          <nav class="pager" aria-label="pages">
            @if (before()) {
              <a routerLink="/datasets" [queryParams]="{ beamline: beamline() }">Newest</a>
            }
            @if (p.next; as n) {
              <a routerLink="/datasets" [queryParams]="{ beamline: beamline(), before: n }">Older</a>
            }
          </nav>
        } @else if (!error()) {
          <p class="sub">Reading…</p>
        }
      </section>
    </main>
  `,
})
export class DatasetsPage {
  /** The page: datasets after this one, newest first (the hub's `before`). */
  readonly before = input<string | undefined>();
  /** Only this beamline's. */
  readonly beamline = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly followed = follow(() =>
    this.hub.processingPage({ before: this.before(), beamline: this.beamline(), limit: PAGE_SIZE }),
  );
  protected readonly page = this.followed.data;
  protected readonly error = this.followed.error;

  constructor() {
    effect(() => {
      this.before();
      this.beamline();
      untracked(() => this.followed.restart());
    });
  }
}
