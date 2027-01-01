import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';

/**
 * A `plot` block's figure drawn as SVG (rapd3-result-summary.md, section 7).
 *
 * A block holds a Plotly figure as a plain object. This draws the part of that
 * format a reduction's plots use, without Plotly itself: `scatter` traces as lines
 * and markers; each axis's title, `type` (linear or log), `range`, `autorange:
 * "reversed"`, `tickvals` and `ticktext`; and `line` shapes, such as a threshold,
 * with an optional label. Anything else in the figure is left out, and a trace of
 * another type is named as one this page cannot draw.
 *
 * It fills the width it is given, and pointing at it, by mouse or finger, says each
 * trace's value there. A trace's `customdata`, one string a point, says what a point is
 * of ("1.88–1.71 Å"), and its `hovertext` adds lines to what is said.
 */

export interface Figure {
  data: Record<string, unknown>[];
  layout?: Record<string, unknown>;
}

interface Tick {
  at: number;
  label: string;
}

interface Axis {
  log: boolean;
  lo: number;
  hi: number;
  reversed: boolean;
  title: string;
  ticks: Tick[];
}

interface Point {
  x: number;
  y: number;
  /** what the point is of, and its trace's value there */
  at: string;
  value: string;
  more: string[];
}

interface Series {
  name: string;
  colour: string;
  dash: string | null;
  line: string[];
  markers: Point[];
  /** every point drawn, for what is said at the pointer */
  points: Point[];
}

interface Rule {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  colour: string;
  dash: string | null;
  label: string;
}

export interface Drawn {
  x: Axis;
  y: Axis;
  series: Series[];
  rules: Rule[];
  undrawn: string[];
  label: string;
}

/** The size drawn at until the page has given the plot its width. */
export const W = 560;
export const H = 232;
const LEFT = 54;
const RIGHT = 12;
const TOP = 8;
const BOTTOM = 42;

interface Size {
  w: number;
  h: number;
  /** no axis titles, and little room around: for a card */
  small?: boolean;
}

function frame({ w, h, small }: Size) {
  const [left, right, top, bottom] = small ? [28, 8, 8, 20] : [LEFT, RIGHT, TOP, BOTTOM];
  return { left, top, pw: Math.max(40, w - left - right), ph: h - top - bottom };
}

/** Trace colours in this order, then the site's own: told apart in light and dark. */
const COLOURS = [
  'var(--s1)', 'var(--s2)', 'var(--s3)',
  'var(--run)', 'var(--ok)', 'var(--warn)', 'var(--bad)', 'var(--mute)',
];
const DASHES: Record<string, string> = { dash: '6 4', dot: '2 3', dashdot: '6 3 2 3', longdash: '10 4' };

