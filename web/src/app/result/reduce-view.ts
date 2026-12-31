import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { count, fixed, images, seconds, withSu } from '../format';
import { type Figure, Plot } from './plot';
import { percent, spaceGroup } from './words';
import { NEGATIVE_REASONS, type Reduce1, type Resolution, type Shell, type Statistics } from './reduce1';

/**
 * The `reduce/1` view (web design, 5.6): the only code on the result page that
 * knows a reduction. Everything here is read from the summary, so a reduction from
 * any pipeline shows the same figures, whatever display blocks it sends.
 */

/** The page's heading for a reduction: what a user came for. */
export function reduceTitle(summary: Reduce1): string {
  const symbol = summary.cell_symmetry?.space_group.symbol;
  const sg = symbol ? spaceGroup(symbol) : null;
  const d = summary.resolution?.d_high;
  const parts = [sg, d != null ? `${fixed(d, 2)} Å` : null].filter(Boolean);
  if (parts.length) return parts.join(' · ');
  return summary.negative ? reasonText(summary.negative.reason) : 'Reduction';
}

export function reasonText(reason: string): string {
  return NEGATIVE_REASONS[reason] ?? `Other (${reason})`;
}

/** What set the resolution limit, in words: "CC½ falls to 0.3". */
export function ruleText(resolution: Resolution): string {
  const { kind, threshold, program } = resolution.rule;
  const t = threshold != null ? ` ${threshold}` : '';
  switch (kind) {
    case 'cc_half':
      return `CC½ falls to${t || ' its limit'}`;
    case 'i_over_sigma':
      return `I/σ(I) falls to${t || ' its limit'}`;
    case 'detector_edge':
      return 'the detector’s edge';
    case 'requested':
      return 'as requested';
    case 'program_default':
      return program ? `${program}’s default` : 'the program’s default';
    default:
      return kind;
  }
}

const CRITERIA: Record<string, string> = {
  cc_half: 'CC½',
  i_over_sigma: 'I/σ(I)',
  cc_half_significance: 'CC½ significant',
};

/** A row of the shells table: a label and how to read the figure from a shell. */
interface Row {
  label: string;
  of: (s: Shell) => string;
}

const ROWS: Row[] = [
  { label: 'Resolution (Å)', of: (s) => `${fixed(s.d_res_low, 2)}–${fixed(s.d_res_high, 2)}` },
  { label: 'Reflections, observed', of: (s) => count(s.number_obs) },
  { label: 'Reflections, unique', of: (s) => count(s.number_unique) },
  { label: 'Completeness (%)', of: (s) => fixed(s.percent_possible, 1) },
  { label: 'Multiplicity', of: (s) => fixed(s.multiplicity, 1) },
  { label: 'I/σ(I)', of: (s) => fixed(s.mean_i_over_sigma, 1) },
  { label: 'CC½', of: (s) => fixed(s.cc_half, 3) },
  { label: 'Rmerge', of: (s) => fixed(s.r_merge, 3) },
  { label: 'Rmeas', of: (s) => fixed(s.r_meas, 3) },
  { label: 'Rpim', of: (s) => fixed(s.r_pim, 3) },
];

const ANOMALOUS_ROWS: Row[] = [
  { label: 'Anom. completeness (%)', of: (s) => fixed(s.anom_percent_possible, 1) },
  { label: 'Anom. multiplicity', of: (s) => fixed(s.anom_multiplicity, 1) },
  { label: 'CCanom', of: (s) => fixed(s.cc_anom, 3) },
  { label: 'Anom. slope', of: (s) => fixed(s.anom_slope, 3) },
];

/** The per-shell table's columns, the anomalous ones only when reported. */
interface Col {
  label: string;
  unit?: string;
  of: (s: Shell) => string;
}

