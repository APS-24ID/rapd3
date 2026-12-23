import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { Sample } from '../api/client';
import type { Names } from './read';

const byPlace = new Intl.Collator(undefined, { numeric: true });

/** Samples in the order of their pucks and places, those in no puck last. */
export function inPucks(samples: Sample[]): Sample[] {
  return [...samples].sort(
    (a, b) =>
      Number(!a.puck_name) - Number(!b.puck_name) ||
      byPlace.compare(a.puck_name ?? '', b.puck_name ?? '') ||
      byPlace.compare(a.puck_pos ?? '', b.puck_pos ?? '') ||
      byPlace.compare(a.sample_name, b.sample_name),
  );
}

/** A session's or project's samples, a row each. */
@Component({
  selector: 'r-samples',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  template: `
    <div class="tb">
      <table class="t">
        <thead>
          <tr>
            <th scope="col">Puck</th>
            <th scope="col" class="n">Place</th>
            <th scope="col">Sample</th>
            @if (projects()) { <th scope="col">Project</th> }
            <th scope="col">Status</th>
            <th scope="col" class="hs">Ligand</th>
            <th scope="col" class="hs">Comments</th>
          </tr>
        </thead>
        <tbody>
          @for (s of ordered(); track s.sample_id) {
            <tr>
              <td>{{ s.puck_name }}</td>
              <td class="n">{{ s.puck_pos }}</td>
              <td class="name">{{ s.sample_name }}</td>
              @if (projects(); as names) {
                <td class="name">
                  @if (s.project_id; as id) {
                    <a [routerLink]="['/projects', id]">{{ names.get(id) ?? id }}</a>
                  }
                </td>
              }
              <td>{{ s.status.toLowerCase() }}</td>
              <td class="hs name">{{ s.ligand }}</td>
              <td class="hs name">{{ s.comments.join(' · ') }}</td>
            </tr>
          }
        </tbody>
      </table>
    </div>
  `,
  styles: `
    .name { overflow-wrap: anywhere; }
  `,
})
export class Samples {
  readonly samples = input.required<Sample[]>();
  /** Names of their projects, to show whose each is; none on a project's own page. */
  readonly projects = input<Names | null>(null);
  protected readonly ordered = computed(() => inPucks(this.samples()));
}
