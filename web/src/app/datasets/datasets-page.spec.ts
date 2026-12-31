import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { dataset, event, job } from '../../testing/fixtures';
import { FakeHub, FakeStreams } from '../../testing/fakes';
import type { Processing, ProcessingJob } from '../api/client';
import { HUB, OPEN_STREAM } from '../hub';
import { PACE } from '../live/follow';
import { DatasetsPage } from './datasets-page';

const row = (id: string, over = {}, jobs: ProcessingJob[] = []): Processing => ({
  dataset: dataset({ dataset_id: id, ...over }),
  jobs,
  known_structure: null,
});

async function open(hub: FakeHub, inputs: { before?: string; beamline?: string } = {}) {
  const streams = new FakeStreams();
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: streams.open },
      { provide: PACE, useValue: { gatherMs: 5, idleMs: 1e9 } },
    ],
  });
  const fixture = TestBed.createComponent(DatasetsPage);
  for (const [name, value] of Object.entries(inputs)) fixture.componentRef.setInput(name, value);
  await fixture.whenStable();
  const settle = async () => {
    await new Promise((done) => setTimeout(done, 20));
    await fixture.whenStable();
  };
  return { fixture, page: fixture.nativeElement as HTMLElement, streams, settle };
}

const names = (page: HTMLElement) => [...page.querySelectorAll('tbody .name a')].map((a) => a.textContent);
const pager = (page: HTMLElement) =>
  [...page.querySelectorAll('.pager a')].map((a) => [a.textContent, a.getAttribute('href')]);

describe('the list of datasets', () => {
  it('shows a page, newest first, with a link to the older one', async () => {
    const hub = new FakeHub();
    const a = row('a', { locations: [{ storage: 's', key: 'x/new_master.h5', original: true, added: null }] });
    hub.rows.set('', { data: { datasets: [a, row('b')], next: 'b' }, seq: 12 });
    const { page, streams } = await open(hub);
    expect(names(page)).toEqual(['new_master.h5', 'ins_c4_master.h5']);
    expect(page.querySelector('a[href="/datasets/a"]')).not.toBeNull();
    expect(pager(page)).toEqual([['Older', '/datasets?before=b']]);
    expect(streams.last.after).toBe(12);
  });

  it('keeps to a beamline from page to page', async () => {
    const hub = new FakeHub();
    hub.rows.set('b', { data: { datasets: [row('c')], next: 'c' }, seq: 3 });
    const { page } = await open(hub, { before: 'b', beamline: 'X' });
    expect(hub.asked).toEqual(['page before=b beamline=X']);
    expect(page.querySelector('h1')?.textContent).toBe('Datasets of beamline X');
    expect(pager(page)).toEqual([
      ['Newest', '/datasets?beamline=X'],
      ['Older', '/datasets?beamline=X&before=c'],
    ]);
  });

  it('reads once more after several events, and keeps its stream', async () => {
    const hub = new FakeHub();
    hub.rows.set('', { data: { datasets: [row('b', { state: 'collecting' })], next: null }, seq: 5 });
    const { page, streams, settle } = await open(hub);
    expect(page.querySelector('.name .chip')?.textContent).toBe('collecting');
    hub.rows.set('', { data: { datasets: [row('n'), row('b')], next: null }, seq: 7 });
    streams.send(event(6, 'dataset.complete'));
    streams.send(event(7, 'job.queued'));
    await settle();
    expect(names(page).length).toBe(2);
    expect(page.querySelector('.name .chip')).toBeNull();
    expect(hub.asked.length).toBe(2);
    expect(streams.opened.length).toBe(1);
  });

  it('keeps what it shows when a later read fails, and says so', async () => {
    const hub = new FakeHub();
    hub.rows.set('', { data: { datasets: [row('b')], next: null }, seq: 5 });
    const { page, streams, settle } = await open(hub);
    hub.failWith = new Error('503: away');
    streams.send(event(6, 'job.queued'));
    await settle();
    expect(names(page).length).toBe(1);
    expect(page.querySelector('[role="alert"]')?.textContent).toContain('503: away');
  });

  it('gives an answer only to the question last asked', async () => {
    const hub = new FakeHub();
    hub.rows.set('', { data: { datasets: [row('new')], next: null }, seq: 5 });
    hub.rows.set('b', { data: { datasets: [row('old1'), row('old2')], next: null }, seq: 5 });
    const { fixture, page, streams } = await open(hub);
    fixture.componentRef.setInput('before', 'b');
    await fixture.whenStable();
    expect(names(page).length).toBe(2);
    expect(streams.opened.map((s) => s.closed)).toEqual([true, false]);
    fixture.destroy();
    expect(streams.last.closed).toBe(true);
  });

  it('tags a snapshot, and only a snapshot', async () => {
    const hub = new FakeHub();
    hub.rows.set('', { data: { datasets: [row('s', { kind: 'snapshot' }), row('r', {}, [job()])], next: null }, seq: 1 });
    const { page } = await open(hub);
    const tags = [...page.querySelectorAll('tbody tr')].map((r) => r.querySelector('.tag')?.textContent ?? null);
    expect(tags).toEqual(['snapshot', null]);
  });
});
