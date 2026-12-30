import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { Infrastructure } from '../api/client';
import { FakeHub } from '../../testing/fakes';
import { HUB } from '../hub';
import { InfrastructurePage } from './infrastructure-page';
import { parts, problems } from './infrastructure-state';

const AT = '2026-12-22T12:00:00+00:00';

function places(over: Partial<Infrastructure> = {}): Infrastructure {
  return {
    at: AT,
    hub: {
      host: 'hub-a', address: '10.0.0.1', pid: 41, started: '2026-12-22T09:00:00+00:00', version: '0.1', site: 'x',
      system: 'Rocky Linux 9.9, x86_64', folder: '/srv/rapd3', disk: { free: 5e11, total: 1e12 },
      rules: ['reduce-when-complete'], workers_at: null,
    },
    database: {
      name: 'rapd3', state: 'up', message: null, set: 'rs1', version: '8.2.1', size: 900_000,
      members: [
        { address: 'db-1:27017', role: 'secondary' },
        { address: '10.0.0.3:27017', role: 'primary' },
      ],
    },
    messages: { kind: 'Redis', state: 'up', message: null, address: '127.0.0.1:6379', hosts: ['127.0.0.1'], version: '8.0.1' },
    services: [
      {
        name: 'sender', state: 'up', message: null, host: 'hub-a', address: '10.0.0.1', system: 'Rocky Linux 9.9, x86_64', pid: 42, started: '2026-12-22T11:58:00+00:00',
        version: '0.1', age_s: 4, details: { follows: 'x:collections', 'last entry': '2026-12-22T11:59:00+00:00' },
        uses: [{ part: 'Redis', hosts: ['db-1', '10.0.0.3'] }],
      },
      {
        name: 'outlet', state: 'unknown', message: 'not heard from by this hub', host: null, address: null, system: null, pid: null,
        started: null, version: null, age_s: null, details: {}, uses: [],
      },
    ],
    workers: [
      {
        name: 'local', state: 'busy', host: null, address: null, system: null, ready_at: '2026-12-22T09:00:10+00:00', idle_since: null,
        job: { job_id: 'j1', pipeline: 'mxi-reduce', dataset_id: 'd1', step: 'index', started_at: '2026-12-22T11:59:00+00:00' },
        takes: ['mxi-reduce'], cannot: {}, rank: 1, cores: 12, gpu: true, programs: { mxi: '1.3.6' },
        storage: { data: '/data' },
      },
    ],
    queue: { queued: 2, running: 1, succeeded: 7, negative: 1, failed: 1, lost: 1, cancelled: 0 },
    machines: [
      { name: 'hub-a', address: '10.0.0.1', system: 'Rocky Linux 9.9, x86_64', known_as: ['hub-a', '127.0.0.1'] },
      { name: 'db-1', address: '10.0.0.2', system: 'Linux 5.14.0, x86_64', known_as: ['db-1'] },
      { name: null, address: '10.0.0.3', system: null, known_as: ['10.0.0.3'] },
    ],
    ...over,
  };
}

async function open(hub: FakeHub) {
  TestBed.configureTestingModule({
    providers: [provideZonelessChangeDetection(), provideRouter([]), { provide: HUB, useValue: hub }],
  });
  const fixture = TestBed.createComponent(InfrastructurePage);
  await fixture.whenStable();
  const page = fixture.nativeElement as HTMLElement;
  const rows = (name: string) =>
    [...page.querySelectorAll(`section[aria-label="${name}"] tbody tr`)].map((tr) =>
      [...tr.querySelectorAll('td')].map((c) => c.textContent?.trim()),
    );
  return { page, rows };
}

