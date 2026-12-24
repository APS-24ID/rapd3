/**
 * What the comparison page shows of a dataset's integrations (ADR 0024): a column for
 * each, a row for each figure, their curves on shared axes, and what makes two of them
 * not like for like. Everything is read from `reduce/1` summaries, whatever the pipeline.
 */
import type { ProcessingJob } from '../api/client';
import { between, count, fixed, images, seconds } from '../format';
import type { Figure } from '../result/plot';
import { middle, resolutionAxis, ruleText } from '../result/reduce-view';
import type { Reduce1, Resolution, Shell, Statistics } from '../result/reduce1';

/** The order of the columns: the standard one first, then as the rule queues them. */
const ORDER = ['mxi-reduce', 'rapd-integrate', 'dials', 'xia2', 'autoproc'];
/** A pipeline keeps its colour whichever others are there. */
const COLOURS: Record<string, string> = {
  'mxi-reduce': 'var(--run)',
  'rapd-integrate': 'var(--warn)',
  dials: 'var(--c5)',
  xia2: 'var(--ok)',
  autoproc: 'var(--c4)',
};

export interface Column {
  /** The job's id, with the treatment's name for a second column of one job. */
  key: string;
  pipeline: string;
  /** The program that treated the data a second way, as STARANISO; otherwise null. */
  treatment: string | null;
  colour: string;
  job: ProcessingJob;
  resultId: string | null;
  /** Whether its figures are a result's, or only what a running job has reached. */
  finished: boolean;
  summary: Reduce1;
  statistics: Statistics | null;
  resolution: Resolution | null;
}

/**
 * Each pipeline's job that stands for it: the one that runs, or else its last that was
 * not cancelled.
 */
export function integrations(jobs: ProcessingJob[]): ProcessingJob[] {
  const of = new Map<string, ProcessingJob>();
  for (const job of jobs) {
    if (job.question !== 'reduce') continue;
    const have = of.get(job.pipeline);
    if (have && (have.state === 'running' || job.state === 'cancelled')) continue;
    of.set(job.pipeline, job);
  }
  const rank = (j: ProcessingJob) => (ORDER.indexOf(j.pipeline) + ORDER.length + 1) % (ORDER.length + 1);
  return [...of.values()].sort((a, b) => rank(a) - rank(b));
}

/** The columns, from the jobs and the summaries of the results read so far. */
export function columns(jobs: ProcessingJob[], summaries: ReadonlyMap<string, Reduce1>): Column[] {
  return integrations(jobs).flatMap((job) => {
    const read = job.result_id ? summaries.get(job.result_id) : undefined;
    const summary = read ?? ((job.partial ?? {}) as Reduce1);
    const main: Column = {
      key: job.job_id,
      pipeline: job.pipeline,
      treatment: null,
      colour: COLOURS[job.pipeline] ?? 'var(--mute)',
      job,
      resultId: job.result_id,
      finished: read !== undefined,
      summary,
      statistics: summary.statistics ?? null,
      resolution: summary.resolution ?? null,
    };
    const other = summary.anisotropic;
    if (!other) return [main];
    return [
      main,
      {
        ...main,
        key: `${job.job_id} ${other.program}`,
        treatment: other.program,
        statistics: other.statistics,
        resolution: other.resolution,
      },
    ];
  });
}

export function nameOfColumn(c: Column): string {
  return c.treatment ? `${c.pipeline} · ${c.treatment}` : c.pipeline;
}

export interface Cell {
  text: string;
  /** The outer shell's figure, where the row has one. */
  outer: string;
  sub: string;
}

export interface Row {
  label: string;
  /** What the figure is, for those who ask. */
  hint?: string;
  cells: Cell[];
}

type Of = (c: Column) => Partial<Cell>;

const shellRow =
  (figure: (s: Shell) => string): Of =>
  ({ statistics }) => ({
    text: statistics?.overall ? figure(statistics.overall) : '',
    outer: statistics?.outer ? figure(statistics.outer) : '',
  });

