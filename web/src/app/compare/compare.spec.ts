import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { ProcessingJob } from '../api/client';
import { FakeHub, FakeStreams } from '../../testing/fakes';
import { DATASET_ID, eventAt, job, processing, reduceSummary, resultDocument } from '../../testing/fixtures';
import { HUB, OPEN_STREAM } from '../hub';
import type { Reduce1 } from '../result/reduce1';
import { best, columns, curves, integrations, notLikeForLike, rows, took } from './compare';
import { ComparePage } from './compare-page';

const NAMES = ['mxi-reduce', 'rapd-integrate', 'dials', 'xia2', 'autoproc'];

function run(pipeline: string, over: Partial<ProcessingJob> = {}): ProcessingJob {
  return job({
    job_id: `job-${pipeline}`,
    pipeline,
    standard: pipeline === 'mxi-reduce',
    state: 'succeeded',
    started_at: '2026-12-20T11:00:00Z',
    ended_at: '2026-12-20T11:06:40Z',
    result_id: `result-${pipeline}`,
    ...over,
  });
}

const base = () => reduceSummary() as unknown as Reduce1;

/** A summary cut at another limit. */
function cutAt(d: number): Reduce1 {
  const s = base();
  s.statistics!.overall.d_res_high = d;
  s.resolution = { d_high: d, rule: { kind: 'program_default', program: 'XDS' } };
  return s;
}

function withStaraniso(): Reduce1 {
  const s = base();
  const other = structuredClone(s.statistics!);
  Object.assign(other.overall, { d_res_high: 1.18, percent_possible: 61.2, percent_possible_ellipsoidal: 93.4 });
  return {
    ...s,
    anisotropic: {
      program: 'STARANISO',
      statistics: other,
      resolution: { d_high: 1.18, rule: { kind: 'program_default', program: 'STARANISO' } },
    },
  };
}

const read = (of: Record<string, Reduce1>) => new Map(Object.entries(of).map(([k, v]) => [`result-${k}`, v]));

describe('the integrations compared', () => {
  it('are the job that stands for each pipeline, the standard one first', () => {
    const jobs = [
      run('autoproc'),
      run('xia2', { job_id: 'old' }),
      run('xia2', { job_id: 'new' }),
      run('xia2', { job_id: 'cancelled', state: 'cancelled' }),
      run('mxi-reduce'),
      job({ pipeline: 'dimple', question: 'fit-ligand' }),
      run('another'),
    ];
    expect(integrations(jobs).map((j) => j.pipeline)).toEqual(['mxi-reduce', 'xia2', 'autoproc', 'another']);
    expect(integrations(jobs)[1].job_id).toBe('new');
  });

  it('give autoPROC’s two treatments a column each', () => {
    const cols = columns([run('autoproc')], read({ autoproc: withStaraniso() }));
    expect(cols.map((c) => c.treatment)).toEqual([null, 'STARANISO']);
    const table = rows(cols, 0);
    const row = (label: string) => table.find((r) => r.label.startsWith(label))!.cells;
    expect(row('Completeness').map((c) => c.text)).toEqual(['99.9', '61.2']);
    expect(row('within').map((c) => c.text)).toEqual(['', '93.4']);
    expect(row('Resolution').map((c) => c.text)).toEqual(['39.0–1.26', '39.0–1.18']);
    expect(row('Limit set by').map((c) => c.text)).toEqual(['CC½ falls to 0.3', 'STARANISO’s default']);
    expect(row('Time').map((c) => c.text)).toEqual(['6 min 40 s', '6 min 40 s']);
  });

  it('leave out a row that none has a figure for', () => {
    const labels = rows(columns([run('mxi-reduce')], read({ 'mxi-reduce': base() })), 0).map((r) => r.label);
    expect(labels).toContain('Rmeas');
    expect(labels).not.toContain('CCanom');
    expect(labels.some((l) => l.startsWith('within'))).toBe(false);
  });

  it('say where they are not like for like, and nothing where they are', () => {
    const two = [run('mxi-reduce'), run('rapd-integrate')];
    const notes = (a: Reduce1, b: Reduce1) => notLikeForLike(columns(two, read({ 'mxi-reduce': a, 'rapd-integrate': b })));
    expect(notes(base(), base())).toEqual([]);
    expect(notes(base(), cutAt(1.5)).join()).toContain('from 1.26 to 1.50 Å');

    const p1 = base();
    p1.cell_symmetry!.space_group = { number: 1, symbol: 'P 1' };
    expect(notes(base(), p1).join()).toContain('I 2 3 (mxi-reduce) and P 1 (rapd-integrate)');

    const wide = base();
    wide.statistics!.outer.d_res_low = 1.4;
    expect(notes(base(), wide).join()).toContain('outer shells');

    const fewer = base();
    fewer.processing!.images_used = { first: 1, last: 900, count: 900 };
    expect(notes(base(), fewer).join()).toContain('different images');

    const staraniso = columns([run('autoproc')], read({ autoproc: withStaraniso() }));
    expect(notLikeForLike(staraniso).join()).toContain('STARANISO cuts the data at a different resolution in each direction');
  });

  it('are drawn over each other on the same axes, each in its own colour', () => {
    const cols = columns([run('mxi-reduce'), run('autoproc')], read({ 'mxi-reduce': base(), autoproc: withStaraniso() }));
    const cc = curves(cols).find((c) => c.title.startsWith('CC½'))!;
    const lines = cc.figure.data as { name: string; line: { color: string; dash?: string } }[];
    expect(lines.map((d) => d.name)).toEqual(['mxi-reduce', 'autoproc', 'autoproc · STARANISO']);
    expect(lines[0].line.color).not.toBe(lines[1].line.color);
    expect(lines[2].line).toEqual({ color: lines[1].line.color, dash: 'dash' });
  });

  it('take as long as they ran, not as long as they waited', () => {
    expect(took(run('xia2', { queued_at: '2026-12-20T09:00:00Z' }), 0)).toBe('6 min 40 s');
    expect(took(run('xia2', { state: 'queued', started_at: null, ended_at: null }), 0)).toBe('');
  });
});