const COLS: Col[] = [
  { label: 'Low', unit: 'Å', of: (s) => fixed(s.d_res_low, 2) },
  { label: 'High', unit: 'Å', of: (s) => fixed(s.d_res_high, 2) },
  { label: 'Obs.', of: (s) => count(s.number_obs) },
  { label: 'Unique', of: (s) => count(s.number_unique) },
  { label: 'Compl.', unit: '%', of: (s) => fixed(s.percent_possible, 1) },
  { label: 'Mult.', of: (s) => fixed(s.multiplicity, 1) },
  { label: 'I/σ(I)', of: (s) => fixed(s.mean_i_over_sigma, 1) },
  { label: 'CC½', of: (s) => fixed(s.cc_half, 3) },
  { label: 'Rmerge', of: (s) => fixed(s.r_merge, 3) },
  { label: 'Rmeas', of: (s) => fixed(s.r_meas, 3) },
  { label: 'Rpim', of: (s) => fixed(s.r_pim, 3) },
];

const ANOMALOUS_COLS: Col[] = [
  { label: 'Anom. compl.', unit: '%', of: (s) => fixed(s.anom_percent_possible, 1) },
  { label: 'Anom. mult.', of: (s) => fixed(s.anom_multiplicity, 1) },
  { label: 'CCanom', of: (s) => fixed(s.cc_anom, 3) },
];

const STEPS = ['import', 'find', 'spots', 'index', 'refine', 'integrate', 'symmetry', 'scale', 'export', 'merge'];

function stepRank(step: string): number {
  const i = STEPS.indexOf(step);
  return i < 0 ? STEPS.length : i;
}

function anomalous(shells: Shell[]): boolean {
  return shells.some((s) => s.anom_percent_possible != null || s.cc_anom != null);
}

/** Labels for a resolution axis drawn in 1/d², where shells of equal volume are equally wide. */
const D_TICKS = [20, 10, 6, 4, 3, 2.5, 2, 1.8, 1.6, 1.5, 1.4, 1.3, 1.2, 1.1, 1, 0.9, 0.8, 0.7, 0.6];

export function resolutionAxis(shells: Shell[], dHigh: number | null | undefined): Record<string, unknown> {
  const lo = 1 / shells[0].d_res_low ** 2;
  const hi = 1 / shells[shells.length - 1].d_res_high ** 2;
  const span = hi - lo;
  const ticks: number[] = [];
  for (const d of D_TICKS) {
    const x = 1 / d ** 2;
    if (x < lo + span * 0.03 || x > hi - span * 0.06) continue;
    if (ticks.length && x - 1 / ticks[ticks.length - 1] ** 2 < span / 9) continue;
    ticks.push(d);
  }
  const at = ticks.map((d) => 1 / d ** 2);
  const text = ticks.map(String);
  if (dHigh != null && 1 / dHigh ** 2 <= hi * (1 + 1e-9)) {
    at.push(1 / dHigh ** 2);
    text.push(dHigh.toFixed(2));
  }
  return { title: { text: 'Resolution (Å)' }, range: [lo, hi], tickvals: at, ticktext: text };
}

/** A shell's place on the axis: the middle of its range in 1/d². */
export function middle(s: Shell): number {
  return (1 / s.d_res_low ** 2 + 1 / s.d_res_high ** 2) / 2;
}

type Of = (s: Shell) => number | null | undefined;

/** A figure of each shell as a trace: a line, with marks where some shells have none. */
function trace(name: string, shells: Shell[], of: Of): Record<string, unknown> {
  const y = shells.map((s) => of(s) ?? null);
  return {
    type: 'scatter',
    mode: y.includes(null) ? 'lines+markers' : 'lines',
    name,
    x: shells.map(middle),
    y,
    customdata: shells.map(shellRange),
  };
}

function shellRange(s: Shell): string {
  return `${fixed(s.d_res_low, 2)}–${fixed(s.d_res_high, 2)} Å`;
}

function line(y: number, label: string): Record<string, unknown> {
  return { type: 'line', xref: 'paper', x0: 0, x1: 1, y0: y, y1: y, line: { dash: 'dot' }, label: { text: label } };
}

export interface Titled {
  title: string;
  figure: Figure;
}

