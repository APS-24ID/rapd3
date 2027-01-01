import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { AssessView, assessTitle } from './assess-view';
import type { Assess1 } from './assess1';

const FOUND: Assess1 = {
  known_structure: {
    looked_in: 'table',
    table_date: '2026-12-25',
    within: 0.05,
    chosen: 0,
    clear: true,
    removed: ['A 301 TLA'],
    waters_kept: true,
    candidates: [
      { source: 'pdb', entry: '1LR2', protein: 'Thaumatin I', correlation: 0.781, cell_difference: 0.004, space_group: 'P 41 21 2', indexing: 'h,k,l' },
      { source: 'pdb', entry: '1BIK', protein: 'Bikunin', correlation: 0.024 },
      { source: 'pdb', entry: '9ZZZ', problem: 'could not be fetched' },
    ],
  },
};

async function show(given: Assess1) {
  TestBed.resetTestingModule();
  TestBed.configureTestingModule({ providers: [provideZonelessChangeDetection()] });
  const fixture = TestBed.createComponent(AssessView);
  fixture.componentRef.setInput('summary', given);
  await fixture.whenStable();
  return fixture.nativeElement as HTMLElement;
}

describe('the assess/1 view', () => {
  it('names the structure found, and lists those it was told from', async () => {
    const page = await show(FOUND);
    expect(assessTitle(FOUND)).toBe('May be Thaumatin I (1LR2)');
    expect(page.querySelector('.kf')?.textContent).toContain('0.78');
    expect(page.querySelectorAll('tbody tr').length).toBe(3);
    expect(page.textContent).toContain('the PDB, as of 2026-12-25, cell edges within 5%.');
    expect(page.textContent).toContain('could not be fetched');
    expect(page.textContent).toContain('A 301 TLA');
    expect(page.textContent).not.toContain('Not a clear match');
  });

  it('is careful where the match is not clear, and says when nothing fits', async () => {
    const unclear = { known_structure: { ...FOUND.known_structure!, clear: false } };
    expect((await show(unclear)).textContent).toContain('Not a clear match');
    const none: Assess1 = {
      known_structure: { looked_in: 'own', candidates: [{ source: 'own', origin: '1LR2', correlation: 0.01 }] },
      negative: { reason: 'no_known_structure', message: 'No known structure fits.' },
    };
    expect(assessTitle(none)).toBe('No known structure fits');
    const page = await show(none);
    expect(page.textContent).toContain('your group’s model, from 1LR2');
    expect(page.querySelector('.kf')).toBeNull();
  });
});
