import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import type { Fields } from '../api/client';
import { HUB } from '../hub';
import { RECORDS, follow } from '../live/follow';
import { RECORDS_PAGE } from '../people/read';
import { DetailsForm } from './details-form';
import { USER } from './fields';
import { Search } from './search';
import { Task } from './task';

/** Everyone rapd3 knows, for staff. */
@Component({
  selector: 'r-users-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, DetailsForm, Search],
  template: `
    <main>
      <div class="hd">
        <h1>Users</h1>
        @if (!making()) { <button type="button" class="btn main" (click)="making.set(true)">New user</button> }
      </div>
      @if (task.said(); as s) { <p class="note" role="status">{{ s }}</p> }
      @if (making()) {
        <section class="card" aria-label="New user">
          <h2>New user</h2>
          <p class="sub">To add someone to a group, new or not, use the group’s page.</p>
          <r-details-form [details]="details" [busy]="task.busy()" word="Make the user" (save)="make($event)" (close)="making.set(false)" />
          @if (task.error(); as e) { <p class="bad" role="alert">{{ e }}</p> }
        </section>
      }
      <r-search address="/users" what="Name or email" [search]="search()" [retired]="retired()" />
      @if (error(); as e) { <p class="note problem" role="alert">Could not read the users: {{ e }}</p> }
      @if (page(); as p) {
        <section class="card" aria-label="Users">
          <table class="t">
            <thead><tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col"></th></tr></thead>
            <tbody>
              @for (u of p.users; track u.user_id) {
                <tr>
                  <td class="name"><a [routerLink]="['/users', u.user_id]">{{ u.user_name }}</a></td>
                  <td class="name">{{ u.email }}</td>
                  <td>
                    @if (u.staff) { <span class="chip run">staff</span> }
                    @if (u.retired) { <span class="chip tag">retired</span> }
                    @else if (u.status !== 'ACTIVE') { <span class="chip warn">{{ u.status.toLowerCase() }}</span> }
                  </td>
                </tr>
              } @empty { <tr><td colspan="3" class="sub">{{ search() ? 'No one by that name or email.' : 'No users yet.' }}</td></tr> }
            </tbody>
          </table>
          <nav class="pager" aria-label="pages of users">
            @if (before()) { <a routerLink="/users" [queryParams]="{ before: null }" queryParamsHandling="merge">Newest</a> }
            @if (p.next; as n) { <a routerLink="/users" [queryParams]="{ before: n }" queryParamsHandling="merge">Older</a> }
          </nav>
        </section>
      } @else if (!error()) { <p class="sub">Reading…</p> }
    </main>
  `,
  styles: `.name { overflow-wrap: anywhere; }`,
})
export class UsersPage {
  readonly search = input<string | undefined>();
  readonly retired = input<string | undefined>();
  /** Users after this one, newest first. */
  readonly before = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly router = inject(Router);
  protected readonly task = new Task();
  protected readonly making = signal(false);
  protected readonly details = USER;
  private readonly followed = follow(
    () =>
      this.hub.users({
        search: this.search(),
        include_retired: !!this.retired(),
        before: this.before(),
        limit: RECORDS_PAGE,
      }),
    RECORDS,
  );
  protected readonly page = this.followed.data;
  protected readonly error = this.followed.error;

  constructor() {
    effect(() => {
      [this.search(), this.retired(), this.before()];
      untracked(() => this.followed.restart());
    });
  }

  protected async make(values: Fields): Promise<void> {
    let made = '';
    let waits = false;
    const done = await this.task.run('Made.', async () => {
      const { id, waiting } = await this.hub.makeUser(values);
      made = id;
      waits = waiting.length > 0;
      return waiting;
    });
    if (!done) return;
    this.making.set(false);
    if (!waits) await this.router.navigate(['/users', made]);
  }
}