const ROWS: { label: string; hint?: string; of: Of }[] = [
  {
    label: 'Space group',
    of: ({ summary }) => {
      const sg = summary.cell_symmetry?.space_group;
      return { text: sg?.symbol ?? '', sub: sg ? `No. ${sg.number}` : '' };
    },
  },
  {
    label: 'Cell (Å, °)',
    of: ({ summary }) => {
      const c = summary.cell_symmetry?.cell;
      if (!c) return {};
      return {
        text: [c.a, c.b, c.c].map((v) => fixed(v.value, 2)).join(' '),
        sub: [c.alpha, c.beta, c.gamma].map((v) => fixed(v.value, 1)).join(' '),
      };
    },
  },
  {
    label: 'Resolution (Å)',
    of: ({ statistics: s, resolution: r }) => ({
      text: s?.overall ? `${fixed(s.overall.d_res_low, 1)}–${fixed(s.overall.d_res_high, 2)}` : fixed(r?.d_high, 2),
      outer: s?.outer ? `${fixed(s.outer.d_res_low, 2)}–${fixed(s.outer.d_res_high, 2)}` : '',
    }),
  },
  { label: 'Limit set by', of: ({ resolution: r }) => ({ text: r ? ruleText(r) : '' }) },
  { label: 'Completeness (%)', of: shellRow((s) => fixed(s.percent_possible, 1)) },
  {
    label: 'within the anisotropic cut (%)',
    hint: 'Of the reflections inside the surface the data were cut at',
    of: shellRow((s) => fixed(s.percent_possible_ellipsoidal, 1)),
  },
  { label: 'Multiplicity', of: shellRow((s) => fixed(s.multiplicity, 1)) },
  { label: 'Rmeas', of: shellRow((s) => fixed(s.r_meas, 3)) },
  { label: 'Rpim', of: shellRow((s) => fixed(s.r_pim, 3)) },
  { label: 'CC½', of: shellRow((s) => fixed(s.cc_half, 3)) },
  { label: 'I/σ(I)', of: shellRow((s) => fixed(s.mean_i_over_sigma, 1)) },
  {
    label: 'ISa',
    hint: 'The I/σ(I) the error model allows the strongest reflections',
    of: ({ statistics: s }) => ({ text: fixed(s?.isa, 1) }),
  },
  { label: 'Anom. completeness (%)', of: shellRow((s) => fixed(s.anom_percent_possible, 1)) },
  { label: 'CCanom', of: shellRow((s) => fixed(s.cc_anom, 3)) },
  {
    label: 'Anom. slope',
    hint: 'Above 1 where there is anomalous signal',
    of: ({ statistics: s }) => ({ text: fixed(s?.overall?.anom_slope, 2) }),
  },
  { label: 'Unique reflections', of: shellRow((s) => count(s.number_unique)) },
  {
    label: 'Spots indexed',
    of: ({ summary }) => {
      const f = summary.processing?.fraction_indexed;
      return { text: f != null ? `${fixed(100 * f, 0)}%` : '' };
    },
  },
];

/** How long the job ran: its time in the queue is the site's, not the program's. */
export function took(job: ProcessingJob, now: number): string {
  const end = job.ended_at ? Date.parse(job.ended_at) : job.state === 'running' ? now : NaN;
  return Number.isNaN(end) ? '' : seconds(between(job.started_at, end));
}

/** The table's rows; one no column has a figure for is left out. */
export function rows(of: Column[], now: number): Row[] {
  const all = [
    ...ROWS,
    {
      label: 'Time taken',
      of: (c: Column) => ({ text: took(c.job, now), sub: c.treatment ? 'both together' : '' }),
    },
  ];
  return all
    .map((row) => ({
      label: row.label,
      hint: (row as { hint?: string }).hint,
      cells: of.map((c) => ({ text: '', outer: '', sub: '', ...row.of(c) })),
    }))
    .filter((r) => r.cells.some((c) => c.text));
}

const limitOf = (c: Column) => c.statistics?.overall?.d_res_high ?? c.resolution?.d_high ?? null;

const list = (names: string[]) =>
  names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : (names[0] ?? '');

