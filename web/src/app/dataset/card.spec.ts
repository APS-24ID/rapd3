import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { ProcessingJob, ResultFigures } from '../api/client';
import { FakeHub, FakeStreams } from '../../testing/fakes';
import {
  DATASET_ID,
  FIT_ID,
  characteriseSummary,
  fitSummary,
  job,
  pictureJob,
  processing,
  reduceSummary,
  strategy,
} from '../../testing/fixtures';
import { HUB, OPEN_STREAM } from '../hub';
import { cardOf, carded, curvesEnd } from './card';
import { DatasetPage } from './dataset-page';

const figures = (over: Partial<ResultFigures> = {}): ResultFigures => ({
  result_id: 'r1', attempt: 1, question: 'reduce', outcome: 'succeeded', created: '2026-12-20T11:00:00Z', record_hash: 'h',
  space_group_number: 197, space_group: 'I 2 3', d_high: 1.26, percent_possible: 99.9, negative_reason: null,
  negative_message: null, lattice: null, r_free: null, supersedes: null, superseded_by: null, ...over,
});
const done = (over: Partial<ProcessingJob> = {}) =>
  job({
    state: 'succeeded', worker: 'studio-1', started_at: '2026-12-20T10:59:18Z', ended_at: '2026-12-20T11:02:09Z',
    result_id: 'r1', result: figures(), ...over,
  });
const FIT = { job_id: FIT_ID, question: 'fit-ligand', pipeline: 'dimple-refine', standard: false, result_id: 'r2' };

async function open(jobs: ProcessingJob[], ready: (hub: FakeHub) => void = () => {}) {
  const hub = new FakeHub();
  hub.reads = [{ data: processing(jobs), seq: 5 }];
  ready(hub);
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: new FakeStreams().open },
    ],
  });
  const fixture = TestBed.createComponent(DatasetPage);
  fixture.componentRef.setInput('id', DATASET_ID);
  await fixture.whenStable();
  const page = fixture.nativeElement as HTMLElement;
  return { hub, page, card: (name: string) => page.querySelector(`section[aria-label="${name}"]`) as HTMLElement };
}

const summary = (question: string, version: string, of: Record<string, unknown>, id = 'r1') => ({
  result_id: id, question, outcome: 'succeeded', summary_version: version, summary: of,
  programs: [{ name: 'mxi', version: '1.3.5' }, { name: 'gemmi', version: '0.7' }],
});

