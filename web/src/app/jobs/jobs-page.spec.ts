import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { dataset, job } from '../../testing/fixtures';
import { FakeHub, FakeStreams } from '../../testing/fakes';
import type { Queue } from '../api/client';
import { HUB, OPEN_STREAM } from '../hub';
import { JobsPage } from './jobs-page';

const AT = '2026-12-22T12:00:00+00:00';

async function open(given: Queue) {
  const hub = new FakeHub();
  hub.queueIs = { data: given, seq: 4 };
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: new FakeStreams().open },
    ],
  });
  const fixture = TestBed.createComponent(JobsPage);
  await fixture.whenStable();
  const page = fixture.nativeElement as HTMLElement;
  return (name: string) => {
    const card = page.querySelector(`section[aria-label="${name}"]`);
    const rows = [...(card?.querySelectorAll('tbody tr') ?? [])];
    return {
      rows: rows.map((tr) => [...tr.querySelectorAll('td')].map((c) => c.textContent?.trim())),
      text: card?.textContent ?? '',
    };
  };
}

describe('the jobs page', () => {
  it('shows what runs, what waits and why, and what gave no result', async () => {
    const at = (state: string, over: Parameters<typeof job>[0]) => ({ job: job({ state, ...over }), dataset: dataset() });
    const card = await open({
      at: AT,
      running: [at('running', { job_id: 'r', worker: 'w1', attempt: 2, step: 'index', started_at: '2026-12-22T11:59:30+00:00' })],
      waiting: [
        at('queued', { job_id: 'a', priority: 5, waiting: { why: 'busy', message: 'all are busy' }, queued_at: '2026-12-22T11:59:00+00:00' }),
        at('queued', { job_id: 'b', pipeline: 'dimple-refine', standard: false, waits_for: 'r', queued_at: AT }),
        at('queued', { job_id: 'c', queued_at: AT }),
      ],
      n_waiting: 250,
      ended: [at('failed', { job_id: 'e', worker: 'w1', reason: 'no space left', ended_at: AT })],
    });
    expect(card('Running').rows).toEqual([['ins_c4_master.h5', 'mxi-reduce', 'w1, attempt 2', 'index', '30 s']]);
    expect(card('Waiting').rows.map((r) => r.slice(1))).toEqual([
      ['mxi-reduce standard', '5', 'all are busy', '1 min 0 s'],
      ['dimple-refine', '0', 'mxi-reduce goes first', '0 s'],
      ['mxi-reduce standard', '0', 'not offered yet', '0 s'],
    ]);
    expect(card('Waiting').text).toContain('The first 3 are shown.');
    expect(card('Ended without a result').rows[0].slice(1, 5)).toEqual(['failed', 'ins_c4_master.h5', 'mxi-reduce', 'no space left']);
  });

  it('says when there is nothing', async () => {
    const card = await open({ at: AT, running: [], waiting: [], n_waiting: 0, ended: [] });
    expect(card('Running').text).toContain('Nothing is running.');
    expect(card('Waiting').text).toContain('Nothing is waiting.');
    expect(card('Ended without a result').text).toContain('None.');
  });
});
