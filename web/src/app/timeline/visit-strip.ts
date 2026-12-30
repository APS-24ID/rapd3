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
import { sharesOf, visit } from './timeline-data';

/**
 * The whole visit on one line, a bar for each crystal: a click goes to it. A bar is
 * filled from top to bottom by the types of its collections, each by its share of them:
 * across, a bar is often too narrow to be divided. By keyboard the strip is one stop,
 * within which the arrow keys move, so that it is quick to pass.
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
        <button type="button" [attr.aria-label]="b.label" [title]="b.label" [tabIndex]="i === stop() ? 0 : -1" [style.left.%]="b.left" [style.width.%]="b.width" (focus)="on.set(i)" (click)="chosen.emit(b.crystal)">
          @for (s of b.shares; track s.type) { <span [style.flex-grow]="s.count" [style.background]="s.colour"></span> }
        </button>
      }
    </div>
    <ul class="key" aria-label="Types of collection">
      @for (s of all(); track s.type) {
        <li><span class="mark" aria-hidden="true" [style.background]="s.colour"></span>{{ s.name }} <span class="sub">{{ s.count }}</span></li>
      }
    </ul>
  `,
  styles: `
    .axis { position: relative; height: 60px; margin: 6px 6px 0 0; }
    .tick { position: absolute; top: 0; bottom: 0; border-left: 1px solid var(--line); color: var(--mute); font-size: 11px; }
    .tick span { position: absolute; left: 4px; top: 0; white-space: nowrap; }
    .tick:last-of-type span { left: auto; right: 4px; }
    button { all: unset; position: absolute; box-sizing: border-box; bottom: 4px; height: 34px; min-width: 8px; border-radius: 3px; background: var(--panel); border: 1px solid var(--panel); cursor: pointer; display: flex; flex-direction: column; gap: 1px; overflow: hidden; }
    button span { flex: 1 1 0; min-height: 5px; }
    button:hover { filter: brightness(1.25); }
    button:focus-visible { outline: 3px solid var(--link); outline-offset: 2px; z-index: 1; }
    .key { list-style: none; margin: 8px 0 0; padding: 0; display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 12px; }
    .key li { display: flex; align-items: center; gap: 6px; }
    .mark { width: 11px; height: 11px; border-radius: 2px; }
  `,
})
export class VisitStrip {
  readonly crystals = input.required<Crystal[]>();
  readonly chosen = output<Crystal>();

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  protected readonly line = computed(() => visit(this.crystals()));
  protected readonly all = computed(() => sharesOf(this.crystals()));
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
