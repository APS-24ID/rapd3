import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { dataset, job } from '../../testing/fixtures';
import { FakeHub, FakeStreams } from '../../testing/fakes';
import type { Status } from '../api/client';
import { HUB, OPEN_STREAM } from '../hub';
import { StatusPage } from './status-page';

const AT = '2026-12-22T12:00:00+00:00';

function status(over: Partial<Status> = {}): Status {
  return {
    at: AT,
    beamlines: [],
    workers: { idle: 1, busy: 2, offline: 0 },
    waiting: 0,
    oldest_waiting: null,
    attention: { jobs: [], refused: [] },
    ...over,
  };
}

async function open(given: Status) {
  const hub = new FakeHub();
  hub.statusIs = { data: given, seq: 4 };
  const streams = new FakeStreams();
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: streams.open },
    ],
  });
  const fixture = TestBed.createComponent(StatusPage);
  await fixture.whenStable();
  const page = fixture.nativeElement as HTMLElement;
  const card = (name: string) => page.querySelector(`section[aria-label="${name}"]`);
  return { page, card, streams };
}

const text = (e: Element | null | undefined) => e?.textContent?.replace(/\s+/g, ' ').trim() ?? '';

describe('beamline status', () => {
  it('has a card for each beamline, with what it is about to collect', async () => {
    const { page, card, streams } = await open(
      status({
        beamlines: [
          {
            beamline: 'X',
            coming: [{ received: AT, kind: 'run', key: 'g/next_master.h5', images: 1800 }],
            datasets: [{ dataset: dataset({ beamline: 'X' }), jobs: [job()], known_structure: null }],
          },
          { beamline: null, coming: [], datasets: [{ dataset: dataset({ dataset_id: 'h' }), jobs: [], known_structure: null }] },
        ],
      }),
    );
    expect(text(card('Beamline X')?.querySelector('.coming'))).toBe('about to collect next_master.h5, 1,800 images');
    expect(text(card('Beamline X'))).toContain('mxi-reduce queued');
    expect(card('Beamline X')?.querySelector('a[href="/datasets?beamline=X"]')).not.toBeNull();
    expect(text(card('From no beamline'))).toContain('no processing');
    expect(card('Needs attention')).toBeNull();
    expect(text(page.querySelector('.hd .sub'))).toContain('2 busy, 1 idle · Queue: nothing waiting');
    expect(streams.last.after).toBe(4);
  });

  it('says what needs attention and why', async () => {
    const { page, card } = await open(
      status({
        waiting: 3,
        oldest_waiting: '2026-12-22T11:58:00+00:00',
        attention: {
          jobs: [
            { job: job({ job_id: 'q', waiting: { why: 'none_can', message: 'no worker has CCP4' } }), dataset: dataset() },
            { job: job({ job_id: 'f', state: 'failed', reason: 'no space left', ended_at: AT }), dataset: null },
          ],
          refused: [{ seq: 9, at: AT, sender: 'sender:X', reason: 'no kind' }],
        },
      }),
    );
    const items = [...(card('Needs attention')?.querySelectorAll('li') ?? [])];
    expect(items.map((i) => text(i.querySelector('.why')))).toEqual(['no worker has CCP4', 'no space left', 'no kind']);
    expect(items.map((i) => text(i.querySelector('.chip')))).toEqual(['waiting', 'failed', 'signal refused']);
    expect(text(page.querySelector('.hd .sub'))).toContain('3 waiting, the oldest 2 min 0 s');
  });
});
