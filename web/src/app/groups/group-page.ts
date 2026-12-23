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

import type { Asked, Fields, Group, Member } from '../api/client';
import { HUB, Session } from '../hub';
import { RECORDS, follow } from '../live/follow';
import { together } from '../people/read';
import { AskedView } from './asked';
import { DetailsForm } from './details-form';
import { GROUP, GROUP_ADMINS } from './fields';
import { Members } from './members';
import { Task } from './task';

/** A group: who is in it and what it is, to change for its admins and staff. */
@Component({
  selector: 'r-group-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, AskedView, DetailsForm, Members],
  template: `
    <main>
      <div class="crumb"><a routerLink="/groups">{{ staff() ? 'Groups' : 'My groups' }}</a></div>
      @if (error(); as e) { <p class="note problem" role="alert">Could not read the group: {{ e }}</p> }
      @if (page(); as p) {
        <div class="hd">
          <h1>{{ p.group.group_name }} @if (p.group.retired) { <span class="chip tag">retired</span> }</h1>
          <span class="links">
            <a [routerLink]="['/groups', id(), 'samples']">Samples</a>
            <a routerLink="/sessions" [queryParams]="{ group_id: id() }">Sessions</a>
            <a routerLink="/projects" [queryParams]="{ group_id: id() }">Projects</a>
          </span>
        </div>
        <r-asked [changes]="asked()" [may]="manages()" (ended)="reread()" />
        @if (task.error(); as e) { <p class="note problem" role="alert">{{ e }}</p> }
        @if (task.said(); as s) { <p class="note" role="status">{{ s }}</p> }
        <section class="card" aria-label="Members">
          <h2>Members</h2>
          @if (p.members; as members) {
            <r-members [group]="id()" [members]="members" [manages]="manages()" [closed]="!!p.group.retired" (changed)="reread()" />
          } @else {
            <p class="sub">People are shown only where rapd3 knows who asks, and this rapd3 has no sign-in yet.</p>
          }
        </section>
        <section class="card" aria-label="About">
          <div class="hd">
            <h2>About</h2>
            @if (manages() && !editing()) { <button type="button" class="btn" (click)="editing.set(p.group)">Edit</button> }
          </div>
          @if (editing(); as from) {
            <r-details-form [details]="details()" [values]="from" [busy]="task.busy()" (save)="save($event)" (close)="editing.set(null)" />
          } @else {
            <dl class="kv">
              @for (f of facts(p.group); track f[0]) { <dt>{{ f[0] }}</dt><dd>{{ f[1] }}</dd> }
            </dl>
          }
          @if (staff() && !editing()) {
            <p class="end">
              @if (p.group.retired) {
                <button type="button" class="btn" [disabled]="task.busy()" (click)="retire(false)">Bring it back into use</button>
              } @else if (!retiring()) {
                <button type="button" class="btn" (click)="retiring.set(true)">Retire this group</button>
              } @else {
                <span>Its members will no longer see it or its work. Nothing is deleted, and it can be brought back.</span>
                <button type="button" class="btn main" [disabled]="task.busy()" (click)="retire(true)">Retire</button>
                <button type="button" class="btn" (click)="retiring.set(false)">Cancel</button>
              }
            </p>
          }
        </section>
      } @else if (!error()) { <p class="sub">Reading…</p> }
    </main>
  `,
  styles: `
    .links { display: flex; gap: 14px; } h1, dd { overflow-wrap: anywhere; }
    .end { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 14px 0 0; }
  `,
})
export class GroupPage {
  readonly id = input.required<string>();

  private readonly hub = inject(HUB);
  private readonly session = inject(Session);
  protected readonly staff = this.session.staff;
  protected readonly task = new Task(true);
  /** The group as it was when someone began to change it. */
  protected readonly editing = signal<Group | null>(null);
  protected readonly retiring = signal(false);
  private readonly followed = follow(async () => {
    const id = this.id();
    const { data, seq } = await together<[Group, Asked[]]>(
      this.hub.group(id),
      this.hub.changeRequests({ group_id: id }),
    );
    // A hub that knows no one shows no one
    const members: Member[] | null = this.session.person() ? (await this.hub.members(id)).data : null;
    return { data: { group: data[0], asked: data[1], members }, seq };
  }, RECORDS);
  protected readonly page = computed(() => {
    const got = this.followed.data();
    return got?.group.group_id === this.id() ? got : null;
  });
  protected readonly error = this.followed.error;
  /** By the members as they are now, since that may have changed since the page was opened. */
  protected readonly manages = computed(() => {
    const me = this.page()?.members?.find((m) => m.user_id === this.session.person()?.sub);
    return this.staff() || !!me?.roles.includes('admin');
  });
  protected readonly details = computed(() => (this.staff() ? GROUP : GROUP_ADMINS));
  /** Samples and projects have their own page to say this on. */
  protected readonly asked = computed(() =>
    (this.page()?.asked ?? []).filter((c) => !['sample', 'project'].includes(c.record)),
  );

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

  protected facts(g: Group): [string, string][] {
    return GROUP.filter((d) => d.field !== 'group_name').map((d) => [
      d.label,
      String((g as unknown as Fields)[d.field] ?? '–').replace(/^(IN)?ACTIVE$/, (s) => s.toLowerCase()),
    ]);
  }

  protected reread(): void {
    this.followed.restart();
  }

  protected async save(changes: Fields): Promise<void> {
    if (Object.keys(changes).length) {
      if (!(await this.task.run('Saved.', () => this.hub.editGroup(this.id(), changes)))) return;
      this.reread();
    }
    this.editing.set(null);
  }

  protected async retire(out: boolean): Promise<void> {
    const [said, what] = out ? ['Retired.', 'retire' as const] : ['It is in use again.', 'restore' as const];
    await this.task.run(said, () => this.hub[what]('group', this.id()));
    this.retiring.set(false);
    this.reread();
  }
}
