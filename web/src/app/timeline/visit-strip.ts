import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';

import type { Crystal } from '../api/client';
import { visit } from './timeline-data';

/**
 * The whole visit on one line, a bar for each crystal: a click goes to it. By keyboard it
 * is one stop, within which the arrow keys move, so that it is quick to pass.
 */
@Component({
  selector: 'r-visit-strip',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="axis" role="toolbar" aria-label="The visit’s crystals, oldest first" (keydown)="key($event)">
      @for (t of line().ticks; track t.left) {
        <span class="tick" aria-hidden="true" [style.left.%]="t.left"><span>{{ t.text }}</span></span>
      }
      @for (b of line().bars; track b.crystal.id; let i = $index) {
        <button type="button" [attr.aria-label]="b.label" [title]="b.label" [tabIndex]="i === stop() ? 0 : -1" [style.left.%]="b.left" [style.width.%]="b.width" (focus)="on.set(i)" (click)="chosen.emit(b.crystal)"></button>
      }
    </div>
  `,
  styles: `
    .axis { position: relative; height: 52px; margin: 6px 6px 0 0; }
    .tick { position: absolute; top: 0; bottom: 0; border-left: 1px solid var(--line); color: var(--mute); font-size: 11px; }
    .tick span { position: absolute; left: 4px; top: 0; white-space: nowrap; }
    .tick:last-of-type span { left: auto; right: 4px; }
    button { all: unset; position: absolute; box-sizing: border-box; bottom: 4px; height: 26px; min-width: 6px; border-radius: 2px; background: var(--run); border: 1px solid var(--panel); cursor: pointer; }
    button:hover { filter: brightness(1.25); }
    button:focus-visible { outline: 3px solid var(--link); outline-offset: 2px; z-index: 1; }
  `,
})
export class VisitStrip {
  readonly crystals = input.required<Crystal[]>();
  readonly chosen = output<Crystal>();

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  protected readonly line = computed(() => visit(this.crystals()));
  protected readonly on = signal<number | null>(null);
  /** The bar the tab key comes to: the one last used, or the newest. */
  protected readonly stop = computed(() => {
    const last = this.line().bars.length - 1;
    return Math.min(this.on() ?? last, last);
  });

  protected key(e: KeyboardEvent): void {
    const last = this.line().bars.length - 1;
    const to = { ArrowLeft: this.stop() - 1, ArrowRight: this.stop() + 1, Home: 0, End: last }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    const bars = this.host.nativeElement.querySelectorAll('button');
    bars[Math.max(0, Math.min(to, last))]?.focus();
  }
}