/** The two plots every reduction leads with: how good the data are, and how strong. */
export function shellFigures(summary: Reduce1): Titled[] {
  const shells = summary.statistics?.shells ?? [];
  if (shells.length < 2) return [];
  const x = resolutionAxis(shells, summary.resolution?.d_high);
  const has = (of: Of) => shells.some((s) => of(s) != null);
  const rule = summary.resolution?.rule;
  /** The usual mark, or the threshold that set the limit. */
  const mark = (kind: string, usual: number) =>
    rule?.kind === kind && rule.threshold != null ? line(rule.threshold, `${rule.threshold}: the limit’s rule`) : line(usual, String(usual));
  const out: Titled[] = [];

  const cc = has((s) => s.cc_half);
  const complete = has((s) => s.percent_possible);
  if (cc || complete) {
    const low = Math.min(0, Math.floor(Math.min(...shells.map((s) => s.cc_half ?? 0)) * 10) / 10);
    out.push({
      title: cc && complete ? 'CC½ and completeness by resolution' : cc ? 'CC½ by resolution' : 'Completeness by resolution',
      figure: {
        data: [
          ...(cc ? [trace('CC½', shells, (s) => s.cc_half)] : []),
          ...(complete ? [trace('Completeness', shells, (s) => (s.percent_possible != null ? s.percent_possible / 100 : null))] : []),
        ],
        layout: { xaxis: x, yaxis: { title: { text: 'Fraction' }, range: [low, 1] }, shapes: cc ? [mark('cc_half', 0.3)] : [] },
      },
    });
  }
  if (has((s) => s.mean_i_over_sigma)) {
    const other = summary.anisotropic;
    const theirs = other?.statistics.shells ?? [];
    const both = theirs.length > 1;
    const of: Of = (s) => s.mean_i_over_sigma;
    const all = both ? [...shells, ...theirs] : shells;
    const top = Math.max(...all.map((s) => of(s) ?? 0));
    const ends = {
      d_res_low: Math.max(...all.map((s) => s.d_res_low)),
      d_res_high: Math.min(...all.map((s) => s.d_res_high)),
    };
    const marked = mark('i_over_sigma', 2);
    out.push({
      title: both ? `I/σ(I): the ordinary cut and ${other!.program}’s` : 'I/σ(I) by resolution',
      figure: {
        data: both ? [trace('Ordinary cut', shells, of), trace(other!.program, theirs, of)] : [trace('I/σ(I)', shells, of)],
        layout: {
          xaxis: both ? resolutionAxis([ends], summary.resolution?.d_high) : x,
          yaxis: { title: { text: 'Mean I/σ(I)' }, range: [0, (top || 1) * 1.06] },
          shapes: top > Number(marked['y0']) ? [marked] : [],
        },
      },
    });
  }
  return out;
}

/** The rest, for those who ask: the R values, and the anomalous signal when reported. */
export function moreFigures(summary: Reduce1): Titled[] {
  const shells = summary.statistics?.shells ?? [];
  if (shells.length < 2) return [];
  const xaxis = resolutionAxis(shells, summary.resolution?.d_high);
  const drawn = (title: string, y: string, kinds: [string, Of][], range: (values: number[]) => [number, number]): Titled[] => {
    const have = kinds.filter(([, of]) => shells.some((s) => of(s) != null));
    if (!have.length) return [];
    const values = shells.flatMap((s) => have.map(([, of]) => of(s))).filter((v): v is number => v != null);
    const data = have.map(([name, of]) => trace(name, shells, of));
    return [{ title, figure: { data, layout: { xaxis, yaxis: { title: { text: y }, range: range(values) } } } }];
  };
  return [
    ...drawn(
      'R values by resolution',
      'R',
      [['Rmerge', (s) => s.r_merge], ['Rmeas', (s) => s.r_meas], ['Rpim', (s) => s.r_pim]],
      (v) => [0, Math.max(...v) * 1.05],
    ),
    ...drawn('Anomalous correlation by resolution', 'CCanom', [['CCanom', (s) => s.cc_anom]], (v) => [
      Math.min(0, Math.floor(Math.min(...v) * 10) / 10),
      1,
    ]),
    ...drawn('Anomalous completeness by resolution', 'Completeness (%)', [['Anomalous', (s) => s.anom_percent_possible]], () => [0, 100]),
  ];
}