/** Shells to a limit, their CC½ falling to a half at `half`, Å. */
function falling(limit: number, half: number, over: Partial<{ complete: number; group: number }> = {}): Reduce1 {
  const s = cutAt(limit);
  const n = 20;
  const edge = (i: number) => (i ? Math.sqrt((n * limit ** 2) / i) : 50);
  s.statistics!.shells = Array.from({ length: n }, (_, i) => {
    const mid = (i + 0.5) / n / limit ** 2;
    return {
      ...s.statistics!.overall,
      d_res_low: edge(i),
      d_res_high: edge(i + 1),
      cc_half: 1 / (1 + Math.exp(30 * (mid - 1 / half ** 2))),
      percent_possible: over.complete ?? 99,
    };
  });
  if (over.group) s.cell_symmetry!.space_group = { number: over.group, symbol: 'P 4' };
  return s;
}

describe('the best integration', () => {
  const of = (summaries: Record<string, Reduce1>) => {
    const cols = columns(Object.keys(summaries).map((n) => run(n)), read(summaries));
    return best(cols);
  };

  it('is the one whose CC½ holds up where they overlap, wherever each was cut', () => {
    const got = of({ 'mxi-reduce': falling(1.3, 1.45), xia2: falling(1.4, 1.35) })!;
    expect(got.keys).toEqual(['job-xia2']);
    expect(got.text).toContain('against');
    expect(got.text).toContain('for mxi-reduce');
  });

  it('is looked for further out between those that agree', () => {
    const got = of({ 'rapd-integrate': falling(1.8, 1.7), dials: falling(1.25, 1.35), xia2: falling(1.22, 1.3) })!;
    expect(got.keys).toEqual(['job-xia2']);
    expect(got.text).toContain('for dials');
  });

  it('is not named between equals', () => {
    const got = of({ dials: falling(1.25, 1.35), xia2: falling(1.25, 1.351) })!;
    expect(got.keys).toEqual(['job-dials', 'job-xia2']);
    expect(got.text).toContain('Too close to call');
  });

  it('does not reward leaving data out', () => {
    const got = of({ dials: falling(1.3, 1.4), xia2: falling(1.3, 1.3, { complete: 70 }) })!;
    expect(got.keys).toEqual(['job-dials']);
    const other = falling(1.3, 1.4);
    const cut = { ...other, anisotropic: { program: 'STARANISO', statistics: falling(1.2, 1.2).statistics!, resolution: other.resolution! } };
    const both = of({ autoproc: cut, dials: falling(1.3, 1.45) })!;
    expect(both.keys).toEqual(['job-autoproc']);
    expect(both.text).toContain('Not judged: STARANISO');
  });

  it('waits for the symmetry to be settled, and for two to compare', () => {
    const got = of({ dials: falling(1.3, 1.4, { group: 75 }), xia2: falling(1.3, 1.4, { group: 92 }) })!;
    expect(got.keys).toEqual([]);
    expect(got.text).toContain('different symmetries');
    expect(of({ dials: falling(1.3, 1.4) })).toBeNull();
  });
});

