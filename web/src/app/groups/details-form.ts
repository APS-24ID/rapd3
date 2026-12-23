import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
  linkedSignal,
  output,
} from '@angular/core';

import type { Fields } from '../api/client';

export interface Detail {
  field: string;
  label: string;
  help?: string;
  /** what it may be, if not anything */
  choices?: string[];
  /** a yes or no */
  check?: boolean;
  needed?: boolean;
}

/**
 * A user's or group's details to fill in. Give it the values as they were when it was
 * opened: new ones begin it again. It gives only what was changed.
 */
@Component({
  selector: 'r-details-form',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <form (submit)="$event.preventDefault(); send()">
      <div class="fields">
        @for (d of details(); track d.field) {
          <label [class.check]="d.check">
            @if (d.check) {
              <input type="checkbox" [attr.data-field]="d.field" [checked]="typed()[d.field]" (change)="set(d.field, $any($event.target).checked)" />
            }
            <span>{{ d.label }}@if (d.help) { <small class="sub"> {{ d.help }}</small> }</span>
            @if (d.choices) {
              <select class="in" [attr.data-field]="d.field" (change)="set(d.field, $any($event.target).value)">
                @for (c of among(d); track c) { <option [value]="c" [selected]="c === typed()[d.field]">{{ c.toLowerCase() }}</option> }
              </select>
            } @else if (!d.check) {
              <input class="in" autocomplete="off" [attr.data-field]="d.field" [required]="!!d.needed" maxlength="200" [value]="typed()[d.field] ?? ''" (input)="set(d.field, $any($event.target).value)" />
            }
          </label>
        }
      </div>
      <div class="acts">
        <button class="btn main" [disabled]="busy() || !complete()">{{ busy() ? 'Saving…' : word() }}</button>
        <button type="button" class="btn" [disabled]="busy()" (click)="close.emit()">Cancel</button>
      </div>
    </form>
  `,
  styles: `
    .fields { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 240px), 1fr)); gap: 10px 16px; }
    label { font-size: 13px; } label .in { display: block; width: 100%; margin-top: 3px; }
    .check { display: flex; gap: 8px; align-items: baseline; }
    .acts { display: flex; gap: 8px; margin-top: 12px; }
  `,
})
export class DetailsForm {
  readonly details = input.required<Detail[]>();
  /** What it starts with; none for something new. */
  readonly values = input<object>({});
  readonly busy = input(false);
  readonly word = input('Save');
  /** What differs from the values it started with; an emptied one is null. */
  readonly save = output<Fields>();
  readonly close = output<void>();

  private readonly before = computed(() => {
    const values = this.values() as Fields;
    return Object.fromEntries(
      this.details().map((d) => [
        d.field,
        values[d.field] ?? (d.check ? false : (d.choices?.[0] ?? null)),
      ]),
    ) as Fields;
  });
  protected readonly typed = linkedSignal(() => this.before());
  protected readonly complete = computed(() =>
    this.details().every((d) => !d.needed || !!this.typed()[d.field]),
  );

  protected among(d: Detail): string[] {
    const now = this.before()[d.field];
    return typeof now === 'string' && !d.choices!.includes(now) ? [now, ...d.choices!] : d.choices!;
  }

  protected set(field: string, value: string | boolean): void {
    const given = typeof value === 'string' ? value.trim() || null : value;
    this.typed.update((t) => ({ ...t, [field]: given }));
  }

  protected send(): void {
    if (this.busy() || !this.complete()) return;
    const [before, now] = [this.before(), this.typed()];
    this.save.emit(
      Object.fromEntries(Object.entries(now).filter(([field, value]) => value !== before[field])),
    );
  }
}
