import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

/** A state by word and colour, never colour alone (web design, section 9). */
const LOOK: Record<string, string> = {
  queued: 'q',
  running: 'run',
  succeeded: 'ok',
  negative: 'warn',
  failed: 'bad',
  cancelled: 'q',
  lost: 'warn',
  anticipated: 'q',
  collecting: 'run',
  complete: 'ok',
  aborted: 'warn',
  withdrawn: 'q',
  // what runs where
  up: 'ok',
  idle: 'ok',
  busy: 'run',
  offline: 'bad',
  warning: 'warn',
  silent: 'bad',
  down: 'bad',
  unknown: 'q',
  primary: 'ok',
  secondary: 'ok',
  'in use': 'ok',
  'not reached': 'warn',
};

@Component({
  selector: 'r-state',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `<span class="chip" [class]="look()">{{ label() || state() }}</span>`,
})
export class StateChip {
  readonly state = input.required<string>();
  readonly label = input<string>();
  protected readonly look = computed(() => `chip ${LOOK[this.state()] ?? 'q'}`);
}