describe('the infrastructure page', () => {
  it('lists what runs on each machine, the hub’s first', async () => {
    const hub = new FakeHub();
    hub.places = places();
    const { page, rows } = await open(hub);
    const table = rows('What runs where');
    expect(table.map((r) => [...r.slice(0, 4)])).toEqual([
      ['hub-a10.0.0.1', 'Rocky Linux 9.9, x86_64', 'Hub', 'running'],
      ['', '', 'Worker local', 'busy'],
      ['', '', 'Sender', 'running'],
      ['', '', 'Redis', 'running'],
      ['10.0.0.3', '', 'Database', 'primary'],
      ['', '', 'Redis', 'in use'],
      ['db-110.0.0.2', 'Linux 5.14.0, x86_64', 'Database', 'secondary'],
      ['', '', 'Redis', 'in use'],
      ['unknown machine', '', 'Outlet', 'not heard from'],
    ]);
    expect(page.querySelector('section[aria-label="Hub"]')?.textContent).toContain(
      'hub-a (10.0.0.1), Rocky Linux 9.9, x86_64, process 41',
    );
    expect(table[0][5]).toBe('3 h 0 min');
    expect(table[1][4]).toBe('mxi-reduce, after index');
    expect(page.querySelector('a[href="/datasets/d1"]')?.textContent).toBe('mxi-reduce');
    expect(page.querySelector('section[aria-label="outlet"]')?.textContent).toContain('has not told this hub');
    // one never heard from is not a problem: a site may have none
    expect(page.querySelector('[aria-label="Needs attention"]')).toBeNull();
  });

  it('draws an icon beside each heading, hidden from screen readers', async () => {
    const hub = new FakeHub();
    const at = places();
    hub.places = { ...at, services: [...at.services, { ...at.services[1], name: 'another' }] };
    const { page } = await open(hub);
    const headings = [...page.querySelectorAll('h2')];
    expect(headings.map((h) => h.textContent)).toEqual([
      'Jobs', 'What runs where', 'Workers', 'Hub', 'Sender', 'Outlet', 'another',
    ]);
    const icons = headings.map((h) => h.querySelector('svg[aria-hidden="true"] path')?.getAttribute('d'));
    expect(icons.every(Boolean)).toBe(true);
    expect(new Set(icons).size).toBe(headings.length);
  });

  it('draws an icon beside each part', async () => {
    const hub = new FakeHub();
    hub.places = places();
    const { page } = await open(hub);
    const cells = [...page.querySelectorAll('section[aria-label="What runs where"] tbody td:nth-child(3)')];
    expect(cells.every((c) => c.querySelector('svg[aria-hidden="true"] path')?.getAttribute('d'))).toBe(true);
    expect(parts(hub.places).map((p) => p.icon)).toEqual([
      'hub', 'workers', 'sender', 'messages', 'database', 'messages', 'database', 'messages', 'outlet',
    ]);
  });

  it('says what needs attention', () => {
    const at = places();
    at.services[0] = { ...at.services[0], state: 'silent', message: 'its heartbeat has stopped' };
    at.workers[0] = { ...at.workers[0], state: 'offline', job: null, cannot: { 'mxi-reduce': 'no mxi' } };
    at.database = { ...at.database, state: 'warning', message: 'not every member can be reached' };
    expect(problems(at)).toEqual([
      'Database: not every member can be reached',
      'Sender: its heartbeat has stopped',
      'Worker local is offline',
      'Worker local cannot run mxi-reduce: no mxi',
      'No worker is running, so no job will',
    ]);
  });

  it('lists a server once, with every service that relies on it', () => {
    const at = places();
    at.services[1] = { ...at.services[1], state: 'up', host: 'hub-b', uses: [{ part: 'Redis', hosts: ['db-1'] }] };
    const redis = parts(at).filter((p) => p.part === 'Redis' && p.state === 'in use');
    expect(redis.map((p) => [p.machine, p.does])).toEqual([
      ['10.0.0.3', 'used by the sender'],
      ['db-1', 'used by the sender and the outlet'],
    ]);
  });

  it('says so when the hub does not answer', async () => {
    const hub = new FakeHub();
    hub.failWith = new Error('gone');
    const { page } = await open(hub);
    expect(page.querySelector('[role="alert"]')?.textContent).toContain('gone');
  });
});
