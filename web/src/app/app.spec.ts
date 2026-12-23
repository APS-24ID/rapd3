import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { FakeHub, FakeStreams } from '../testing/fakes';
import { App } from './app';
import { HUB, LiveMark, OPEN_STREAM, Session } from './hub';
import { NotYet } from './not-yet';

async function open(hub: FakeHub) {
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([{ path: '**', component: NotYet }]),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: new FakeStreams().open },
    ],
  });
  const fixture = TestBed.createComponent(App);
  await fixture.whenStable();
  return { fixture, page: fixture.nativeElement as HTMLElement, settle: () => fixture.whenStable() };
}

const ada = { sub: 'p1', name: 'Ada Example', email: 'ada@example.org', staff: true, groups: [] };

describe('the app’s sign-in', () => {
  it('shows the pages and no sign-in when the hub has none', async () => {
    const { page } = await open(new FakeHub());
    expect(page.querySelector('router-outlet')).not.toBeNull();
    expect(page.textContent).not.toContain('Sign in');
    expect(page.textContent).not.toContain('Sign out');
  });

  it('asks a visitor to sign in, to come back to the same page', async () => {
    const hub = new FakeHub();
    hub.meIs = { sign_in: true, view_as: false, person: null };
    const { page } = await open(hub);
    expect(page.querySelector('router-outlet')).toBeNull();
    expect(page.querySelector('h1')?.textContent).toBe('Sign in to rapd3');
    const links = [...page.querySelectorAll('a')].filter((a) => a.textContent === 'Sign in');
    expect(links.length).toBe(2);
    expect(links[0].getAttribute('href')).toBe('/api/v1/sign-in?next=%2F');
  });

  it('comes back to the page that was asked for', async () => {
    const hub = new FakeHub();
    hub.meIs = { sign_in: true, view_as: false, person: null };
    const { page, settle } = await open(hub);
    await TestBed.inject(Router).navigateByUrl('/datasets/abc?x=1');
    await settle();
    const link = page.querySelector('main a') as HTMLAnchorElement;
    expect(link.getAttribute('href')).toBe('/api/v1/sign-in?next=%2Fdatasets%2Fabc%3Fx%3D1');
  });

  it('shows who is signed in, and signs them out', async () => {
    const hub = new FakeHub();
    hub.meIs = { sign_in: true, view_as: false, person: ada };
    const { page, settle } = await open(hub);
    expect(page.querySelector('.who')?.textContent).toBe('Ada Example');
    expect(page.querySelector('router-outlet')).not.toBeNull();
    (page.querySelector('button.out') as HTMLButtonElement).click();
    await settle();
    expect(hub.asked).toContain('sign out');
    expect(page.querySelector('h1')?.textContent).toBe('Sign in to rapd3');
  });

  it('asks the hub again when a read is refused, and shows sign-in if the session ended', async () => {
    const hub = new FakeHub();
    hub.meIs = { sign_in: true, view_as: false, person: ada };
    const { page, settle } = await open(hub);
    hub.meIs = { sign_in: true, view_as: false, person: null }; // the session expired on the hub
    TestBed.inject(Session).lost();
    await settle();
    expect(page.querySelector('h1')?.textContent).toBe('Sign in to rapd3');
  });

  it('asks the hub again when the live stream drops', async () => {
    const hub = new FakeHub();
    hub.meIs = { sign_in: true, view_as: false, person: ada };
    const { page, settle } = await open(hub);
    hub.meIs = { sign_in: true, view_as: false, person: null };
    TestBed.inject(LiveMark).live.set({ kind: 'reconnecting', since: 0 });
    await settle();
    expect(hub.asked.filter((a) => a === 'me').length).toBe(2);
    expect(page.querySelector('h1')?.textContent).toBe('Sign in to rapd3');
  });

  it('shows whose view it is, with the staff’s pages only for staff', async () => {
    const menu = (page: HTMLElement) => [...page.querySelectorAll('nav a')].map((a) => a.textContent);
    const hub = new FakeHub();
    hub.meIs = { sign_in: false, view_as: true, person: { ...ada, staff: false } };
    const { page } = await open(hub);
    expect(page.querySelector('.as')?.textContent?.trim()).toBe('user view · Ada Example');
    expect(menu(page)).toEqual(['My work', 'Datasets', 'Sessions', 'Projects', 'Samples', 'Groups']);
    TestBed.resetTestingModule();
    hub.meIs = { sign_in: false, view_as: true, person: ada };
    const staffs = await open(hub);
    expect(menu(staffs.page)).toEqual(['Status', 'Datasets', 'Sessions', 'Projects', 'Samples', 'Groups', 'Users', 'Jobs', 'Infrastructure']);
  });

  it('still shows the pages when the hub cannot be asked, which say so themselves', async () => {
    const hub = new FakeHub();
    hub.meIs = new Error('the hub is down');
    const { page } = await open(hub);
    expect(page.querySelector('router-outlet')).not.toBeNull();
  });
});
