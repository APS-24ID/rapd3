import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { FakeHub, FakeStreams } from '../../testing/fakes';
import { dataset, project, sample, session } from '../../testing/fixtures';
import { routes } from '../app.routes';
import { HUB, OPEN_STREAM } from '../hub';

const NOW = Date.now();
const hours = (n: number) => new Date(NOW + n * 3_600_000).toISOString();

function hubOf(staff: boolean, groups = [{ group_id: 'g1', group_name: 'Example group', admin: false }]): FakeHub {
  const hub = new FakeHub();
  const person = { sub: 'p1', name: 'Ada Example', email: null, staff, groups };
  hub.meIs = { sign_in: false, view_as: true, person };
  hub.sessionsAre = [session({ start_time: hours(-50), end_time: hours(-26) })];
  hub.projectsAre = [project()];
  hub.samplesAre = [sample()];
  hub.rows.set('', { data: { datasets: [{ dataset: dataset(), jobs: [], known_structure: null }], next: null }, seq: 9 });
  return hub;
}

async function open(hub: FakeHub, url: string) {
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter(routes, withComponentInputBinding()),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: new FakeStreams().open },
    ],
  });
  const harness = await RouterTestingHarness.create(url);
  await harness.fixture.whenStable();
  const page = harness.routeNativeElement as HTMLElement;
  return { page, url: () => TestBed.inject(Router).url };
}

describe('a user’s start page', () => {
  it('shows their groups’ sessions, projects and newest datasets', async () => {
    const { page, url } = await open(hubOf(false), '/');
    expect(url()).toBe('/');
    expect(page.querySelector('h1')?.textContent).toBe('My work');
    const links = [...page.querySelectorAll('a')].map((a) => a.getAttribute('href'));
    expect(links).toContain('/sessions/s1');
    expect(links).toContain('/projects/p1');
    expect(page.querySelector('r-rows')).not.toBeNull();
  });

  it('opens the session that is running, from the start page only', async () => {
    const hub = hubOf(false);
    hub.sessionsAre = [session({ start_time: hours(-1), end_time: hours(1) })];
    const start = await open(hub, '/');
    expect(start.url()).toBe('/sessions/s1');
    TestBed.resetTestingModule();
    const { page, url } = await open(hub, '/me');
    expect(url()).toBe('/me');
    expect(page.textContent).toContain('now');
  });

  it('says so to someone in no group', async () => {
    const { page } = await open(hubOf(false, []), '/me');
    expect(page.textContent).toContain('You are in no group yet');
  });
});

describe('the staff’s pages', () => {
  it('are not opened for a user, who is told why', async () => {
    for (const url of ['/jobs', '/infrastructure']) {
      TestBed.resetTestingModule();
      const hub = hubOf(false);
      const { page } = await open(hub, url);
      expect(page.querySelector('h1')?.textContent).toBe('For beamline staff');
      expect(hub.asked).toEqual(['me']);
    }
  });

  it('are the start page for staff', async () => {
    const hub = hubOf(true);
    await open(hub, '/');
    expect(hub.asked).toContain('status');
  });
});