/** What a reader must know before setting one column's figures against another's. */
export function notLikeForLike(of: Column[]): string[] {
  const done = of.filter((c) => c.finished && c.statistics?.overall);
  if (done.length < 2) return [];
  const out: string[] = [];
  const spread = (values: number[]) => Math.max(...values) - Math.min(...values);

  const limits = done.map(limitOf).filter((d): d is number => d !== null);
  if (limits.length > 1 && spread(limits) > 0.015) {
    out.push(
      `They are cut at different resolutions, from ${fixed(Math.min(...limits), 2)} to ${fixed(Math.max(...limits), 2)} Å. ` +
        'Weak data further out raise the overall Rmeas and lower I/σ(I), so a better figure may only mean a sooner cut. ' +
        'The plots compare them at the same resolution.',
    );
  }
  for (const c of done.filter((d) => d.treatment)) {
    out.push(
      `${c.treatment} cuts the data at a different resolution in each direction. Its limit is the best direction’s, ` +
        'its completeness over the whole sphere is low because the weak directions are left out, and its other ' +
        'figures are of the stronger data it kept.',
    );
  }
  const outer = done.map((c) => c.statistics!.outer).filter((s) => s?.d_res_low && s?.d_res_high);
  const width = (s: Shell) => (1 / s.d_res_high ** 2 - 1 / s.d_res_low ** 2) * s.d_res_high ** 2;
  const widths = outer.map(width);
  if (widths.length > 1 && Math.max(...widths) > 1.25 * Math.min(...widths)) {
    out.push(
      'Their outer shells, in brackets, are of different widths, as each program divides the data in its own way. ' +
        'A narrower shell looks worse.',
    );
  }
  const groups = new Map<number, string[]>();
  for (const c of done.filter((d) => !d.treatment)) {
    const n = c.summary.cell_symmetry?.space_group.number;
    if (n != null) groups.set(n, [...(groups.get(n) ?? []), c.pipeline]);
  }
  if (groups.size > 1) {
    const said = [...groups.values()].map((names) => {
      const c = done.find((d) => d.pipeline === names[0])!;
      return `${c.summary.cell_symmetry!.space_group.symbol} (${list(names)})`;
    });
    out.push(
      `They chose different space groups: ${list(said)}. Unless these differ only in their screw axes, ` +
        'the multiplicity, completeness and R values are of different symmetries.',
    );
  }
  const ranges = new Set(
    done.map((c) => c.summary.processing?.images_used).map((u) => (u ? images(u.first, u.last) : '')).filter(Boolean),
  );
  if (ranges.size > 1) out.push(`They used different images: ${list([...ranges])}.`);
  return out;
}

export interface Best {
  /** The columns marked: one, or those too close to tell apart. Empty when none can be named. */
  keys: string[];
  /** What it rests on, in a sentence or two. */
  text: string;
}

/** CC½ this near another's is the same: about the scatter of one shell. */
const SAME = 0.02;
/** Data that leave out more than this share of what another kept are not compared with it. */
const KEPT = 0.95;

/** The point group's class by the space group's number, for the groups proteins take. */
const CLASSES = [1, 3, 16, 75, 89, 143, 149, 168, 177, 195, 207];
const classOf = (n: number) => CLASSES.filter((first) => first <= n).at(-1);

/** The mean of a figure over the resolutions given (in 1/d²), between the shells' middles. */
function meanOver(shells: Shell[], of: (s: Shell) => number | null | undefined, from: number, to: number): number | null {
  const points = shells
    .map((s) => [middle(s), of(s)] as const)
    .filter((v): v is readonly [number, number] => v[1] != null)
    .sort((a, b) => a[0] - b[0]);
  if (points.length < 2) return null;
  let sum = 0;
  const steps = 8;
  for (let i = 0; i <= steps; i++) {
    const x = from + ((to - from) * i) / steps;
    const next = Math.min(Math.max(points.findIndex((v) => v[0] >= x), 1), points.length - 1);
    const [[x0, y0], [x1, y1]] = [points[next - 1], points[next]];
    sum += y0 + ((y1 - y0) * Math.min(Math.max((x - x0) / (x1 - x0), 0), 1));
  }
  return sum / (steps + 1);
}

/** Whether a column's shells have CC½ out to its own limit, so that it can be judged. */
function judged(c: Column): boolean {
  const shells = (c.statistics?.shells ?? []).filter((s) => s.cc_half != null);
  const limit = limitOf(c);
  return shells.length > 2 && limit !== null && Math.min(...shells.map((s) => s.d_res_high)) <= limit * 1.03;
}

/**
 * Which integration measured the crystal best, by CC½ at the resolutions they share.
 *
 * Overall figures depend on where each was cut, and I/σ(I) on each program's own idea of
 * σ, so neither can tell. All are compared over the outer part of what every one reaches;
 * those clearly beaten there are out, and the rest are compared again further out, where
 * only they reach. Null when there are not two to compare.
 */