/** CC½ by resolution, small, for a card. `to` is where the axis ends (Å), so that cards beside each other compare. */
export function smallCurve(shells: Shell[], to: number | null): Figure | null {
  const known = shells.filter((s) => s.cc_half != null);
  if (known.length < 2) return null;
  const end = 1 / Math.min(to ?? Infinity, ...known.map((s) => s.d_res_high)) ** 2;
  const ticks = D_TICKS.filter((d) => d <= 4 && 1 / d ** 2 <= end);
  return {
    data: [
      {
        ...trace('CC½', known, (s) => s.cc_half),
        hovertext: known.map((s) =>
          [
            s.mean_i_over_sigma != null ? `I/σ(I) ${fixed(s.mean_i_over_sigma, 1)}` : '',
            s.percent_possible != null ? `${fixed(s.percent_possible, 0)}% complete` : '',
          ]
            .filter(Boolean)
            .join('\n'),
        ),
      },
    ],
    layout: {
      xaxis: { title: { text: 'Resolution (Å)' }, range: [0, end], tickvals: ticks.map((d) => 1 / d ** 2), ticktext: ticks.map(String) },
      yaxis: { range: [Math.min(0, ...known.map((s) => s.cc_half!)), 1], tickvals: [0, 0.5, 1] },
    },
  };
}

/** Rows that set the ordinary cut beside an anisotropic one. */
const TREATMENT_ROWS: [string, (t: { statistics?: Statistics | null; resolution?: Resolution | null }) => string][] = [
  ['High resolution (Å)', (t) => fixed(t.resolution?.d_high, 2)],
  ['I/σ(I)', (t) => fixed(t.statistics?.overall.mean_i_over_sigma, 1)],
  ['CC½, outer shell', (t) => fixed(t.statistics?.outer.cc_half, 2)],
  ['Completeness (%)', (t) => fixed(t.statistics?.overall.percent_possible, 1)],
  ['within the anisotropic cut (%)', (t) => fixed(t.statistics?.overall.percent_possible_ellipsoidal, 1)],
  ['Unique reflections', (t) => count(t.statistics?.overall.number_unique)],
];

