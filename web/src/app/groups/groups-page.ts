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
import { HUB, Session } from '../hub';
import { RECORDS, follow } from '../live/follow';
import { RECORDS_PAGE, together } from '../people/read';
import { DetailsForm } from './details-form';
import { GROUP } from './fields';
import { Search } from './search';
import { Task } from './task';

/** The groups: all of them for staff, who may make one; for anyone else, their own. */
@Component({
  selector: 'r-groups-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, DetailsForm, Search],
  template: `
    <main>
      <div class="hd">
        <h1>{{ staff() ? 'Groups' : 'My groups' }}</h1>
        @if (staff() && !making()) { <button type="button" class="btn main" (click)="making.set(true)">New group</button> }
      </div>
      @if (task.said(); as s) { <p class="note" role="status">{{ s }}</p> }
      @if (making()) {
        <section class="card" aria-label="New group">
          <h2>New group</h2>
          <r-details-form [details]="details" [busy]="task.busy()" word="Make the group" (save)="make($event)" (close)="making.set(false)" />
          @if (task.error(); as e) { <p class="bad" role="alert">{{ e }}</p> }
        </section>
      }
      @if (staff()) { <r-search address="/groups" what="Name or institution" [search]="search()" [retired]="retired()" /> }
      @if (error(); as e) { <p class="note problem" role="alert">Could not read the groups: {{ e }}</p> }
      @if (page(); as p) {
        <section class="card" aria-label="Groups">
          <table class="t">
            <thead><tr><th scope="col">Group</th><th scope="col">Institution</th><th scope="col"></th></tr></thead>
            <tbody>
              @for (g of p.groups; track g.group_id) {
                <tr>
                  <td class="name"><a [routerLink]="['/groups', g.group_id]">{{ g.group_name }}</a></td>
                  <td class="name">{{ g.institution }}</td>
                  <td>
                    @if (p.admin.has(g.group_id)) { <span class="chip run">you are an admin</span> }
                    @if (g.retired) { <span class="chip tag">retired</span> }
                    @else if (g.status === 'INACTIVE') { <span class="chip tag">inactive</span> }
                  </td>
                </tr>
              } @empty {
                <tr><td colspan="3" class="sub">{{ search() ? 'No group is called that.' : staff() ? 'No groups yet.' : 'You are in no group yet. Beamline staff can add you to one.' }}</td></tr>
              }
            </tbody>
          </table>
          <nav class="pager" aria-label="pages of groups">
            @if (before()) { <a routerLink="/groups" [queryParams]="{ before: null }" queryParamsHandling="merge">Newest</a> }
            @if (p.next; as n) { <a routerLink="/groups" [queryParams]="{ before: n }" queryParamsHandling="merge">Older</a> }
          </nav>
        </section>
      } @else if (!error()) { <p class="sub">Reading…</p> }
    </main>
  `,
  styles: `.name { overflow-wrap: anywhere; }`,
})
export class GroupsPage {
  readonly search = input<string | undefined>();
  readonly retired = input<string | undefined>();
  /** Groups after this one, newest first. */
  readonly before = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly router = inject(Router);
  protected readonly staff = inject(Session).staff;
  protected readonly task = new Task();
  protected readonly making = signal(false);
  protected readonly details = GROUP;
  private readonly followed = follow(async () => {
    const { data, seq } = await together(
      this.hub.groups({
        search: this.search(),
        include_retired: !!this.retired(),
        before: this.before(),
        limit: RECORDS_PAGE,
      }),
    );
    const mine = (await this.hub.me()).person?.groups ?? []; // as they are now
    const admin = new Set(mine.filter((g) => g.admin).map((g) => g.group_id));
    return { data: { ...data[0], admin }, seq };
  }, RECORDS);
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
      const { id, waiting } = await this.hub.makeGroup(values);
      made = id;
      waits = waiting.length > 0;
      return waiting;
    });
    if (!done) return;
    this.making.set(false);
    if (!waits) await this.router.navigate(['/groups', made]);
  }
}
