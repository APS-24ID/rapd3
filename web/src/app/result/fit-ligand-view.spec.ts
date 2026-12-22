import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { FitLigandView, fitTitle, freeSetText } from './fit-ligand-view';
import type { FitLigand1 } from './fit-ligand1';

function summary(over: Partial<FitLigand1> = {}): FitLigand1 {
  return {
    model: { file_name: 'apo.cif', placement: 'rigid_body', program: 'refmac5' },
    refinement: {
      r_work: { before: 0.271, after: 0.192 },
      r_free: { before: 0.284, after: 0.214 },
      d_high: 1.48,
      cycles: 8,
      program: 'refmac5',
      version: '5.8',
    },
    free_set: { kind: 'fresh' },
    blobs: [
      { position: [1, 2.25, -3], peak_sigma: 7.94, volume: 88, score: 41, nearest: [{ chain: 'A', number: '62', name: 'TRP', distance: 2.9 }] },
    ],
    negative: null,
    ...over,
  };
}

async function show(given: FitLigand1) {
  TestBed.configureTestingModule({ providers: [provideZonelessChangeDetection()] });
  const fixture = TestBed.createComponent(FitLigandView);
  fixture.componentRef.setInput('summary', given);
  await fixture.whenStable();
  return fixture.nativeElement as HTMLElement;
}

describe('the fit-ligand/1 view', () => {
  it('leads with R-free, before and after, and lists the blobs', async () => {
    const page = await show(summary());
    expect(page.querySelector('.kf')?.textContent).toContain('0.214R-free, from 0.284');
    const cells = [...page.querySelectorAll('tbody td')].map((c) => c.textContent);
    expect(cells).toEqual(['1', '41.0', '7.9', '88', 'TRP A62 2.9 Å', '1.0, 2.3, -3.0']);
    expect(page.textContent).toContain('No verdict on binding');
    expect(fitTitle(summary())).toBe('R 0.192 · R-free 0.214');
  });

  it('warns when the free set is not the model’s', async () => {
    expect((await show(summary())).textContent).toContain('Free set not matched to the model');
  });

  it('says how a reference free set was used', async () => {
    const free = { kind: 'reference', file_name: 'free.mtz', copied: 5467, extended: 15955, indexing: 'checked' } as const;
    expect(freeSetText(free)).toBe('reference free.mtz, 5,467 flags copied, 15,955 added, indexing checked');
    expect(freeSetText({ ...free, indexing: 'reindexed', reindexed: '-h,k,-l' })).toContain('reindexed -h,k,-l to match');
    expect((await show(summary({ free_set: free }))).textContent).not.toContain('Free set not matched');
  });

  it('says so when no density is left, and when there is no fit', async () => {
    expect((await show(summary({ blobs: [] }))).textContent).toContain('No unmodelled density above the threshold');
    TestBed.resetTestingModule();
    const negative = { negative: { reason: 'cell_mismatch', message: 'a differs by 6%' } };
    const page = await show(negative);
    expect(page.textContent).toContain('a differs by 6%');
    expect(page.querySelector('table')).toBeNull();
    expect(fitTitle(negative)).toBe('The cell does not match the model’s');
  });
});