describe('the comparison page', () => {
  async function open(hub: FakeHub) {
    const streams = new FakeStreams();
    TestBed.configureTestingModule({
      providers: [
        provideZonelessChangeDetection(),
        provideRouter([]),
        { provide: HUB, useValue: hub },
        { provide: OPEN_STREAM, useValue: streams.open },
      ],
    });
    const fixture = TestBed.createComponent(ComparePage);
    fixture.componentRef.setInput('id', DATASET_ID);
    await fixture.whenStable();
    return { page: fixture.nativeElement as HTMLElement, streams, settle: () => fixture.whenStable() };
  }

  function hubWith(jobs: ProcessingJob[]) {
    const hub = new FakeHub();
    hub.reads = [{ data: processing(jobs), seq: 10 }];
    const asked: string[] = [];
    hub.result = async (id: string) => {
      asked.push(id);
      return resultDocument({ result_id: id });
    };
    return { hub, asked };
  }

  it('fills a column in when its job finishes, and links it to its result', async () => {
    const waiting = { state: 'queued', result_id: null, started_at: null, ended_at: null };
    const { hub, asked } = hubWith([run('mxi-reduce'), ...NAMES.slice(1).map((n) => run(n, waiting))]);
    const { page, streams, settle } = await open(hub);
    expect(asked).toEqual(['result-mxi-reduce']);
    expect(page.textContent).toContain('1 of 5 finished');
    expect(page.querySelectorAll('thead th[scope="col"]').length).toBe(5);
    const links = () => [...page.querySelectorAll('.states a')].map((a) => a.getAttribute('href'));
    expect(links()).toEqual(['/results/result-mxi-reduce']);

    streams.send(eventAt(11, 'job.started', '2026-12-20T11:10:00Z', { job_id: 'job-xia2', worker: 'w' }));
    const partial = { cell_symmetry: base().cell_symmetry };
    streams.send(
      eventAt(12, 'job.step', '2026-12-20T11:11:00Z', { job_id: 'job-xia2', step: 'index', summary_partial: partial }),
    );
    await settle();
    expect(page.textContent).toContain('running, after index');
    expect(page.querySelector('td.sofar')).not.toBeNull();
    expect(page.textContent).toContain('may change');

    streams.send(
      eventAt(13, 'job.finished', '2026-12-20T11:16:40Z', {
        job_id: 'job-xia2',
        outcome: 'succeeded',
        result_id: 'result-xia2',
      }),
    );
    await settle();
    expect(asked).toEqual(['result-mxi-reduce', 'result-xia2']);
    expect(links()).toContain('/results/result-xia2');
    expect(page.textContent).toContain('2 of 5 finished');
  });

  it('says why a column has no figures', async () => {
    const { hub } = hubWith([
      run('mxi-reduce'),
      run('xia2', { state: 'failed', result_id: null, reason: 'the images could not be read' }),
      run('autoproc', { state: 'queued', result_id: null, waiting: { message: 'No worker takes autoproc.' } }),
    ]);
    const { page } = await open(hub);
    expect(page.textContent).toContain('the images could not be read');
    expect(page.textContent).toContain('No worker takes autoproc.');
  });

  it('says so when nothing has integrated the dataset', async () => {
    const { page } = await open(hubWith([]).hub);
    expect(page.textContent).toContain('has not been integrated');
  });
});