@Component({
  selector: 'r-reduce-view',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [Plot],
  template: `
    @let s = summary();
    @if (s.negative; as n) {
      <p class="note" role="status"><b>{{ reason(n.reason) }}:</b> {{ n.message }}</p>
    }
    @if (s.cell_symmetry; as cs) {
      <p class="sub cell">
        a {{ su(cs.cell.a.value, cs.cell.a.su) }} · b {{ su(cs.cell.b.value, cs.cell.b.su) }} ·
        c {{ su(cs.cell.c.value, cs.cell.c.su) }} Å ·
        α {{ su(cs.cell.alpha.value, cs.cell.alpha.su) }} · β {{ su(cs.cell.beta.value, cs.cell.beta.su) }} ·
        γ {{ su(cs.cell.gamma.value, cs.cell.gamma.su) }}°
      </p>
    }
    @if (headline().length) {
      <div class="kf" style="margin-top: 12px">
        @for (f of headline(); track f.label) {
          <div><b>{{ f.value }}</b><span>{{ f.label }}</span></div>
        }
      </div>
    }

    <ng-content />

    @if (figures().length) {
      <div class="g2">
        @for (f of figures(); track f.title) {
          <section class="card" [attr.aria-label]="f.title">
            <h2>{{ f.title }}</h2>
            <r-plot [figure]="f.figure" [label]="f.title" />
          </section>
        }
      </div>
    }

    <div class="g2">
      @if (s.statistics; as st) {
        <section class="card" aria-label="Overall, inner and outer shells">
          <h2>Overall, inner and outer shells</h2>
          <div class="tb">
            <table class="t">
              <thead>
                <tr>
                  <th scope="col"></th>
                  <th scope="col" class="n">Overall</th>
                  <th scope="col" class="n">Inner</th>
                  <th scope="col" class="n">Outer</th>
                </tr>
              </thead>
              <tbody>
                @for (r of shellRows(); track r.label) {
                  <tr>
                    <th scope="row">{{ r.label }}</th>
                    <td class="n">{{ r.of(st.overall) }}</td>
                    <td class="n">{{ r.of(st.inner) }}</td>
                    <td class="n">{{ r.of(st.outer) }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        </section>
      }
      <div>
        @if (s.anisotropic; as a) {
          <section class="card" aria-label="The two treatments">
            <h2>The two treatments</h2>
            <div class="tb">
              <table class="t">
                <thead><tr><th scope="col"></th><th scope="col" class="n">Ordinary</th><th scope="col" class="n">{{ a.program }}</th></tr></thead>
                <tbody>
                  @for (row of treatments(); track row[0]) {
                    <tr><th scope="row">{{ row[0] }}</th><td class="n">{{ row[1] }}</td><td class="n">{{ row[2] }}</td></tr>
                  }
                </tbody>
              </table>
            </div>
          </section>
        }
        @if (s.cell_symmetry; as cs) {
          <section class="card" aria-label="Symmetry">
            <h2>Symmetry</h2>
            <dl class="kv">
              <dt>Space group</dt>
              <dd>{{ cs.space_group.symbol }} (No. {{ cs.space_group.number }}), in the merged file’s setting</dd>
              @if (cs.laue_group) {
                <dt>Laue group</dt>
                <dd>
                  {{ cs.laue_group }}
                  @if (cs.laue_confidence != null) {
                    <span class="sub">(the program’s confidence {{ num(cs.laue_confidence, 3) }})</span>
                  }
                </dd>
              }
              <dt>Reindexed</dt>
              <dd>{{ cs.reindex || 'no' }}</dd>
              @if (cs.alternatives?.length) {
                <dt>Alternatives</dt>
                <dd>
                  @for (a of cs.alternatives ?? []; track $index) {
                    {{ a.space_group.symbol }} (No. {{ a.space_group.number }})@if (a.score != null) {
                      <span class="sub">, score {{ num(a.score, 3) }}</span>
                    }@if (!$last) {; }
                  }
                </dd>
              }
              @if (cs.ambiguous_screw_axes?.length) {
                <dt>Screw axes</dt>
                <dd>{{ cs.ambiguous_screw_axes!.join(', ') }}: not settled by the data</dd>
              }
              @if (cs.pseudo_symmetry) {
                <dt>Pseudo-symmetry</dt>
                <dd>{{ cs.pseudo_symmetry }}</dd>
              }
            </dl>
            @if (cs.alternatives?.length) {
              <p class="sub" style="margin: 8px 0 0">Alternatives are listed as the program gave them; this page does not rank them.</p>
            }
          </section>
        }
        @if (s.resolution; as r) {
          <section class="card" aria-label="Resolution">
            <h2>Resolution</h2>
            <dl class="kv">
              <dt>Limit</dt>
              <dd>{{ num(r.d_high, 2) }} Å <span class="sub">({{ rule(r) }})</span></dd>
              @for (e of r.estimates ?? []; track $index) {
                <dt>{{ criterion(e.criterion) }}{{ e.threshold != null ? ' ' + e.threshold : '' }}</dt>
                <dd>{{ e.d != null ? num(e.d, 2) + ' Å' : 'not reached' }}</dd>
              }
              @for (a of r.anisotropic ?? []; track $index) {
                <dt>Along {{ a.direction.join(', ') }}</dt>
                <dd>{{ num(a.d, 2) }} Å</dd>
              }
            </dl>
          </section>
        }
      </div>
    </div>

    @if (s.processing; as p) {
      <section class="card" aria-label="Processing">
        <h2>Processing</h2>
        <div class="g2">
          <dl class="kv">
            @if (p.images_used; as u) {
              <dt>Images</dt>
              <dd>
                {{ range(u.first, u.last) }} used,
                {{ p.images_rejected?.length ? rejected() : 'none rejected' }}
              </dd>
            }
            @if (p.fraction_indexed != null) {
              <dt>Indexed</dt>
              <dd>{{ num(p.fraction_indexed * 100, 1) }}% of spots</dd>
            }
            @if (p.mosaicity; as m) {
              <dt>Mosaicity</dt>
              <dd>{{ num(m.value, 3) }}{{ unit(m.unit) }} <span class="sub">({{ m.definition }})</span></dd>
            }
            @if (p.wilson_b != null) {
              <dt>Wilson B</dt>
              <dd>{{ num(p.wilson_b, 1) }} Å²</dd>
            }
            @if (p.geometry?.distance; as g) {
              <dt>Distance</dt>
              <dd>{{ num(g.refined, 2) }} mm @if (g.header != null) {<span class="sub">(header {{ num(g.header, 2) }})</span>}</dd>
            }
            @if (p.geometry?.beam_centre; as g) {
              <dt>Beam centre</dt>
              <dd>
                {{ num(g.refined[0], 2) }}, {{ num(g.refined[1], 2) }} mm
                @if (g.header) {<span class="sub">(header {{ num(g.header[0], 2) }}, {{ num(g.header[1], 2) }})</span>}
              </dd>
            }
            @if (p.geometry?.wavelength; as g) {
              <dt>Wavelength</dt>
              <dd>
                {{ num(g.refined, 5) }} Å
                @if (g.header != null && g.header !== g.refined) {<span class="sub">(header {{ num(g.header, 5) }})</span>}
              </dd>
            }
          </dl>
          <dl class="kv">
            @if (timing().length) {
              <dt>Time</dt>
              <dd>
                @for (t of timing(); track t.step) {
                  {{ t.step }} {{ secs(t.s) }}@if (!$last) { · }
                }
                <span class="sub">· {{ secs(total()) }} in all</span>
              </dd>
            }
            @for (e of extras(); track e.key) {
              <dt class="mono">{{ e.key }}</dt>
              <dd>{{ e.value }}</dd>
            }
          </dl>
        </div>
      </section>
    }

    @if (more().length) {
      <section class="card" aria-label="More by resolution">
        <details>
          <summary>R values{{ more().length > 1 ? ' and anomalous signal' : '' }} by resolution</summary>
          <div class="plots">
            @for (f of more(); track f.title) {
              <figure>
                <figcaption>{{ f.title }}</figcaption>
                <r-plot [figure]="f.figure" [label]="f.title" />
              </figure>
            }
          </div>
        </details>
      </section>
    }

    @if (s.statistics?.shells?.length) {
      <section class="card" aria-label="All shells">
        <details>
        <summary>All {{ s.statistics!.shells!.length }} shells, with every figure</summary>
        <div class="tb">
          <table class="t">
            <thead>
              <tr>
                @for (c of shellCols(); track c.label) {
                  <th scope="col" class="n">{{ c.label }}@if (c.unit) {<span class="unit"> {{ c.unit }}</span>}</th>
                }
              </tr>
            </thead>
            <tbody>
              @for (sh of s.statistics!.shells ?? []; track $index) {
                <tr>
                  @for (c of shellCols(); track c.label) {
                    <td class="n">{{ c.of(sh) }}</td>
                  }
                </tr>
              }
            </tbody>
          </table>
        </div>
        </details>
      </section>
    }
  `,
  styles: `
    .cell { margin: 2px 0 0; font-variant-numeric: tabular-nums; }
    .unit { font-weight: 400; }
    summary { cursor: pointer; color: var(--link); } summary + * { margin-top: 10px; }
    .plots { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: 10px 20px; }
    figure { margin: 0; min-width: 0; }
    figcaption { font-size: 13px; font-weight: 600; margin-bottom: 2px; }
    .g2 .kv { align-self: start; }
    @media (max-width: 640px) { .t tbody th { white-space: normal; } }
  `,
})
export class ReduceView {
  readonly summary = input.required<Reduce1>();

