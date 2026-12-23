import { ChangeDetectionStrategy, Component, effect, inject, input, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { fullDate } from '../format';
import { HUB } from '../hub';
import { RECORDS, follow } from '../live/follow';
import { RECORDS_PAGE, groupNames } from './read';

/** Every group's sessions, those made last first, a page at a time. */
@Component({
  selector: 'r-sessions-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  template: `
    <main>
      <div class="hd">
        <h1>Sessions{{ groupName() }}</h1>
        <span class="sub">
          newest first
          @if (group_id()) { · <a routerLink="/sessions">every group’s</a> }
        </span>
      </div>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read the sessions: {{ e }}</p>
      }
      <section class="card" aria-label="Sessions">
        @if (page(); as p) {
          @if (p.sessions.length) {
            <div class="tb">
              <table class="t">
                <thead>
                  <tr>
                    <th scope="col">Session</th>
                    <th scope="col">Group</th>
                    <th scope="col">Beamline</th>
                    <th scope="col">Starts</th>
                    <th scope="col" class="hs">Ends</th>
                    <th scope="col" class="hs">Status</th>
                  </tr>
                </thead>
                <tbody>
                  @for (s of p.sessions; track s.session_id) {
                    <tr>
                      <td><a [routerLink]="['/sessions', s.session_id]">{{ s.session_number ?? 'no number' }}</a></td>
                      <td class="name">
                        <a routerLink="/sessions" [queryParams]="{ group_id: s.group_id }">{{ p.groups.get(s.group_id) ?? s.group_id }}</a>
                      </td>
                      <td>{{ s.beamline }}</td>
                      <td>{{ when(s.start_time) }}</td>
                      <td class="hs">{{ when(s.end_time) }}</td>
                      <td class="hs">{{ s.status.toLowerCase() }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          } @else {
            <p class="sub">No sessions{{ before() ? ' before this one' : ' yet' }}.</p>
          }
          <nav class="pager" aria-label="pages">
            @if (before()) {
              <a routerLink="/sessions" [queryParams]="{ group_id: group_id() }">Newest</a>
            }
            @if (p.next; as n) {
              <a routerLink="/sessions" [queryParams]="{ group_id: group_id(), before: n }">Older</a>
            }
          </nav>
        } @else if (!error()) {
          <p class="sub">Reading…</p>
        }
      </section>
    </main>
  `,
  styles: `
    .name { overflow-wrap: anywhere; }
  `,
})
export class SessionsPage {
  readonly before = input<string | undefined>();
  /** Only this group's. */
  readonly group_id = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly followed = follow(async () => {
    const group = this.group_id();
    const got = await this.hub.sessions({ group_id: group, before: this.before(), limit: RECORDS_PAGE });
    const groups = await groupNames(this.hub, group ? [{ group_id: group }] : got.data.sessions);
    return { data: { ...got.data, groups }, seq: got.seq };
  }, RECORDS);
  protected readonly page = this.followed.data;
  protected readonly error = this.followed.error;
  protected readonly when = fullDate;

  constructor() {
    effect(() => {
      this.before();
      this.group_id();
      untracked(() => this.followed.restart());
    });
  }

  protected groupName(): string {
    const id = this.group_id();
    return id ? ` of ${this.page()?.groups.get(id) ?? id}` : '';
  }
}
