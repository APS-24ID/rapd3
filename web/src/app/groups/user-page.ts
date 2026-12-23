import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import type { Asked, Fields, InGroup, User } from '../api/client';
import { HUB, Session } from '../hub';
import { RECORDS, follow } from '../live/follow';
import { together } from '../people/read';
import { AskedView } from './asked';
import { DetailsForm } from './details-form';
import { ROLES, USER } from './fields';
import { Task } from './task';

/** Someone rapd3 knows, for staff: their details, and their groups. */
@Component({
  selector: 'r-user-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, AskedView, DetailsForm],
  template: `
    <main>
      <div class="crumb"><a routerLink="/users">Users</a></div>
      @if (error(); as e) { <p class="note problem" role="alert">Could not read the user: {{ e }}</p> }
      @if (page(); as p) {
        <h1>{{ p.user.user_name }} @if (p.user.retired) { <span class="chip tag">retired</span> }</h1>
        <r-asked [changes]="p.asked" (ended)="reread()" />
        @if (task.error(); as e) { <p class="note problem" role="alert">{{ e }}</p> }
        @if (task.said(); as s) { <p class="note" role="status">{{ s }}</p> }
        <div class="g2">
          <section class="card" aria-label="About">
            <div class="hd">
              <h2>About</h2>
              @if (!editing()) { <button type="button" class="btn" (click)="editing.set(p.user)">Edit</button> }
            </div>
            @if (editing(); as from) {
              <r-details-form [details]="details" [values]="from" [busy]="task.busy()" (save)="save($event)" (close)="editing.set(null)" />
            } @else {
              <dl class="kv">
                <dt>Email</dt><dd>{{ p.user.email ?? '–' }}</dd>
                <dt>Short name</dt><dd>{{ p.user.short_name ?? '–' }}</dd>
                <dt>Status</dt><dd>{{ p.user.status.toLowerCase() }}</dd>
                <dt>Beamline staff</dt><dd>{{ p.user.staff ? 'yes' : 'no' }}</dd>
              </dl>
              @if (!itself()) {
                <p class="end">
                  @if (p.user.retired) {
                    <button type="button" class="btn" [disabled]="task.busy()" (click)="retire(false)">Bring them back</button>
                  } @else if (!retiring()) {
                    <button type="button" class="btn" (click)="retiring.set(true)">Retire this user</button>
                  } @else {
                    <span>They will no longer be let in, and no longer show in their groups. Nothing is deleted.</span>
                    <button type="button" class="btn main" [disabled]="task.busy()" (click)="retire(true)">Retire</button>
                    <button type="button" class="btn" (click)="retiring.set(false)">Cancel</button>
                  }
                </p>
              }
            }
          </section>
          <section class="card" aria-label="Groups">
            <h2>Groups</h2>
            <ul class="plain">
              @for (g of p.groups; track g.group_id) {
                <li><a [routerLink]="['/groups', g.group_id]">{{ g.group_name }}</a>&ngsp;@for (r of said(g); track r) { <span class="chip tag">{{ r }}</span> }</li>
              } @empty { <li class="sub">In no group.</li> }
            </ul>
            <p class="sub">Add them to a group, or remove them, on the group’s page.</p>
          </section>
        </div>
      } @else if (!error()) { <p class="sub">Reading…</p> }
    </main>
  `,
  styles: `
    h1, dd, li { overflow-wrap: anywhere; }
    .end { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 14px 0 0; }
  `,
})
export class UserPage {
  readonly id = input.required<string>();

  private readonly hub = inject(HUB);
  private readonly session = inject(Session);
  protected readonly task = new Task(true);
  protected readonly editing = signal<User | null>(null);
  protected readonly retiring = signal(false);
  protected readonly itself = computed(() => this.session.person()?.sub === this.id());
  protected readonly details = USER;
  private readonly followed = follow(async () => {
    const id = this.id();
    const { data, seq } = await together<[User, InGroup[], Asked[]]>(
      this.hub.user(id),
      this.hub.groupsOf(id),
      this.hub.changeRequests({ record_id: id }),
    );
    return { data: { user: data[0], groups: data[1], asked: data[2] }, seq };
  }, RECORDS);
  protected readonly page = computed(() => {
    const got = this.followed.data();
    return got?.user.user_id === this.id() ? got : null;
  });
  protected readonly error = this.followed.error;

  constructor() {
    effect(() => {
      this.id();
      untracked(() => {
        this.editing.set(null);
        this.retiring.set(false);
        this.followed.restart();
      });
    });
  }

  protected said(g: InGroup): string[] {
    return ROLES.filter((r) => g.roles.includes(r.role)).map((r) => r.label);
  }

  protected reread(): void {
    this.followed.restart();
  }

  protected async save(changes: Fields): Promise<void> {
    if (Object.keys(changes).length) {
      if (!(await this.task.run('Saved.', () => this.hub.editUser(this.id(), changes)))) return;
      this.reread();
      if (this.itself()) void this.session.check();
    }
    this.editing.set(null);
  }

  protected async retire(out: boolean): Promise<void> {
    const [said, what] = out ? ['Retired.', 'retire' as const] : ['They are back.', 'restore' as const];
    await this.task.run(said, () => this.hub[what]('user', this.id()));
    this.retiring.set(false);
    this.reread();
  }
}