  protected readonly num = fixed;
  protected readonly su = (v: number, s: number | null | undefined) => withSu(v, s, 2);
  protected readonly range = images;
  protected readonly secs = seconds;
  protected readonly rule = ruleText;
  protected readonly reason = reasonText;
  protected readonly criterion = (c: string) => CRITERIA[c] ?? c;
  protected readonly unit = (u: string) => (/^deg/.test(u) ? '°' : ` ${u}`);

  protected readonly headline = computed(() => {
    const s = this.summary();
    const out: { value: string; label: string }[] = [];
    const st = s.statistics;
    if (!st) return s.resolution ? [{ value: `${fixed(s.resolution.d_high, 2)} Å`, label: `limit: ${ruleText(s.resolution)}` }] : out;
    const { overall: o, outer: u } = st;
    const outer = (v: number | null | undefined, text: string) => (v != null ? `, outer ${text}` : '');
    if (o.mean_i_over_sigma != null) {
      out.push({ value: fixed(o.mean_i_over_sigma, 1), label: `I/σ(I)${outer(u.mean_i_over_sigma, fixed(u.mean_i_over_sigma, 1))}` });
    }
    if (u.cc_half != null) out.push({ value: fixed(u.cc_half, 2), label: 'CC½, outer shell' });
    if (o.percent_possible != null) {
      out.push({ value: percent(o.percent_possible), label: `complete${outer(u.percent_possible, percent(u.percent_possible))}` });
    }
    if (o.multiplicity != null) out.push({ value: fixed(o.multiplicity, 1), label: 'multiplicity' });
    if (o.r_pim != null) out.push({ value: fixed(o.r_pim, 3), label: 'Rpim' });
    if (st.isa != null) out.push({ value: fixed(st.isa, 1), label: 'ISa' });
    return out;
  });