export function best(of: Column[]): Best | null {
  const done = of.filter((c) => c.finished && c.job.state === 'succeeded');
  const whole = done.filter((c) => !c.treatment); // a direction-by-direction cut keeps only the strong data
  let left = whole.filter(judged);
  if (left.length < 2) return null;
  const groups = left.map((c) => c.summary.cell_symmetry?.space_group.number).filter((n) => n != null);
  if (new Set(groups.map(classOf)).size > 1) {
    return { keys: [], text: 'No best is named: the integrations chose different symmetries, which must be settled first.' };
  }
  const unjudged = whole.filter((c) => !judged(c)).map(nameOfColumn);
  const aside = [
    ...unjudged.map((name) => `${name}, which gives no CC½ out to its limit`),
    ...done.filter((c) => c.treatment).map((c) => `${c.treatment}, whose cut keeps only the stronger data`),
  ];
  const note = aside.length ? ` Not judged: ${aside.join('; ')}.` : '';

  for (;;) {
    const ends = left.map((c) => Math.max(...c.statistics!.shells!.filter((s) => s.cc_half != null).map(middle)));
    const to = Math.min(...ends);
    const from = 0.75 * to;
    const scored = left.map((c) => ({
      c,
      cc: meanOver(c.statistics!.shells!, (s) => s.cc_half, from, to) ?? -1,
      kept: meanOver(c.statistics!.shells!, (s) => s.percent_possible, from, to),
    }));
    const most = Math.max(...scored.map((s) => s.kept ?? 0));
    const fair = scored.filter((s) => s.kept === null || s.kept >= KEPT * most).sort((a, b) => b.cc - a.cc);
    const near = fair.filter((s) => fair[0].cc - s.cc < SAME);
    if (near.length === 1) {
      const range = `${fixed(1 / Math.sqrt(from), 2)}–${fixed(1 / Math.sqrt(to), 2)} Å`;
      const rival = fair[1];
      const won = rival
        ? `its CC½ is ${fixed(fair[0].cc, 2)} at ${range}, against ${fixed(rival.cc, 2)} for ${nameOfColumn(rival.c)}, the next best.`
        : `the others left out more of the data at ${range}.`;
      return { keys: [near[0].c.key], text: `${nameOfColumn(near[0].c)} has the best data: ${won}${note}` };
    }
    if (near.length === left.length) {
      return {
        keys: near.map((s) => s.c.key),
        text: `Too close to call between ${list(left.map(nameOfColumn))}: their CC½ is the same to ${SAME} at the resolutions they share.${note}`,
      };
    }
    left = near.map((s) => s.c);
  }
}

const CURVES: {
  title: string;
  y: Record<string, unknown>;
  of: (s: Shell) => number | null | undefined;
}[] = [
  { title: 'CC½', y: {}, of: (s) => s.cc_half },
  { title: 'I/σ(I)', y: { type: 'log' }, of: (s) => s.mean_i_over_sigma },
  { title: 'Rmeas', y: {}, of: (s) => s.r_meas },
  { title: 'Rpim', y: {}, of: (s) => s.r_pim },
  { title: 'Completeness (%)', y: { range: [0, 100] }, of: (s) => s.percent_possible },
  { title: 'Multiplicity', y: {}, of: (s) => s.multiplicity },
  { title: 'CCanom', y: {}, of: (s) => s.cc_anom },
];
/** An R value above this is of noise, and would flatten every other curve. */
const TOP_R = 2;

/** Each figure by resolution, every integration's curve on the same axes. */
export function curves(of: Column[]): { title: string; figure: Figure }[] {
  const drawn = of.filter((c) => (c.statistics?.shells?.length ?? 0) > 1);
  if (!drawn.length) return [];
  const all = drawn.flatMap((c) => c.statistics!.shells!);
  const ends = { d_res_low: Math.max(...all.map((s) => s.d_res_low)), d_res_high: Math.min(...all.map((s) => s.d_res_high)) };
  const x = resolutionAxis([ends], null);
  return CURVES.flatMap(({ title, y, of: figure }) => {
    const data = drawn
      .filter((c) => c.statistics!.shells!.some((s) => figure(s) != null))
      .map((c) => ({
        type: 'scatter',
        mode: 'lines+markers',
        name: nameOfColumn(c),
        x: c.statistics!.shells!.map(middle),
        y: c.statistics!.shells!.map((s) => figure(s) ?? null),
        line: { color: c.colour, ...(c.treatment ? { dash: 'dash' } : {}) },
      }));
    if (!data.length) return [];
    const values = data.flatMap((d) => d.y).filter((v): v is number => v !== null);
    const low = Math.min(0, Math.floor(Math.min(...values) * 10) / 10);
    const axis: Record<string, unknown> = { title: { text: title }, ...y };
    if (title.startsWith('CC')) axis['range'] = [low, 1];
    if (title.startsWith('R')) axis['range'] = [0, Math.min(TOP_R, Math.max(...values) * 1.05)];
    if (title === 'Multiplicity') axis['range'] = [0, Math.max(...values) * 1.08];
    return [{ title: `${title} by resolution`, figure: { data, layout: { xaxis: x, yaxis: axis } } }];
  });
}
