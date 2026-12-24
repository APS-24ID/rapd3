import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

/**
 * A `plot` block's figure drawn as SVG (rapd3-result-summary.md, section 7).
 *
 * A block holds a Plotly figure as a plain object. This draws the part of that
 * format a reduction's plots use, without Plotly itself: `scatter` traces as lines
 * and markers; each axis's title, `type` (linear or log), `range`, `autorange:
 * "reversed"`, `tickvals` and `ticktext`; and `line` shapes, such as a threshold,
 * with an optional label. Anything else in the figure is left out, and a trace of
 * another type is named as one this page cannot draw.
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
  hint: string;
}

interface Series {
  name: string;
  colour: string;
  dash: string | null;
  line: string[];
  markers: Point[];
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

export const W = 440;
export const H = 230;
const LEFT = 54;
const RIGHT = 12;
const TOP = 12;
const BOTTOM = 42;
const PW = W - LEFT - RIGHT;
const PH = H - TOP - BOTTOM;
/** Trace colours in order, from the site's own: readable in light and dark. */
const COLOURS = ['var(--run)', 'var(--ok)', 'var(--warn)', 'var(--bad)', 'var(--mute)'];
const DASHES: Record<string, string> = { dash: '6 4', dot: '2 3', dashdot: '6 3 2 3', longdash: '10 4' };

@Component({
  selector: 'r-plot',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (drawn(); as d) {
      <svg [attr.viewBox]="'0 0 ' + w + ' ' + h" width="100%" role="img" [attr.aria-label]="d.label" class="plot">
        @for (t of d.x.ticks; track $index) {
          <line [attr.x1]="t.at" [attr.x2]="t.at" [attr.y1]="top" [attr.y2]="bottom" class="grid" />
          <text [attr.x]="t.at" [attr.y]="bottom + 15" text-anchor="middle">{{ t.label }}</text>
        }
        @for (t of d.y.ticks; track $index) {
          <line [attr.x1]="left" [attr.x2]="right" [attr.y1]="t.at" [attr.y2]="t.at" class="grid" />
          <text [attr.x]="left - 6" [attr.y]="t.at + 4" text-anchor="end">{{ t.label }}</text>
        }
        <line [attr.x1]="left" [attr.x2]="right" [attr.y1]="bottom" [attr.y2]="bottom" class="axis" />
        <line [attr.x1]="left" [attr.x2]="left" [attr.y1]="top" [attr.y2]="bottom" class="axis" />
        @for (r of d.rules; track $index) {
          <line
            [attr.x1]="r.x1" [attr.x2]="r.x2" [attr.y1]="r.y1" [attr.y2]="r.y2"
            [style.stroke]="r.colour" [attr.stroke-dasharray]="r.dash" />
          @if (r.label) {
            <text [attr.x]="left + 6" [attr.y]="r.y1 - 5" [style.fill]="r.colour">{{ r.label }}</text>
          }
        }
        @for (s of d.series; track $index) {
          @for (path of s.line; track $index) {
            <polyline [attr.points]="path" fill="none" stroke-width="2" [style.stroke]="s.colour" [attr.stroke-dasharray]="s.dash" />
          }
          @for (p of s.markers; track $index) {
            <circle [attr.cx]="p.x" [attr.cy]="p.y" r="3" [style.fill]="s.colour"><title>{{ p.hint }}</title></circle>
          }
        }
        <text [attr.x]="left + pw / 2" [attr.y]="h - 4" text-anchor="middle">{{ d.x.title }}</text>
        <text x="12" [attr.y]="top + ph / 2" text-anchor="middle" [attr.transform]="'rotate(-90 12 ' + (top + ph / 2) + ')'">{{ d.y.title }}</text>
      </svg>
      @if (d.series.length > 1) {
        <p class="legend">
          @for (s of d.series; track $index) {
            <span><i [class.dashed]="s.dash" [style.border-color]="s.colour"></i>{{ s.name }}</span>
          }
        </p>
      }
      @for (u of d.undrawn; track $index) {
        <p class="sub">{{ u }}</p>
      }
    }
  `,
  styles: `
    :host { display: block; min-width: 0; }
    .plot { display: block; max-width: 440px; font-size: 11px; }
    .plot text { fill: var(--mute); }
    .grid { stroke: var(--soft); }
    .axis { stroke: var(--line); }
    .legend { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 2px 0 0 54px; font-size: 12px; color: var(--mute); }
    .legend i { display: inline-block; width: 16px; border-top: 3px solid; margin-right: 5px; vertical-align: middle; }
    .legend i.dashed { border-top-style: dashed; }
  `,
})
export class Plot {
  readonly figure = input.required<Figure>();
  protected readonly drawn = computed(() => draw(this.figure()));
  protected readonly w = W;
  protected readonly h = H;
  protected readonly pw = PW;
  protected readonly ph = PH;
  protected readonly left = LEFT;
  protected readonly right = LEFT + PW;
  protected readonly top = TOP;
  protected readonly bottom = TOP + PH;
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

function linearTicks(lo: number, hi: number, wanted = 5): number[] {
  const span = hi - lo;
  if (!(span > 0)) return [lo];
  const raw = span / wanted;
  const p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => span / s <= wanted + 1) ?? 10 * p;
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
  const tickValues = tickvals.length ? tickvals : log ? logTicks(lo, hi) : linearTicks(lo, hi);
  return { log, lo, hi, reversed, title: text(spec['title']), at, tickValues, tickText: tickvals.length ? ticktext : null };
}

/** The figure in SVG coordinates. */
export function draw(figure: Figure): Drawn {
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

  const series: Series[] = traces.map((t, i) => {
    const x = numbers(t['x']);
    const y = numbers(t['y']);
    const n = Math.min(x.length, y.length);
    const mode = typeof t['mode'] === 'string' ? t['mode'] : n < 20 ? 'lines+markers' : 'lines';
    const line = tree(t['line']);
    const colour = String(line['color'] ?? tree(t['marker'])['color'] ?? COLOURS[i % COLOURS.length]);
    const name = typeof t['name'] === 'string' ? t['name'] : `trace ${i + 1}`;
    const paths: string[] = [];
    const markers: Point[] = [];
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
      markers.push({
        x: X(px),
        y: Y(py),
        hint: `${name}: ${tickLabel(py)} at ${xa.title || 'x'} ${tickLabel(px)}`,
      });
    }
    if (path.length > 1) paths.push(path.join(' '));
    return {
      name,
      colour,
      dash: DASHES[String(line['dash'])] ?? null,
      line: mode.includes('lines') ? paths : [],
      markers: mode.includes('markers') ? markers : [],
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
      colour: String(line['color'] ?? 'var(--warn)'),
      dash: DASHES[String(line['dash'] ?? 'dash')] ?? null,
      label: text(tree(s['label'])['text']),
    });
  }

  const ticks = (a: typeof xa, place: (v: number) => number): Tick[] =>
    a.tickValues
      .map((v, i) => ({ v, label: a.tickText?.[i] ?? tickLabel(v) }))
      .filter(({ v }) => inside(v, a))
      .map(({ v, label }) => ({ at: place(v), label }));

  const yTitle = ya.title || series.map((s) => s.name).join(', ');
  return {
    x: { ...xa, ticks: ticks(xa, X) },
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