  protected readonly shellRows = computed(() => {
    const st = this.summary().statistics;
    if (!st) return ROWS;
    const three = [st.overall, st.inner, st.outer];
    return anomalous(three) ? [...ROWS, ...ANOMALOUS_ROWS.filter((r) => three.some((s) => r.of(s)))] : ROWS;
  });

  protected readonly shellCols = computed(() =>
    anomalous(this.summary().statistics?.shells ?? []) ? [...COLS, ...ANOMALOUS_COLS] : COLS,
  );

  protected readonly figures = computed(() => shellFigures(this.summary()));
  protected readonly more = computed(() => moreFigures(this.summary()));
  protected readonly treatments = computed(() => {
    const s = this.summary();
    const other = s.anisotropic;
    if (!other) return [];
    return TREATMENT_ROWS.map(([label, of]) => [label, of(s), of(other)]).filter((r) => r[1] || r[2]);
  });

  /** Steps in the order a reduction runs them; one this page does not know goes last. */
  protected readonly timing = computed(() =>
    Object.entries(this.summary().processing?.timing ?? {})
      .map(([step, s]) => ({ step, s }))
      .sort((a, b) => stepRank(a.step) - stepRank(b.step)),
  );

  protected readonly total = computed(() => this.timing().reduce((sum, t) => sum + t.s, 0));

  protected readonly extras = computed(() =>
    Object.entries(this.summary().extras ?? {}).map(([key, v]) => ({
      key,
      value: typeof v === 'number' ? (Number.isInteger(v) ? v.toLocaleString() : String(Number(v.toPrecision(4)))) : JSON.stringify(v),
    })),
  );

  protected rejected(): string {
    const list = this.summary().processing?.images_rejected ?? [];
    return (
      'rejected ' +
      list.map((r) => `${images(r.first, r.last)}${r.reason ? ` (${r.reason})` : ''}`).join(', ')
    );
  }
}