describe('a result’s card', () => {
  it('gives a reduction at a glance, reading its summary once', async () => {
    const { hub, card } = await open([done()], (h) => h.summaries.set('r1', summary('reduce', 'reduce/1', reduceSummary())));
    const c = card('mxi-reduce');
    expect(hub.asked.filter((a) => a === 'summary r1').length).toBe(1);
    expect(c.querySelector('h2')?.textContent?.replace(/\s+/g, ' ').trim()).toBe('mxi standard mxi-reduce');
    expect(c.querySelector('.big')?.textContent).toBe('I23 1.26 Å');
    expect(c.querySelector('.cell')?.textContent).toBe('78.1 · 78.1 · 78.1 Å');
    expect([...c.querySelectorAll('.kf > div')].map((d) => d.textContent)).toEqual([
      '17.9I/σ(I), outer 0.8', '0.31CC½, outer shell', '99.9%complete, outer 99.9%', '0.018Rpim, ×20',
    ]);
    expect(c.querySelector('svg')?.getAttribute('aria-label')).toBe('CC½ by resolution');
    expect(c.querySelector('.say')?.textContent).toBe('I23 and I2₁3 fit equally well. A model settles it.');
    expect(c.querySelector('.foot span')?.textContent).toBe('2 min 51 s · v1.3.5 · on studio-1');
    expect(c.querySelector('.foot a')?.getAttribute('href')).toBe('/results/r1');
    // how it ran is there for those who ask
    expect(c.querySelector('details')?.open).toBe(false);
    expect(c.querySelector('details')?.textContent).toContain('attempt 1');
  });

  it('falls back to the figures the page has when the summary cannot be read, or is not known', async () => {
    const { card } = await open([done()]);
    expect(card('mxi-reduce').querySelector('.kf')?.textContent).toContain('1.26 Å');
    expect(card('mxi-reduce').querySelector('.foot a')).not.toBeNull();
    TestBed.resetTestingModule();
    const later = await open([done()], (h) => h.summaries.set('r1', summary('reduce', 'reduce/2', {})));
    expect(later.card('mxi-reduce').querySelector('.kf')?.textContent).toContain('I 2 3');
  });

  it('gives a fit’s three first sites, and leads to its pictures, which have no card', async () => {
    const jobs = (state: string) => [done(FIT), pictureJob({ state })];
    const ready = (h: FakeHub) => h.summaries.set('r2', summary('fit-ligand', 'fit-ligand/1', fitSummary(), 'r2'));
    const { page, card } = await open(jobs('succeeded'), ready);
    const c = card('dimple-refine');
    expect(c.querySelector('.big')?.textContent).toBe('R-free 0.214 R 0.192');
    expect([...c.querySelectorAll('tbody tr')].map((r) => r.textContent)).toEqual([
      '14.8σ36 Å³Ser A36', '4.7σ20 Å³Ser A41', '4.1σ12 Å³Ser A50',
    ]);
    expect(c.textContent).toContain('1 more site.');
    expect(c.textContent).toContain('a free set not matched to the model');
    expect(page.querySelector('a[href="/results/r2#pictures"]')?.textContent).toBe('With pictures');
    expect(card('dimple-pictures')).toBeNull();
    TestBed.resetTestingModule();
    expect((await open(jobs('running'), ready)).card('dimple-refine').textContent).toContain('pictures are being drawn');
  });

  it('says what sherd takes each site for, and whether it trusts the model', () => {
    const extras = { 'sherd.status': 'suspect', 'sherd.looks_like': ['ion-like', null, 'model error'] };
    const c = cardOf('fit-ligand/1', { ...fitSummary(), extras })!;
    expect(c.table?.rows.map((r) => r[2])).toEqual(['Ser A36: ion-like', 'Ser A41', 'Ser A50: model error']);
    expect(c.says[0]).toContain('sherd does not trust this model.');
  });

  it('gives a snapshot’s images, and its plan or why there is none', () => {
    const c = cardOf('characterise/1', characteriseSummary())!;
    expect([c.headline, c.beside, c.line]).toEqual(['Primitive tetragonal', 'about 2.0 Å', '57.7 · 57.7 · 149.8 Å']);
    expect(c.figures.map((f) => f.value)).toEqual(['2', '1,953', '95%']);
    expect(c.table?.rows).toEqual([['290°', '1,030', '99.8%'], ['20°', '923', '89%']]);
    expect(c.says).toEqual(['No collection plan: DIALS is not installed on this worker.']);
    const planned = cardOf('characterise/1', { ...characteriseSummary(), strategy: strategy() })!;
    expect(planned.says).toEqual(['Plan: 940 images of 0.1°, from 211° for 94°, to about 1.52 Å.']);
  });

  it('gives the structure a search found, and those it was told from', () => {
    const candidates = [
      { source: 'pdb', entry: '1LR2', protein: 'Thaumatin I', correlation: 0.781 },
      { source: 'pdb', entry: '1BIK', protein: 'Bikunin', correlation: 0.024 },
      { source: 'pdb', entry: '9ZZZ', problem: 'could not be fetched' },
    ];
    const known_structure = { looked_in: 'table', table_date: '2026-12-25', chosen: 0, clear: true, candidates };
    const c = cardOf('assess/1', { known_structure })!;
    expect([c.headline, c.beside, c.line]).toEqual(['Thaumatin I', '1LR2', 'From the PDB, as of 2026-12-25']);
    expect(c.figures.map((f) => f.value)).toEqual(['0.78', '2']);
    expect(c.table?.rows[1]).toEqual(['0.02', '1BIK', 'Bikunin']);
    expect(c.says).toEqual([]);
    const own = { looked_in: 'own', chosen: 0, clear: false, candidates: [{ source: 'own', correlation: 0.2 }] };
    const unclear = cardOf('assess/1', { known_structure: own })!;
    expect([unclear.headline, unclear.beside]).toEqual(['Your group’s earlier model', '']);
    expect(unclear.says[0]).toContain('Not a clear match');
  });

  it('takes whatever a summary leaves out as missing', () => {
    for (const version of ['assess/1', 'reduce/1', 'fit-ligand/1', 'characterise/1']) expect(cardOf(version, {})).not.toBeNull();
    expect(cardOf('other/1', {})).toBeNull();
  });
});

describe('the order of the cards', () => {
  it('is a snapshot, the standard reduction, the known structure, the fits, then the comparisons', () => {
    const jobs = [
      job({ job_id: '1', pipeline: 'xia2', standard: false }),
      pictureJob(),
      job({ job_id: '2', pipeline: 'sherd-place', question: 'fit-ligand', standard: false }),
      job({ job_id: '3', pipeline: 'dials', standard: false }),
      job({ job_id: '4', pipeline: 'mxi-reduce' }),
      job({ job_id: '5', pipeline: 'mxi-characterise', question: 'characterise' }),
      job({ job_id: '6', pipeline: 'find-structure', question: 'assess', standard: false }),
    ];
    expect(carded(jobs).map((j) => j.pipeline)).toEqual(['mxi-characterise', 'mxi-reduce', 'find-structure', 'sherd-place', 'dials', 'xia2']);
  });

  it('ends their curves at the best resolution any reached', () => {
    expect(curvesEnd([done(), done({ result: figures({ d_high: 1.5 }) }), job()])).toBe(1.26);
    expect(curvesEnd([job()])).toBeNull();
  });

  it('shows a pipeline it does not know by its own name, once', async () => {
    const { card } = await open([job({ pipeline: 'new-program', standard: false })]);
    expect(card('new-program').querySelector('h2')?.textContent?.trim()).toBe('new-program');
  });
});