@Component({
  selector: 'r-plot',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (drawn(); as d) {
      @if (d.series.length > 1) {
        <p class="legend">
          @for (s of d.series; track $index) {
            <span><i [class.dashed]="s.dash" [style.border-color]="s.colour"></i>{{ s.name }}</span>
          }
        </p>
      }
      <div class="box">
        <svg
          [attr.viewBox]="'0 0 ' + size().w + ' ' + size().h" [attr.height]="size().h" width="100%"
          role="img" [attr.aria-label]="label() || d.label" class="plot"
          (pointermove)="point($event)" (pointerdown)="point($event)" (pointerleave)="at.set(null)" (pointercancel)="at.set(null)">
          <rect x="0" y="0" [attr.width]="size().w" [attr.height]="size().h" fill="transparent" />
          @for (t of d.x.ticks; track $index) {
            <text [attr.x]="t.at" [attr.y]="bottom() + 15" text-anchor="middle">{{ t.label }}</text>
          }
          @for (t of d.y.ticks; track $index) {
            <line [attr.x1]="f().left" [attr.x2]="right()" [attr.y1]="t.at" [attr.y2]="t.at" class="grid" />
            <text [attr.x]="f().left - 6" [attr.y]="t.at + 4" text-anchor="end">{{ t.label }}</text>
          }
          @for (r of d.rules; track $index) {
            <line
              [attr.x1]="r.x1" [attr.x2]="r.x2" [attr.y1]="r.y1" [attr.y2]="r.y2"
              [style.stroke]="r.colour" [attr.stroke-dasharray]="r.dash" />
            @if (r.label) {
              <text [attr.x]="f().left + 6" [attr.y]="r.y1 - 5" [style.fill]="r.colour">{{ r.label }}</text>
            }
          }
          @for (s of d.series; track $index) {
            @for (path of s.line; track $index) {
              <polyline [attr.points]="path" fill="none" stroke-width="2" stroke-linejoin="round" [style.stroke]="s.colour" [attr.stroke-dasharray]="s.dash" />
            }
            @for (p of s.markers; track $index) {
              <circle [attr.cx]="p.x" [attr.cy]="p.y" r="3" [style.fill]="s.colour" />
            }
          }
          @if (!small()) {
            <text [attr.x]="f().left + f().pw / 2" [attr.y]="size().h - 4" text-anchor="middle">{{ d.x.title }}</text>
            <text x="12" [attr.y]="f().top + f().ph / 2" text-anchor="middle" [attr.transform]="'rotate(-90 12 ' + (f().top + f().ph / 2) + ')'">{{ d.y.title }}</text>
          }
          @if (said(); as p) {
            <line class="cross" [attr.x1]="p.x" [attr.x2]="p.x" [attr.y1]="f().top" [attr.y2]="bottom()" />
            @for (v of p.values; track $index) {
              <circle class="dot" [attr.cx]="v.x" [attr.cy]="v.y" r="4" [style.fill]="v.colour" />
            }
          }
        </svg>
        @if (said(); as p) {
          <div class="tip" [style.left.px]="p.leftSide ? null : p.x + 12" [style.right.px]="p.leftSide ? size().w - p.x + 12 : null">
            <b>{{ p.at }}</b>
            @for (v of p.values; track $index) {
              <div><i [style.background]="v.colour"></i>{{ v.name }} {{ v.value }}</div>
              @for (m of v.more; track $index) { <div>{{ m }}</div> }
            }
          </div>
        }
      </div>
      @for (u of d.undrawn; track $index) {
        <p class="sub">{{ u }}</p>
      }
    }
  `,
  styles: `
    :host { display: block; min-width: 0; }
    .box { position: relative; }
    .plot { display: block; font-size: 11px; overflow: visible; touch-action: pan-y; }
    .plot text { fill: var(--mute); }
    .grid { stroke: var(--line); }
    .cross { stroke: var(--mute); }
    .dot { stroke: var(--panel); stroke-width: 2; }
    .legend { display: flex; flex-wrap: wrap; gap: 4px 16px; margin: 0 0 6px; font-size: 12px; color: var(--mute); }
    .legend i { display: inline-block; width: 14px; border-top: 3px solid; border-radius: 2px; margin-right: 6px; vertical-align: 3px; }
    .legend i.dashed { border-top-style: dashed; }
    .tip { position: absolute; top: 0; z-index: 2; pointer-events: none; white-space: nowrap; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; padding: 6px 9px; font-size: 12px; box-shadow: 0 2px 8px #0003; font-variant-numeric: tabular-nums; }
    .tip b { display: block; }
    .tip i { display: inline-block; width: 10px; height: 3px; margin-right: 6px; vertical-align: 3px; }
  `,
})
export class Plot {
  readonly figure = input.required<Figure>();
  /** For a card: low, and without its axes' titles. */
  readonly small = input(false);
  /** What it shows, for those who do not see it; by default from its axes. */
  readonly label = input('');

  private readonly width = signal(W);
  protected readonly size = computed<Size>(() => ({
    w: this.width(),
    h: this.small() ? 96 : H,
    small: this.small(),
  }));
  protected readonly drawn = computed(() => draw(this.figure(), this.size()));
  protected readonly f = computed(() => frame(this.size()));
  protected readonly right = computed(() => this.f().left + this.f().pw);
  protected readonly bottom = computed(() => this.f().top + this.f().ph);
  /** Where the pointer is, along the plot. */
  protected readonly at = signal<number | null>(null);
  protected readonly said = computed(() => {
    const x = this.at();
    return x === null ? null : nearest(this.drawn().series, x, this.size().w);
  });

  constructor() {
    const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    const destroyed = inject(DestroyRef);
    afterNextRender(() => {
      if (typeof ResizeObserver === 'undefined') return;
      const watch = new ResizeObserver(([seen]) => {
        const w = Math.round(seen.contentRect.width);
        if (w > 0) this.width.set(Math.max(w, 160));
      });
      watch.observe(host);
      destroyed.onDestroy(() => watch.disconnect());
    });
  }

  protected point(event: PointerEvent): void {
    const box = (event.currentTarget as Element).getBoundingClientRect();
    if (box.width) this.at.set(((event.clientX - box.left) * this.size().w) / box.width);
  }
}

/** What a plot says at a place along it: each trace's nearest point. */
export function nearest(series: Series[], x: number, width: number) {
  const values = series.flatMap((s) => {
    if (!s.points.length) return [];
    const p = s.points.reduce((a, b) => (Math.abs(b.x - x) < Math.abs(a.x - x) ? b : a));
    return [{ ...p, name: s.name, colour: s.colour }];
  });
  if (!values.length) return null;
  return { x: values[0].x, at: values[0].at, leftSide: values[0].x > width / 2, values };
}

type Tree = Record<string, unknown>;

function tree(v: unknown): Tree {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Tree) : {};
}

function text(v: unknown): string {
  if (typeof v === 'string') return v;
  const t = tree(v)['text'];
  return typeof t === 'string' ? t : '';
}

function numbers(v: unknown): (number | null)[] {
  return Array.isArray(v) ? v.map((n) => (typeof n === 'number' && Number.isFinite(n) ? n : null)) : [];
}

/** A tick's label: no more digits than the figure needs. */
export function tickLabel(v: number): string {
  if (v === 0) return '0';
  const a = Math.abs(v);
  if (a >= 1e5 || a < 1e-3) return v.toExponential(0);
  return String(Number(v.toPrecision(3)));
}

/** A value as it is said at the pointer. */
export function valueText(v: number): string {
  const a = Math.abs(v);
  if (a && a < 1e-3) return v.toExponential(1);
  return v.toLocaleString(undefined, { maximumFractionDigits: a >= 1000 ? 0 : a >= 100 ? 1 : a >= 10 ? 2 : 3 });
}

/**
 * Whether an axis runs in 1/d² with its labels in Å, as plots by resolution do, so that
 * its places can be said in Å too.
 */
function inverseSquare(values: number[], labels: string[] | null): boolean {
  return !!labels && values.length > 0 && values.every((v, i) => {
    const d = Number(labels[i]);
    return d > 0 && Math.abs(1 / d ** 2 - v) < 0.03 * v;
  });
}

/** Labels far enough apart to read; the last given, which may be the data's limit, stays. */
function apart(ticks: Tick[]): Tick[] {
  const kept: Tick[] = [];
  for (const t of [...ticks].reverse()) {
    if (kept.every((k) => Math.abs(k.at - t.at) > 3.4 * (k.label.length + t.label.length) + 4)) kept.unshift(t);
  }
  return kept;
}

/** `whole`: the values are counts, such as cycles, so no tick falls between two of them. */
function linearTicks(lo: number, hi: number, whole = false, wanted = 5): number[] {
  const span = hi - lo;
  if (!(span > 0)) return [lo];
  const raw = span / wanted;
  const p = 10 ** Math.floor(Math.log10(raw));
  const fits = [1, 2, 2.5, 5, 10].map((m) => m * p).filter((s) => !whole || Number.isInteger(s));
  const step = fits.find((s) => span / s <= wanted + 1) ?? Math.max(10 * p, whole ? 1 : 0);
  const out: number[] = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) {
    out.push(Number(v.toPrecision(12)));
  }
  return out;
}

function logTicks(lo: number, hi: number): number[] {
  const out: number[] = [];
  const decades = Math.log10(hi) - Math.log10(lo);
  const steps = decades > 4 ? [1] : decades > 2 ? [1, 3] : [1, 2, 5];
  for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++) {
    for (const m of steps) {
      const v = Number((m * 10 ** e).toPrecision(6));
      if (v >= lo * (1 - 1e-9) && v <= hi * (1 + 1e-9)) out.push(v);
    }
  }
  return out;
}

function axis(spec: Tree, values: number[], pixels: number, flip: boolean): Omit<Axis, 'ticks'> & { at: (v: number) => number; tickValues: number[]; tickText: string[] | null } {
  const log = spec['type'] === 'log';
  const usable = log ? values.filter((v) => v > 0) : values;
  const range = numbers(spec['range']);
  let lo: number;
  let hi: number;
  let reversed = spec['autorange'] === 'reversed';
  if (range.length === 2 && range[0] !== null && range[1] !== null) {
    // Plotly gives a log axis's range in powers of ten
    [lo, hi] = log ? [10 ** range[0], 10 ** range[1]] : [range[0], range[1]];
    if (lo > hi) {
      [lo, hi] = [hi, lo];
      reversed = !reversed;
    }
  } else if (usable.length) {
    lo = Math.min(...usable);
    hi = Math.max(...usable);
    if (log) {
      lo /= 1.25;
      hi *= 1.25;
    } else {
      const pad = (hi - lo || Math.abs(hi) || 1) * 0.05;
      lo -= pad;
      hi += pad;
    }
  } else {
    [lo, hi] = log ? [1, 10] : [0, 1];
  }
  const f = log ? Math.log10 : (v: number) => v;
  const flo = f(lo);
  const span = f(hi) - flo || 1;
  const at = (v: number) => {
    const t = (f(v) - flo) / span;
    return (reversed !== flip ? 1 - t : t) * pixels;
  };
  const tickvals = numbers(spec['tickvals']).filter((v): v is number => v !== null);
  const ticktext = Array.isArray(spec['ticktext']) ? spec['ticktext'].map(String) : null;
  const tickValues = tickvals.length ? tickvals : log ? logTicks(lo, hi) : linearTicks(lo, hi, usable.every(Number.isInteger));
  return { log, lo, hi, reversed, title: text(spec['title']), at, tickValues, tickText: tickvals.length ? ticktext : null };
}

/** The figure in SVG coordinates. */
export function draw(figure: Figure, size: Size = { w: W, h: H }): Drawn {
  const { left: LEFT, top: TOP, pw: PW, ph: PH } = frame(size);
  const layout = tree(figure.layout);
  const undrawn: string[] = [];
  const traces = (Array.isArray(figure.data) ? figure.data : []).map(tree).filter((t) => {
    const type = t['type'] ?? 'scatter';
    if (type === 'scatter' || type === 'scattergl') return true;
    undrawn.push(`This plot has a trace of type “${String(type)}”, which this page cannot draw.`);
    return false;
  });
  const xs = traces.flatMap((t) => numbers(t['x'])).filter((v): v is number => v !== null);
  const ys = traces.flatMap((t) => numbers(t['y'])).filter((v): v is number => v !== null);
  const xa = axis(tree(layout['xaxis']), xs, PW, false);
  const ya = axis(tree(layout['yaxis']), ys, PH, true);
  const X = (v: number) => round(LEFT + xa.at(v));
  const Y = (v: number) => round(TOP + ya.at(v));
  const inside = (v: number, a: { lo: number; hi: number; log: boolean }) =>
    (!a.log || v > 0) && v >= a.lo - (a.hi - a.lo) * 1e-6 && v <= a.hi + (a.hi - a.lo) * 1e-6;

  const byResolution = inverseSquare(xa.tickValues, xa.tickText);
  const place = (v: number) =>
    byResolution ? `${(1 / Math.sqrt(v)).toFixed(2)} Å` : `${xa.title || 'x'} ${valueText(v)}`;

  const series: Series[] = traces.map((t, i) => {
    const x = numbers(t['x']);
    const y = numbers(t['y']);
    const n = Math.min(x.length, y.length);
    const mode = typeof t['mode'] === 'string' ? t['mode'] : n < 20 ? 'lines+markers' : 'lines';
    const line = tree(t['line']);
    const colour = String(line['color'] ?? tree(t['marker'])['color'] ?? COLOURS[i % COLOURS.length]);
    const name = typeof t['name'] === 'string' ? t['name'] : `trace ${i + 1}`;
    const paths: string[] = [];
    const points: Point[] = [];
    const texts = (key: string) => (Array.isArray(t[key]) ? (t[key] as unknown[]) : []);
    const [of, more] = [texts('customdata'), texts('hovertext')];
    let path: string[] = [];
    for (let k = 0; k < n; k++) {
      const px = x[k];
      const py = y[k];
      if (px === null || py === null || !inside(px, xa) || !inside(py, ya)) {
        if (path.length > 1) paths.push(path.join(' '));
        path = [];
        continue;
      }
      path.push(`${X(px)},${Y(py)}`);
      points.push({
        x: X(px),
        y: Y(py),
        at: typeof of[k] === 'string' ? (of[k] as string) : place(px),
        value: valueText(py),
        more: typeof more[k] === 'string' ? (more[k] as string).split('\n') : [],
      });
    }
    if (path.length > 1) paths.push(path.join(' '));
    return {
      name,
      colour,
      dash: DASHES[String(line['dash'])] ?? null,
      line: mode.includes('lines') ? paths : [],
      markers: mode.includes('markers') ? points : [],
      points,
    };
  });

  const rules: Rule[] = [];
  for (const s of Array.isArray(layout['shapes']) ? layout['shapes'].map(tree) : []) {
    if (s['type'] !== 'line') continue;
    const [x0, x1, y0, y1] = ['x0', 'x1', 'y0', 'y1'].map((k) => (typeof s[k] === 'number' ? (s[k] as number) : null));
    if (x0 === null || x1 === null || y0 === null || y1 === null) continue;
    const px = (v: number) => (s['xref'] === 'paper' ? round(LEFT + v * PW) : X(v));
    const py = (v: number) => (s['yref'] === 'paper' ? round(TOP + (1 - v) * PH) : Y(v));
    const line = tree(s['line']);
    rules.push({
      x1: px(x0),
      x2: px(x1),
      y1: py(y0),
      y2: py(y1),
      colour: String(line['color'] ?? 'var(--mute)'),
      dash: DASHES[String(line['dash'] ?? 'dash')] ?? null,
      label: text(tree(s['label'])['text']),
    });
  }

  const ticks = (a: typeof xa, where: (v: number) => number): Tick[] =>
    a.tickValues
      .map((v, i) => ({ v, label: a.tickText?.[i] ?? tickLabel(v) }))
      .filter(({ v }) => inside(v, a))
      .map(({ v, label }) => ({ at: where(v), label }));

  const yTitle = ya.title || series.map((s) => s.name).join(', ');
  return {
    x: { ...xa, ticks: apart(ticks(xa, X)) },
    y: { ...ya, title: ya.title, ticks: ticks(ya, Y) },
    series,
    rules,
    undrawn,
    label: `${yTitle || 'values'} by ${xa.title || 'x'}`,
  };
}

function round(v: number): number {
  return Math.round(v * 10) / 10;
}
