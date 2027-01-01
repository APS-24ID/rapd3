import { ChangeDetectionStrategy, Component, ElementRef, computed, input, output, signal, viewChild } from '@angular/core';

/** Marks on a picture, as an `image` block gives them: fractions of its width and height. */
export interface Marks {
  label: string;
  points: [number, number][];
}
export interface Ring {
  label: string;
  centre: [number, number];
  /** A fraction of the picture's width. */
  radius: number;
}

/** On a white picture, in light and dark alike. */
const COLOURS = ['#00845c', '#d9480f', '#6a4ce2'];
const RINGS = 'Resolution rings';
/** How much larger a picture is when it is looked at closely. */
const CLOSER = 3;

/**
 * A picture with what was found in it drawn over it, such as a diffraction image with its
 * spots and resolution rings. Each kind of mark can be switched off, to see what is under
 * it, and a click looks closer at that place.
 */
@Component({
  selector: 'r-marked-picture',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div #box class="box" [class.closer]="closer()">
      <div class="sheet" [style.width]="closer() ? 100 * times + '%' : '100%'">
        <img #img [src]="src()" [alt]="alt()" loading="lazy" (load)="loaded(img)" (error)="gone.emit()" />
        @if (size(); as z) {
          <svg [attr.viewBox]="'0 0 ' + z.w + ' ' + z.h" aria-hidden="true">
            @if (on(rings)) {
              @for (r of ringsOf(); track $index) {
                <circle class="ring" [attr.cx]="r.x" [attr.cy]="r.y" [attr.r]="r.r" />
                @if (r.at) { <text class="ring" [attr.x]="r.at[0]" [attr.y]="r.at[1]" [attr.font-size]="z.w / (closer() ? 90 : 42)">{{ r.label }}</text> }
              }
            }
            @for (m of drawn(); track m.label) {
              @if (on(m.label)) {
                <path [attr.d]="m.path" [style.stroke]="m.colour" />
              }
            }
          </svg>
        }
        <button type="button" class="look" [attr.aria-label]="closer() ? 'See the whole picture' : 'Look closer'" (click)="look($event)"></button>
      </div>
    </div>
    <p class="keys">
      @for (k of keys(); track k.label) {
        <label>
          <input type="checkbox" [checked]="on(k.label)" (change)="flip(k.label)" />
          @if (k.colour) { <i [style.border-color]="k.colour"></i> }
          {{ k.label }}{{ k.count != null ? ' (' + k.count.toLocaleString() + ')' : '' }}
        </label>
      }
    </p>
  `,
  styles: `
    :host { display: block; min-width: 0; }
    .box { overflow: hidden; border-radius: 6px; border: 1px solid var(--line); background: #fff; }
    .box.closer { overflow: auto; }
    .sheet { position: relative; }
    img { display: block; width: 100%; height: auto; }
    svg { position: absolute; inset: 0; width: 100%; height: 100%; }
    path, circle.ring { fill: none; stroke-width: 1.5; vector-effect: non-scaling-stroke; }
    circle.ring { stroke: #1d58b0; stroke-opacity: 0.55; stroke-dasharray: 5 4; }
    text.ring { fill: #1d58b0; paint-order: stroke; stroke: #fff; stroke-width: 4px; text-anchor: middle; }
    .look { position: absolute; inset: 0; width: 100%; padding: 0; border: 0; background: none; cursor: zoom-in; }
    .closer .look { cursor: zoom-out; }
    .keys { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 6px 0 0; font-size: 12px; color: var(--mute); }
    .keys label { display: inline-flex; align-items: center; gap: 5px; }
    .keys input { margin: 0; }
    .keys i { width: 11px; height: 11px; border: 2px solid; border-radius: 50%; }
  `,
})
export class MarkedPicture {
  readonly src = input.required<string>();
  readonly alt = input('');
  readonly marks = input<Marks[]>([]);
  readonly circles = input<Ring[]>([]);
  readonly gone = output<void>();

  protected readonly rings = RINGS;
  protected readonly times = CLOSER;
  protected readonly size = signal<{ w: number; h: number } | null>(null);
  protected readonly closer = signal(false);
  private readonly off = signal<ReadonlySet<string>>(new Set());
  private readonly box = viewChild.required<ElementRef<HTMLElement>>('box');

  protected readonly keys = computed(() => [
    ...this.marks().map((m, i) => ({ label: m.label, colour: COLOURS[i % COLOURS.length], count: m.points.length })),
    ...(this.circles().length ? [{ label: RINGS, colour: null, count: null }] : []),
  ]);

  /** One path for each kind of mark: a picture can have thousands. */
  protected readonly drawn = computed(() => {
    const z = this.size();
    if (!z) return [];
    const r = z.w / 130;
    return this.marks().map((m, i) => ({
      label: m.label,
      colour: COLOURS[i % COLOURS.length],
      path: m.points
        .map(([x, y]) => `M${(x * z.w - r).toFixed(1)} ${(y * z.h).toFixed(1)}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`)
        .join(''),
    }));
  });

  protected readonly ringsOf = computed(() => {
    const z = this.size();
    if (!z) return [];
    return this.circles().map((c) => {
      const [x, y, r] = [c.centre[0] * z.w, c.centre[1] * z.h, c.radius * z.w];
      return { label: c.label, x, y, r, at: labelAt(x, y, r, z) };
    });
  });

  protected on(label: string): boolean {
    return !this.off().has(label);
  }

  protected flip(label: string): void {
    this.off.update((was) => {
      const now = new Set(was);
      if (!now.delete(label)) now.add(label);
      return now;
    });
  }

  protected loaded(img: HTMLImageElement): void {
    if (img.naturalWidth) this.size.set({ w: img.naturalWidth, h: img.naturalHeight });
  }

  /** Looks closer at the place clicked, or by the keyboard at the middle; or back again. */
  protected look(event: MouseEvent): void {
    const box = this.box().nativeElement;
    const { left, top, width, height } = box.getBoundingClientRect();
    const byKey = event.detail === 0;
    const at = byKey ? [0.5, 0.5] : [(event.clientX - left) / width, (event.clientY - top) / height];
    const closer = !this.closer();
    box.style.height = closer ? `${height}px` : '';
    this.closer.set(closer);
    if (!closer) return;
    requestAnimationFrame(() => {
      box.scrollLeft = at[0] * box.scrollWidth - width / 2;
      box.scrollTop = at[1] * box.scrollHeight - height / 2;
    });
  }
}

/** Where a ring is named: on it, above its centre if that is in the picture, or else below
 *  or beside it; nowhere if none of these is. */
export function labelAt(x: number, y: number, r: number, z: { w: number; h: number }): [number, number] | null {
  const spots: [number, number][] = [[x, y - r], [x, y + r], [x + r, y], [x - r, y]];
  const edge = z.w / 40;
  return spots.find(([a, b]) => a > edge && a < z.w - edge && b > edge && b < z.h - edge) ?? null;
}
