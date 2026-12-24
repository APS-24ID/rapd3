import { Location } from '@angular/common';
import { provideLocationMocks } from '@angular/common/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';

import { FakeHub } from '../../testing/fakes';
import { reduceSummary, resultDocument } from '../../testing/fixtures';
import type { SharedResult } from '../api/client';
import { App } from '../app';
import { routes } from '../app.routes';
import { HUB } from '../hub';

function shared(over: Partial<SharedResult> = {}): SharedResult {
  return {
    mode: 'view', expires: '2027-01-19T11:00:00.000+00:00', question: 'reduce', outcome: 'succeeded', superseded: false,
    summary_version: 'reduce/1', summary: reduceSummary(), blocks: resultDocument().blocks.slice(0, 3),
    pipeline: 'mxi-reduce', pipeline_version: '0.4.0', programs: [{ name: 'mxi', version: '1.3.5' }],
    finished: '2026-12-20T10:52:29+00:00', files: [], ...over,
  };
}

async function open(address: string, result = shared()) {
  const hub = new FakeHub();
  hub.sharedIs = result;
  hub.meIs = { sign_in: true, view_as: false, person: null };
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter(routes, withComponentInputBinding()),
      provideLocationMocks(),
      { provide: HUB, useValue: hub },
    ],
  });
  const location = TestBed.inject(Location);
  location.go(address);
  const fixture = TestBed.createComponent(App);
  TestBed.inject(Router).initialNavigation();
  const page = fixture.nativeElement as HTMLElement;
  const settle = async () => {
    await vi.waitFor(() => {
      if (!page.querySelector('h1')) throw new Error('not yet');
    });
    await fixture.whenStable();
  };
  await settle();
  return { hub, page, location, fixture };
}

describe('the page a share link opens', () => {
  it('opens for someone who is not signed in, and takes the token out of the address', async () => {
    const { hub, page, location } = await open('/shared/s1#right-token');
    expect(hub.asked).toEqual(['open s1', 'shared s1']); // not who they are, nor the result itself
    expect(page.querySelector('h1')?.textContent).toBe('I 2 3 · 1.26 Å');
    expect(location.path(true)).toBe('/shared/s1');
    expect(page.textContent).not.toContain('Sign in');
    expect(page.textContent).toContain('mxi 1.3.5');
  });

  it('leads nowhere else, and to look only offers no file', async () => {
    const { page } = await open('/shared/s1#right-token');
    expect(page.querySelectorAll('a').length).toBe(0);
    expect(page.querySelector('nav')).toBeNull();
    expect(page.textContent).not.toContain('Download');
  });

  it('offers the processed data when the link gives it', async () => {
    const files = [{ role: 'merged', name: 'merged.mtz', size: 1468006, sha256: '3'.repeat(64), format: 'mtz' }];
    const { page } = await open('/shared/s1#right-token', shared({ mode: 'download', files }));
    const links = [...page.querySelectorAll('a')];
    expect(links.map((a) => a.getAttribute('href'))).toEqual(['/api/v1/shared/s1/files/merged.mtz']);
    expect(page.textContent).toContain('merged reflections merged.mtz');
  });

  it('says when a link does not work, and when only part of it was opened', async () => {
    const wrong = await open('/shared/s1#wrong');
    expect(wrong.page.querySelector('h1')?.textContent).toBe('This link does not work');
    expect(wrong.location.path(true)).toBe('/shared/s1');
    TestBed.resetTestingModule();
    const bare = await open('/shared/s1');
    expect(bare.hub.asked).toEqual(['shared s1']);
    expect(bare.page.querySelector('h1')?.textContent).toBe('Open the link again');
  });

  it('says when the result was wrong', async () => {
    const { page } = await open('/shared/s1#right-token', shared({ superseded: true }));
    expect(page.querySelector('[role=alert]')?.textContent).toContain('has been corrected since');
  });
});
