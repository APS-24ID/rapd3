import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { FakeHub } from '../../testing/fakes';
import { RESULT_ID, resultContext, resultDocument } from '../../testing/fixtures';
import { HUB, Session } from '../hub';
import { ResultPage } from './result-page';

async function open(sharing = true, document = resultDocument()) {
  // jsdom has no modal dialogs
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
  const hub = new FakeHub();
  hub.results.set(RESULT_ID, { document, context: resultContext() });
  hub.meIs = { sign_in: true, view_as: false, sharing, person: { sub: 'p1', name: 'Ada Example', email: null, staff: true, groups: [] } };
  TestBed.configureTestingModule({
    providers: [provideZonelessChangeDetection(), provideRouter([]), { provide: HUB, useValue: hub }],
  });
  await TestBed.inject(Session).check();
  const fixture = TestBed.createComponent(ResultPage);
  fixture.componentRef.setInput('id', RESULT_ID);
  await fixture.whenStable();
  const page = fixture.nativeElement as HTMLElement;
  const button = (text: string) => [...page.querySelectorAll('button')].find((b) => b.textContent?.trim() === text);
  const press = async (text: string) => {
    const found = button(text);
    if (!found) throw new Error(`no button ${text}`);
    found.click();
    await new Promise((done) => setTimeout(done));
    await fixture.whenStable();
  };
  return { hub, page, button, press, dialog: () => page.querySelector('dialog') as HTMLDialogElement };
}

describe('sharing a result', () => {
  it('is not offered where the hub does not know who asks', async () => {
    const { button, hub } = await open(false);
    expect(button('Share')).toBeUndefined();
    expect(hub.asked.some((a) => a.startsWith('shares'))).toBe(false);
  });

  it('makes a view link for 30 days unless told otherwise, and shows it once', async () => {
    const { hub, press, dialog } = await open();
    await press('Share');
    expect(dialog().open).toBe(true);
    expect(dialog().textContent).toContain('None working.');
    await press('Make a link');
    expect(hub.did).toEqual([`share ${RESULT_ID} view 30`]);
    const link = dialog().querySelector('input[readonly]') as HTMLInputElement;
    expect(link.value).toBe('https://rapd3.example.org/shared/s1#made-token');
    expect(dialog().querySelectorAll('[data-share]').length).toBe(1);
    expect(dialog().textContent).toContain('not opened yet');
    await press('Make another');
    expect(dialog().querySelector('input[readonly]')).toBeNull();
    expect(dialog().innerHTML).not.toContain('made-token');
  });

  it('makes a download link, naming the files and what they may hold', async () => {
    const { hub, press, dialog } = await open();
    await press('Share');
    expect(dialog().textContent).toContain('also merged.mtz');
    expect(dialog().textContent).not.toContain('also merged.mtz, mxi.log');
    (dialog().querySelector('input[value=download]') as HTMLInputElement).click();
    const days = dialog().querySelector('select') as HTMLSelectElement;
    days.value = '7';
    days.dispatchEvent(new Event('change'));
    await press('Make a link');
    expect(hub.did).toEqual([`share ${RESULT_ID} download 7`]);
  });

  it('offers no download of a result without processed data', async () => {
    const { press, dialog } = await open(true, resultDocument({ files: [] }));
    await press('Share');
    expect((dialog().querySelector('input[value=download]') as HTMLInputElement).disabled).toBe(true);
  });

  it('ends a link once it is confirmed', async () => {
    const { hub, press, dialog } = await open();
    await hub.share(RESULT_ID, { mode: 'view', days: 30 });
    hub.did = [];
    await press('Share');
    await press('End');
    expect(hub.did).toEqual([]);
    await press('End it now');
    expect(hub.did).toEqual([`end ${RESULT_ID} s1`]);
    expect(dialog().querySelector('[data-share]')).toBeNull();
    expect(dialog().textContent).toContain('Ended or expired (1)');
  });
});
