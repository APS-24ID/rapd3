import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';

import type { Fields, User } from '../api/client';
import { HUB, Session } from '../hub';
import { DetailsForm } from './details-form';
import { OWN } from './fields';
import { Task, plainly } from './task';

/** Someone's own name, for them to correct. */
@Component({
  selector: 'r-own-name',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DetailsForm],
  template: `
    @if (user(); as u) {
      <p class="sub">{{ name() }} @if (!editing()) { <button type="button" class="btn small" [disabled]="task.busy()" (click)="open(u)">Change your name</button> }</p>
      @if (editing(); as from) {
        <section class="card" aria-label="Your name">
          <r-details-form [details]="details" [values]="from" [busy]="task.busy()" (save)="save(u, $event)" (close)="editing.set(null)" />
        </section>
      }
      @if (task.error(); as e) { <p class="note problem" role="alert">{{ e }}</p> }
      @if (task.said(); as s) { <p class="note" role="status">{{ s }}</p> }
    }
  `,
  styles: `.small { min-height: 28px; padding: 1px 10px; font-size: 12px; margin-left: 6px; }`,
})
export class OwnName {
  private readonly hub = inject(HUB);
  private readonly session = inject(Session);
  protected readonly task = new Task();
  protected readonly editing = signal<User | null>(null);
  protected readonly details = OWN;
  protected readonly name = computed(() => this.session.person()?.name);
  /** Only where whoever looks is one of rapd3's users: sign-in does not say which yet. */
  protected readonly user = computed(() => {
    const state = this.session.state();
    return state.kind === 'viewing' ? state.person.sub : null;
  });

  protected async open(id: string): Promise<void> {
    this.task.said.set(null);
    try {
      this.editing.set((await this.hub.user(id)).data);
    } catch (e) {
      this.task.error.set(plainly(e));
    }
  }

  protected async save(id: string, changes: Fields): Promise<void> {
    if (Object.keys(changes).length) {
      if (!(await this.task.run('Saved.', () => this.hub.editUser(id, changes)))) return;
      void this.session.check();
    }
    this.editing.set(null);
  }
}
