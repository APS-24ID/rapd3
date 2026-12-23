import { ChangeDetectionStrategy, Component, computed, inject, input, output } from '@angular/core';

import type { Asked } from '../api/client';
import { dateTime } from '../format';
import { HUB } from '../hub';
import { Task } from './task';

const WORDS: Record<string, string> = {
  user_name: 'name',
  group_name: 'name',
  project_name: 'name',
  sample_name: 'name',
  inst_short: 'institution’s short name',
  puck_name: 'puck',
  puck_pos: 'position',
};
/** What a change does, in words. */
export function wanted(c: Asked): string {
  const name = c.name ?? '';
  const who = c.record === 'membership';
  if (c.action === 'make') return who ? `add ${name} to the group` : `make the ${c.record} ${name}`;
  if (c.action === 'retire') {
    return who ? `take ${name} out of the group` : `retire the ${c.record} ${name}`;
  }
  if (c.action === 'restore') {
    return who ? `add ${name} to the group again` : `bring back the ${c.record} ${name}`;
  }
  const fields = c.fields.map((f) => WORDS[f] ?? f.replaceAll('_', ' ')).join(', ');
  return who ? `change what ${name} is in the group` : `change the ${c.record} ${name}: ${fields}`;
}

/** Changes asked of the system the records live in: those that wait, and those refused. */
@Component({
  selector: 'r-asked',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (task.error(); as e) { <p class="note problem" role="alert">{{ e }}</p> }
    @if (refused().length) {
      <section class="note" aria-label="Refused changes">
        @for (c of refused(); track c.change_id) {
          <p>
            <span><b class="bad">{{ c.system }} refused</b> to {{ words(c) }}: {{ c.reason ?? 'no reason given' }}</span>
            @if (may()) { <button type="button" class="btn small" [disabled]="task.busy()" (click)="end([c])">Dismiss</button> }
          </p>
        }
        @if (may() && refused().length > 1) {
          <button type="button" class="btn small" [disabled]="task.busy()" (click)="end(refused())">Dismiss all</button>
        }
      </section>
    }
    @if (waiting().length) {
      <details class="note" [open]="waiting().length < 4">
        <summary><b class="run">Waiting for {{ waiting()[0].system }}</b> · {{ waiting().length }} {{ waiting().length === 1 ? 'change' : 'changes' }}</summary>
        @for (c of waiting(); track c.change_id) {
          <p>
            <span>To {{ words(c) }} <span class="sub">· asked {{ when(c.at) }}{{ c.by['name'] ? ' by ' + c.by['name'] : '' }}</span></span>
            @if (may()) { <button type="button" class="btn small" [disabled]="task.busy()" (click)="end([c])">Withdraw</button> }
          </p>
        }
        @if (may() && waiting().length > 1) {
          <button type="button" class="btn small" [disabled]="task.busy()" (click)="end(waiting())">Withdraw all</button>
        }
      </details>
    }
  `,
  styles: `
    p { display: flex; flex-wrap: wrap; gap: 6px 12px; align-items: baseline; justify-content: space-between; margin: 4px 0; }
    p > span { overflow-wrap: anywhere; } summary { cursor: pointer; }
    .small { min-height: 28px; padding: 1px 10px; font-size: 12px; }
  `,
})
export class AskedView {
  readonly changes = input.required<Asked[]>();
  /** Whether whoever looks may withdraw and dismiss them. */
  readonly may = input(true);
  /** One was withdrawn or dismissed. */
  readonly ended = output<void>();

  private readonly hub = inject(HUB);
  protected readonly task = new Task();
  protected readonly waiting = computed(() => this.changes().filter((c) => c.state === 'waiting'));
  protected readonly refused = computed(() => this.changes().filter((c) => c.state === 'refused'));
  protected readonly words = wanted;
  protected readonly when = dateTime;

  protected async end(changes: Asked[]): Promise<void> {
    await this.task.run('', async () => {
      // Last asked first: what was asked for with it may depend on one before
      for (const c of changes) {
        await (c.state === 'waiting' ? this.hub.withdraw(c.change_id) : this.hub.dismiss(c.change_id));
      }
      return [];
    });
    this.ended.emit();
  }
}
