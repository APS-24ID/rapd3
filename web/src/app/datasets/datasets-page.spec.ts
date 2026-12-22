import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { dataset, event } from '../../testing/fixtures';
import { FakeHub, FakeStreams } from '../../testing/fakes';
import { HUB, OPEN_STREAM } from '../hub';
import { DatasetsPage } from './datasets-page';

async function open(hub: FakeHub, before?: string) {
  const streams = new FakeStreams();
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: streams.open },
    ],
  });
  const fixture = TestBed.createComponent(DatasetsPage);
  fixture.componentRef.setInput('before', before);
  await fixture.whenStable();
  return { fixture, page: fixture.nativeElement as HTMLElement, streams, settle: () => fixture.whenStable() };
}

const rows = (page: HTMLElement) =>
  [...page.querySelectorAll('tbody tr')].map((r) => [
    r.querySelector('a')?.textContent,
    r.querySelector('.chip')?.textContent?.trim(),
  ]);

describe('the list of recent datasets', () => {
  it('shows a page, newest first, with a link to the older one', async () => {
    const hub = new FakeHub();
    const a = dataset({ dataset_id: 'a', locations: [{ storage: 's', key: 'x/new_master.h5', original: true, added: null }] });
    const b = dataset({ dataset_id: 'b', state: 'collecting' });
    hub.pages.set('', { data: { datasets: [a, b], next: 'b' }, seq: 12 });
    const { page, streams } = await open(hub);
    expect(rows(page)).toEqual([
      ['new_master.h5', 'complete'],
      ['ins_c4_master.h5', 'collecting'],
    ]);
    expect(page.querySelector('a[href="/datasets/a"]')).not.toBeNull();
    const older = [...page.querySelectorAll('.pager a')].find((l) => l.textContent === 'Older');
    expect(older?.getAttribute('href')).toBe('/?before=b');
    expect(streams.last.after).toBe(12);
  });

  it('reads the page before a dataset, and links back to the newest', async () => {
    const hub = new FakeHub();
    hub.pages.set('b', { data: { datasets: [dataset({ dataset_id: 'c' })], next: null }, seq: 3 });
    const { page } = await open(hub, 'b');
    expect(hub.asked).toEqual(['datasets before=b']);
    const links = [...page.querySelectorAll('.pager a')].map((l) => l.textContent);
    expect(links).toEqual(['Newest']);
  });

  it('keeps its rows up to date, and reads the first page again for a new dataset', async () => {
    const hub = new FakeHub();
    hub.pages.set('', { data: { datasets: [dataset({ dataset_id: 'b', state: 'collecting' })], next: null }, seq: 5 });
    const { page, streams, settle } = await open(hub);
    streams.send({ ...event(6, 'dataset.complete'), dataset_id: 'b', job_id: null });
    await settle();
    expect(rows(page)[0][1]).toBe('complete');

    hub.pages.set('', {
      data: { datasets: [dataset({ dataset_id: 'n', state: 'collecting' }), dataset({ dataset_id: 'b' })], next: null },
      seq: 7,
    });
    streams.send({ ...event(7, 'dataset.collecting'), dataset_id: 'n', job_id: null });
    await settle();
    await settle();
    expect(rows(page).length).toBe(2);
    expect(streams.opened.length).toBe(2);
    expect(streams.opened[0].closed).toBe(true);
    expect(streams.last.after).toBe(7);
  });

  it('tags a snapshot, and only a snapshot', async () => {
    const hub = new FakeHub();
    const sn = dataset({ dataset_id: 's', kind: 'snapshot' });
    hub.pages.set('', { data: { datasets: [sn, dataset({ dataset_id: 'r' })], next: null }, seq: 1 });
    const { page } = await open(hub);
    const tags = [...page.querySelectorAll('tbody tr')].map((r) => r.querySelector('.tag')?.textContent ?? null);
    expect(tags).toEqual(['snapshot', null]);
  });
});
