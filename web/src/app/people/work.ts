import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Rows } from '../ui/rows';
import type { Names, Work } from './read';
import { Samples } from './samples';

/** The datasets and samples of a session or a project. */
@Component({
  selector: 'r-work',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Rows, Samples],
  template: `
    <section class="card" aria-label="Datasets">
      <h2>Datasets</h2>
      @if (work().datasets.length) {
        <r-rows [datasets]="work().datasets" [beamlines]="beamlines()" [samples]="names()" />
      } @else {
        <p class="sub">No datasets{{ before() ? ' before this one' : ' yet' }}.</p>
      }
      <nav class="pager" aria-label="pages of datasets">
        @if (before()) { <a [routerLink]="address()" [queryParams]="query()">Newest</a> }
        @if (work().next; as n) { <a [routerLink]="address()" [queryParams]="{ before: n, view: query().view }">Older</a> }
      </nav>
    </section>
    <section class="card" aria-label="Samples">
      <h2>Samples</h2>
      @if (work().samples.length) {
        <r-samples [samples]="work().samples" [projects]="projects()" />
        @if (work().moreSamples) {
          <p class="sub">The newest {{ work().samples.length }} are shown; there are more.</p>
        }
      } @else {
        <p class="sub">No samples yet.</p>
      }
    </section>
  `,
})
export class WorkView {
  readonly work = input.required<Work>();
  /** The page's own address, for its pages of datasets. */
  readonly address = input.required<string[]>();
  /** Which of the page's views this is, kept in those addresses. */
  readonly query = input<{ view?: string }>({});
  readonly before = input<string | undefined>();
  readonly beamlines = input(false);
  readonly projects = input<Names | null>(null);
  protected readonly names = computed(
    () => new Map(this.work().samples.map((s) => [s.sample_id, s.sample_name])),
  );
}
