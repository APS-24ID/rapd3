import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import {
  DATASET_ID,
  dataset,
  FIT_ID,
  PARTIAL_AFTER_INDEX,
  REDUCE_ID,
  eventAt,
  job,
  processing,
} from '../../testing/fixtures';
import { FakeHub, FakeStreams } from '../../testing/fakes';
import { HUB, LiveMark, OPEN_STREAM } from '../hub';
import { DatasetPage } from './dataset-page';

const T = (s: number) => `2026-12-20T10:59:${String(s).padStart(2, '0')}Z`;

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
  const fixture = TestBed.createComponent(DatasetPage);
  fixture.componentRef.setInput('id', DATASET_ID);
  await fixture.whenStable();
  const page = fixture.nativeElement as HTMLElement;
  const settle = () => fixture.whenStable();
  const card = (name: string) => page.querySelector(`section[aria-label="${name}"]`) as HTMLElement;
  return { fixture, page, streams, settle, card };
}

describe('the dataset page', () => {
  it('reads the state and the past events, then follows the stream from the read’s seq', async () => {
    const hub = new FakeHub();
    const running = job({ state: 'running', worker: 'studio-1', started_at: T(18), step: 'index', partial: PARTIAL_AFTER_INDEX });
    hub.reads = [{ data: processing([running]), seq: 41 }];
    hub.past = [
      eventAt(38, 'job.started', T(18), { worker: 'studio-1' }),
      eventAt(39, 'job.step', T(21), { step: 'find spots' }),
      eventAt(40, 'job.step', T(23), { step: 'index' }),
    ];
    const { page, streams, card } = await open(hub);

    expect(hub.asked).toEqual([`processing ${DATASET_ID}`, `events ${DATASET_ID}`]);
    expect(streams.opened.length).toBe(1);
    expect(streams.last).toMatchObject({ after: 41, datasetId: DATASET_ID });
    expect(streams.last.kinds).toContain('job.step');

    expect(page.querySelector('h1')?.textContent).toContain('ins_c4_master.h5');
    const reduce = card('mxi-reduce');
    const steps = [...reduce.querySelectorAll('.steps li b')].map((b) => b.textContent?.trim());
    expect(steps).toEqual(['find spots', 'index', 'next step']);
    expect(reduce.querySelector('.steps li .n')?.textContent).toContain('3 s');
    expect(reduce.querySelector('.part')?.textContent).toContain('In progress, after index');
    expect(reduce.querySelector('.part')?.textContent).toContain('I 2 3');
    expect(reduce.querySelector('.part')?.textContent).toContain('96%');
  });

  it('draws each event as it arrives, and fetches the result’s figures once when it finishes', async () => {
    const hub = new FakeHub();
    hub.reads = [{ data: processing([job()]), seq: 5 }];
    const { page, streams, settle, card } = await open(hub);
    expect(card('mxi-reduce').querySelector('r-state .chip')?.textContent).toContain('queued');

    streams.send(eventAt(6, 'job.started', T(18), { worker: 'studio-1' }));
    streams.send(eventAt(7, 'job.step', T(23), { step: 'index', summary_partial: PARTIAL_AFTER_INDEX }));
    streams.send({
      ...eventAt(8, 'job.queued', T(23), { pipeline: 'dimple-refine', question: 'fit-ligand', standard: false, waits_for: REDUCE_ID }),
      job_id: FIT_ID,
    });
    await settle();
    expect(card('mxi-reduce').querySelector('r-state .chip')?.textContent).toContain('running');
    expect(card('mxi-reduce').textContent).toContain('studio-1');
    expect(card('dimple-refine').textContent).toContain('Waits for mxi-reduce');

    const finished = job({
      state: 'succeeded',
      result_id: 'r1',
      used_by: [FIT_ID],
      result: {
        result_id: 'r1',
        attempt: 1,
        question: 'reduce',
        outcome: 'succeeded',
        created: T(50),
        record_hash: 'h',
        space_group_number: 197,
        space_group: 'I 2 3',
        d_high: 1.26,
        percent_possible: 100,
        negative_reason: null,
        negative_message: null,
        lattice: null,
        r_free: null,
        supersedes: null,
        superseded_by: null,
      },
    });
    hub.reads = [{ data: processing([finished, job({ job_id: FIT_ID, pipeline: 'dimple-refine' })]), seq: 9 }];
    streams.send(eventAt(9, 'job.finished', T(50), { outcome: 'succeeded', result_id: 'r1' }));
    await settle();
    await settle();
    const reduce = card('mxi-reduce');
    expect(reduce.querySelector('r-state .chip')?.textContent).toContain('succeeded');
    expect(reduce.querySelector('.kf')?.textContent).toContain('1.26 Å');
    expect(reduce.querySelector('a[href="/results/r1"]')).not.toBeNull();
    expect(hub.asked.filter((a) => a.startsWith('processing')).length).toBe(2);
    // the stream was not opened again: the figures came from one read
    expect(streams.opened.length).toBe(1);
    const listed = [...page.querySelectorAll('tbody tr td.mono:nth-child(2)')].map((t) => t.textContent);
    expect(listed.slice(0, 2)).toEqual(['job.finished', 'job.queued']);
  });

  it('shows a negative result’s reason in words, and a failure’s reason', async () => {
    const hub = new FakeHub();
    const negative = job({
      state: 'negative',
      result_id: 'r2',
      result: {
        result_id: 'r2',
        attempt: 1,
        question: 'reduce',
        outcome: 'negative',
        created: T(50),
        record_hash: 'h',
        space_group_number: null,
        space_group: null,
        d_high: null,
        percent_possible: null,
        negative_reason: 'could_not_index',
        negative_message: 'Could not index: 4% of 1,210 spots indexed',
        lattice: null,
        r_free: null,
        supersedes: null,
        superseded_by: null,
      },
    });
    const failed = job({ job_id: FIT_ID, pipeline: 'dimple-refine', state: 'failed', reason: 'cell 6% from the model’s' });
    hub.reads = [{ data: processing([negative, failed]), seq: 3 }];
    const { card } = await open(hub);
    expect(card('mxi-reduce').textContent).toContain('Could not index: 4% of 1,210 spots indexed');
    expect(card('dimple-refine').textContent).toContain('cell 6% from the model’s');
  });

  it('says when the hub refuses, and opens no stream', async () => {
    const hub = new FakeHub();
    hub.failWith = new Error('404: no dataset');
    const { page, streams } = await open(hub);
    expect(page.querySelector('[role=alert]')?.textContent).toContain('404: no dataset');
    expect(streams.opened.length).toBe(0);
  });

  it('shows the stream’s state in the header’s mark, and closes the stream when left', async () => {
    const hub = new FakeHub();
    hub.reads = [{ data: processing([]), seq: 1 }];
    const { fixture, streams } = await open(hub);
    const mark = TestBed.inject(LiveMark);
    streams.live({ kind: 'live' });
    expect(mark.live()).toEqual({ kind: 'live' });
    fixture.destroy();
    expect(streams.last.closed).toBe(true);
    expect(mark.live()).toBeNull();
  });

  it('says a snapshot is one, with its wedges, and links to the runs of its sample after it', async () => {
    const hub = new FakeHub();
    const wedges = [
      { start: 290, width: 1, images: 1 },
      { start: 380, width: 1, images: 1 },
    ];
    const snapshot = dataset({ kind: 'snapshot', sample_id: 'sample-1', wedges, created: '2026-12-21T20:23:51+00:00' });
    hub.reads = [{ data: { ...processing([]), dataset: snapshot }, seq: 3 }];
    const later = dataset({ dataset_id: 'r2', created: '2026-12-21T20:50:00+00:00' });
    const earlier = dataset({ dataset_id: 'r1', created: '2026-12-21T19:56:00+00:00' });
    hub.sampleDatasets.set('sample-1/run', { data: { datasets: [later, earlier], next: null }, seq: 3 });
    const { page, card, settle } = await open(hub);
    await settle();
    expect(page.textContent).toContain('Snapshot · 2 images: 290° and 380°, 1° each');
    expect(hub.asked).toContain('datasets sample=sample-1 kind=run');
    const runs = card('Runs of this sample after it');
    expect([...runs.querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual(['/datasets/r2']);
  });

  it('links a run to the snapshots of its sample taken before it, and a lattice as its figure', async () => {
    const hub = new FakeHub();
    const run = dataset({ sample_id: 'sample-1', created: '2026-12-21T20:30:00+00:00' });
    hub.reads = [{ data: { ...processing([]), dataset: run }, seq: 3 }];
    hub.sampleDatasets.set('sample-1/snapshot', { data: { datasets: [], next: null }, seq: 3 });
    const { page, card, settle } = await open(hub);
    await settle();
    expect(page.textContent).not.toContain('Snapshot ·');
    expect(card('Snapshots of this sample').textContent).toContain('No snapshot of this sample before this run.');
  });

  it('says what the crystal seems to be once the last fit has ended, on the card of the search', async () => {
    const hub = new FakeHub();
    const over = { state: 'succeeded', question: 'assess', pipeline: 'find-structure', standard: false, result_id: 'r7' };
    const found = job({ job_id: 'a1', ...over });
    hub.reads = [{ data: processing([job(), found]), seq: 5 }];
    const { page, streams, settle, card } = await open(hub);
    expect(page.textContent).not.toContain('Already published');
    const known = { confirmed: true, source: 'pdb', entry: '1LR2', protein: 'Thaumatin I', r_free: 0.193, result_id: 'r7' };
    hub.reads = [{ data: { ...processing([job(), found]), known_structure: known }, seq: 6 }];
    streams.send(eventAt(6, 'job.finished', T(40), { outcome: 'failed' })); // it leaves no result
    await settle();
    await settle();
    expect(card('find-structure').querySelector('.note')?.textContent).toBe('Already published: Thaumatin I (PDB 1LR2), R-free 0.193');
    expect(card('find-structure').querySelector('.foot a')?.getAttribute('href')).toBe('/results/r7');
    expect(card('mxi-reduce').textContent).not.toContain('Already published');
  });

  it('leads to the comparison once more than one integration is there', async () => {
    const hub = new FakeHub();
    hub.reads = [{ data: processing([job()]), seq: 5 }];
    const { page, streams, settle } = await open(hub);
    expect(page.textContent).not.toContain('Compare its');
    streams.send(eventAt(6, 'job.queued', T(30), { job_id: 'x', pipeline: 'xia2', question: 'reduce' }));
    await settle();
    const link = [...page.querySelectorAll('a')].find((a) => a.textContent?.includes('Compare its 2 integrations'));
    expect(link?.getAttribute('href')).toBe(`/datasets/${DATASET_ID}/compare`);
  });
});
