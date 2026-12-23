import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  untracked,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { HUB, Session } from '../hub';
import { RECORDS, follow } from '../live/follow';
import { RECORDS_PAGE } from '../people/read';

/** Whose samples: the groups to choose from. Someone in one group goes straight to it. */
@Component({
  selector: 'r-samples-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  template: `
    <main>
      <h1>Samples</h1>
      <p class="sub">Choose a group to see its pucks, fill one, or upload a sample sheet.</p>
      @if (error(); as e) { <p class="note problem" role="alert">Could not read the groups: {{ e }}</p> }
      @if (page(); as p) {
        <section class="card" aria-label="Groups">
          <ul class="plain">
            @for (g of p.groups; track g.group_id) {
              <li><a [routerLink]="['/groups', g.group_id, 'samples']">{{ g.group_name }}</a>&ngsp;<span class="sub">{{ g.institution }}</span></li>
            } @empty { <li class="sub">No groups yet.</li> }
          </ul>
          <nav class="pager" aria-label="pages of groups">
            @if (before()) { <a routerLink="/samples">Newest</a> }
            @if (p.next; as n) { <a routerLink="/samples" [queryParams]="{ before: n }">Older</a> }
          </nav>
        </section>
      } @else if (!error()) { <p class="sub">Reading…</p> }
    </main>
  `,
})
export class SamplesPage {
  /** Groups after this one, newest first. */
  readonly before = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly router = inject(Router);
  private readonly session = inject(Session);
  private readonly followed = follow(
    () => this.hub.groups({ before: this.before(), limit: RECORDS_PAGE }),
    RECORDS,
  );
  protected readonly page = computed(() => this.followed.data());
  protected readonly error = this.followed.error;

  constructor() {
    effect(() => {
      this.before();
      untracked(() => this.followed.restart());
    });
    effect(() => {
      const mine = this.session.staff() ? [] : (this.session.person()?.groups ?? []);
      if (mine.length !== 1) return;
      void this.router.navigate(['/groups', mine[0].group_id, 'samples'], { replaceUrl: true });
    });
  }
}
