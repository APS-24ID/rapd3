import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import {
  RESULT_ID,
  characteriseSummary,
  reduceSummary,
  resultContext,
  resultDocument,
  strategy,
} from '../../testing/fixtures';
import { FakeHub } from '../../testing/fakes';
import { HUB } from '../hub';
import { blockRows } from './result-body';
import { ResultPage } from './result-page';

async function open(hub: FakeHub, id = RESULT_ID) {
  TestBed.configureTestingModule({
    providers: [provideZonelessChangeDetection(), provideRouter([]), { provide: HUB, useValue: hub }],
  });
  const fixture = TestBed.createComponent(ResultPage);
  fixture.componentRef.setInput('id', id);
  await fixture.whenStable();
  const page = fixture.nativeElement as HTMLElement;
  const part = (name: string) => page.querySelector(`section[aria-label="${name}"]`) as HTMLElement;
  const rows = (name: string) =>
    [...part(name).querySelectorAll('tbody tr')].map((tr) =>
      [...tr.querySelectorAll('th, td')].map((c) => c.textContent?.trim()),
    );
  return { fixture, page, part, rows, settle: () => fixture.whenStable() };
}

function hubWith(document = resultDocument(), context = resultContext()) {
  const hub = new FakeHub();
  hub.results.set(RESULT_ID, { document, context });
  return hub;
}

describe('the result page', () => {
  it('reads the result and its context, and leads with what a user came for', async () => {
    const hub = hubWith();
    const { page } = await open(hub);
    expect(hub.asked).toEqual([`result ${RESULT_ID}`, `context ${RESULT_ID}`]);
    expect(page.querySelector('h1')?.textContent).toBe('I23 · 1.26 Å');
    expect(page.querySelector('.crumb')?.textContent).toContain('ins_c4_master.h5');
    expect(page.querySelector('.crumb a[href="/datasets/6b1f79d65d2ca3a965ae8167"]')).not.toBeNull();
    expect(page.querySelector('.chip')?.textContent).toContain('succeeded');
    const download = page.querySelector('a.btn') as HTMLAnchorElement;
    expect(download.textContent).toContain('Download merged.mtz');
    expect(download.getAttribute('href')).toBe(`/api/v1/results/${RESULT_ID}/files/merged.mtz`);
    expect(page.querySelector('.cell')?.textContent).toContain('a 78.061(1)');
    const tiles = [...page.querySelectorAll('.kf > div')].map((d) => d.textContent?.trim());
    expect(tiles[0]).toBe('17.9I/σ(I), outer 0.8');
    expect(tiles[2]).toBe('99.9%complete, outer 99.9%');
    expect(tiles.some((t) => t?.includes('0.31') && t.includes('CC½, outer shell'))).toBe(true);
    expect(tiles.some((t) => t?.includes('29.4') && t.includes('ISa'))).toBe(true);
    expect(tiles.some((t) => t?.includes('Rmeas'))).toBe(false);
  });

  it('says when a result was wrong, and which one corrects it', async () => {
    const context = resultContext();
    context.result.superseded_by = 'aaaaaaaaaaaaaaaaaaaaaaaa';
    const { page } = await open(hubWith(resultDocument(), context));
    const said = page.querySelector('[role="alert"]') as HTMLElement;
    expect(said.textContent).toContain('This result was wrong');
    expect(said.querySelector('a')?.getAttribute('href')).toBe('/results/aaaaaaaaaaaaaaaaaaaaaaaa');
  });

  it('shows the overall, inner and outer shells, and each shell by resolution, from the summary', async () => {
    const { rows, part } = await open(hubWith());
    const three = rows('Overall, inner and outer shells');
    expect(three[0]).toEqual(['Resolution (Å)', '39.03–1.26', '39.03–5.63', '1.28–1.26']);
    expect(three.find((r) => r[0] === 'Rmerge')).toEqual(['Rmerge', '0.077', '0.077', '0.077']);
    expect(three.find((r) => r[0] === 'Rmeas')).toEqual(['Rmeas', '0.079', '0.036', '2.860']);
    // no anomalous rows when none were reported
    expect(three.some((r) => r[0]?.startsWith('Anom.'))).toBe(false);

    const shells = rows('All shells');
    expect(shells.length).toBe(10);
    expect(shells[9].slice(0, 2)).toEqual(['1.31', '1.26']);
    const heads = [...part('All shells').querySelectorAll('th')].map((t) => t.textContent?.trim());
    expect(heads).toContain('Rmerge');

    expect(part('All shells').querySelector('details')?.open).toBe(false);

    const cc = part('CC½ and completeness by resolution');
    expect(cc.querySelectorAll('polyline').length).toBe(2);
    expect(cc.querySelector('.legend')?.textContent).toBe('CC½Completeness');
    expect(cc.textContent).toContain('0.3: the limit’s rule');
    expect(part('I/σ(I) by resolution').querySelectorAll('polyline').length).toBe(1);
    expect(part('More by resolution').textContent).toContain('R values by resolution');
  });

  it('shows symmetry, resolution and processing, taking a left-out list as empty', async () => {
    const { part } = await open(hubWith());
    const symmetry = part('Symmetry').textContent ?? '';
    expect(symmetry).toContain('I 2 3 (No. 197)');
    expect(symmetry).toContain('I 21 3 (No. 199)');
    expect(symmetry).not.toContain('Screw axes');
    expect(part('Resolution').textContent).toContain('CC½ 0.3');
    const processing = part('Processing').textContent ?? '';
    expect(processing).toContain('1–3,600 used');
    expect(processing).toContain('none rejected');
    expect(processing).toContain('96.0% of spots');
    expect(processing).toContain('0.060° (mxi.sigma_m)');
    expect(processing).toContain('(header 150.00)');
    expect(processing).toContain('14.8 Å²');
    expect(processing).toContain('33 s in all');
    expect(processing).toContain('mxi.spots');
  });

  it('draws the pipeline’s blocks by type, and names one it does not know', async () => {
    const { part } = await open(hubWith());
    expect(part('Overall (outer shell)').querySelector('dd')?.textContent).toContain('0.999 (0.31)');
    const table = part('Statistics by resolution');
    expect(table).not.toBeNull();
    const blockPlot = part('CC½ by resolution');
    expect(blockPlot.querySelector('svg')).not.toBeNull();
    expect(blockPlot.textContent).not.toContain('display block');
    expect(part('Note').querySelector('pre')?.textContent).toBe('Ice rings at 3.9 Å were left in.');
    expect(part('From a later release').textContent).toContain('Cannot display this block');
  });

  it('puts blocks in two columns in their order, a wide one alone, and pictures together', () => {
    const plot = (title: string) => ({ type: 'plot' as const, title, figure: { data: [] } });
    const table = (title: string, n: number) => ({ type: 'table' as const, title, columns: Array(n).fill({ label: 'x' }), rows: [] });
    const image = (title: string) => ({ type: 'image' as const, title, role: 'other', label: title });
    const rows = blockRows([plot('a'), table('b', 3), table('wide', 8), plot('c'), image('p'), image('q'), plot('d')]);
    expect(rows.map((r) => r.blocks.map((b) => b.title))).toEqual([['a', 'b'], ['wide'], ['c'], ['p', 'q'], ['d']]);
    expect(rows.map((r) => !!r.images)).toEqual([false, false, false, true, false]);
  });

  it('lists the files by role, and shows the log on request', async () => {
    const hub = hubWith();
    hub.texts.set('mxi.log', '==== mxi import\nok\n');
    const { part, rows, settle, page } = await open(hub);
    const files = rows('Files');
    expect(files.map((r) => r[0])).toEqual(['merged', 'log']);
    expect(files[0].slice(1, 4)).toEqual(['merged.mtz', '1.4 MB', '333333…3333']);
    (part('Files').querySelector('button') as HTMLButtonElement).click();
    await settle();
    expect(hub.asked).toContain(`text ${RESULT_ID} mxi.log`);
    expect(page.querySelector('pre.log')?.textContent).toContain('==== mxi import');
  });

  it('says how it was made, and gives the verify command', async () => {
    const { part, settle } = await open(hubWith());
    const made = part('How it was made');
    const text = made.textContent ?? '';
    expect(text).toContain('mxi-reduce 0.4.0');
    expect(text).toContain('with mxi 1.3.5');
    expect(text).toContain('defaults');
    expect(text).toContain('studio-1, attempt 1');
    expect(text).toContain('rule reduce-when-complete@1.0');
    expect(text).toContain('ins_c4_master.h5, images 1–3,600, 1 file hashed');
    expect(text).toContain('999999…9999');
    expect(text).toContain('entry 1,204');
    (made.querySelector('button.btn') as HTMLButtonElement).click();
    await settle();
    expect(made.querySelector('pre')?.textContent).toBe(`rapd3 verify ${RESULT_ID}`);
  });

  it('leads a negative result with its reason, and shows what the summary reached', async () => {
    const summary = reduceSummary({
      negative: { reason: 'could_not_integrate', message: 'Could not integrate: too few strong spots' },
      statistics: null,
      resolution: null,
    });
    const document = resultDocument({ summary, files: [] });
    const context = resultContext();
    context.result = { ...context.result, outcome: 'negative', d_high: null };
    const { page, part } = await open(hubWith(document, context));
    expect(page.querySelector('[role=status]')?.textContent).toContain(
      'Could not integrate: Could not integrate: too few strong spots',
    );
    expect(page.querySelector('.chip')?.textContent).toContain('negative');
    expect(page.querySelector('h1')?.textContent).toBe('I23');
    expect(part('Symmetry')).not.toBeNull();
    expect(part('Overall, inner and outer shells')).toBeNull();
    expect(page.querySelector('a.btn')).toBeNull();
  });

  it('shows a summary version it has no view of by its blocks and files alone', async () => {
    const document = resultDocument({ summary_version: 'reduce/2', summary: {} });
    const { page } = await open(hubWith(document));
    expect(page.querySelector('h1')?.textContent).toBe('reduce result');
    expect(page.textContent).toContain('This site has no view of a reduce/2 summary yet');
  });

  it('says when the hub refuses', async () => {
    const { page } = await open(new FakeHub());
    expect(page.querySelector('[role=alert]')?.textContent).toContain(`404: no result ${RESULT_ID}`);
  });

  it('shows a snapshot’s characterisation: its lattice, its images and the other lattices', async () => {
    const document = resultDocument({
      question: 'characterise',
      summary_version: 'characterise/1',
      summary: characteriseSummary(),
      blocks: [],
      files: [],
    });
    const { page, rows, part } = await open(hubWith(document));
    expect(page.querySelector('h1')?.textContent).toBe('Primitive tetragonal · about 2.0 Å');
    expect(page.querySelector('.cell')?.textContent).toContain('57.7 57.7 149.8 Å');
    const tiles = [...page.querySelectorAll('.kf > div')].map((d) => d.textContent?.trim());
    expect(tiles[0]).toBe('1,953spots');
    expect(tiles[1]).toContain('99.8%');
    expect(tiles[1]).toContain('image 1');
    expect(tiles[2]).toContain('2.0 Å');
    expect(tiles[3]).toBe('0.13°bent to fit the lattice');
    expect(rows('Images')).toEqual([
      ['1', '290.00', '1.00', '1,030', '1,028'],
      ['2', '380.00', '1.00', '923', '818'],
    ]);
    expect(part('Images').textContent).toContain('as the collection used them');
    expect(rows('Lattice').map((r) => r[0])).toEqual(['C-centred orthorhombic (oC)', 'Primitive triclinic (aP)']);
    expect(part('Strategy').textContent).toContain('DIALS is not installed on this worker');
    expect(page.querySelector('.note.problem')).toBeNull();
  });

  it('shows a snapshot’s strategy, and says when the beamline’s limits were guessed', async () => {
    const shown = async (over: object) => {
      TestBed.resetTestingModule();
      const summary = {
        ...characteriseSummary(),
        strategy: { ...strategy(), ...over },
        strategy_missing: null,
      };
      return open(
        hubWith(
          resultDocument({
            question: 'characterise', summary_version: 'characterise/1', summary, blocks: [], files: [],
          }),
        ),
      );
    };
    const { rows, part } = await shown({});
    expect(rows('Strategy').slice(0, 2)).toEqual([
      ['Start (°)', '211.0', '211.0'],
      ['Range (°)', '94.0', '360.0'],
    ]);
    expect(rows('Strategy').find((r) => r[0] === 'Resolution (Å)')).toEqual(['Resolution (Å)', '1.52', '–']);
    expect(part('Strategy').textContent).toContain('point group 4');
    expect(part('Strategy').textContent).toContain('no dose is computed');
    expect(part('Strategy').querySelector('.note.problem')).toBeNull();
    const guessed = await shown({ assumed_limits: ['distance_limits', 'max_time'] });
    expect(guessed.part('Strategy').querySelector('.note.problem')?.textContent).toContain(
      'these are guesses: detector distance, longest collection',
    );
  });

  it('warns when a characterisation took the master file’s angles, and leads a negative with its reason', async () => {
    const summary = {
      ...characteriseSummary(),
      angles_from: 'master',
      lattice: null,
      resolution_estimate: null,
      negative: { reason: 'could_not_index', message: 'mxi index: no lattice found' },
    };
    const document = resultDocument({ question: 'characterise', summary_version: 'characterise/1', summary, blocks: [], files: [] });
    const { page, part } = await open(hubWith(document));
    expect(page.querySelector('h1')?.textContent).toBe('Could not index');
    expect(page.querySelector('.note')?.textContent).toContain('no lattice found');
    expect(page.querySelector('.note.problem')?.textContent).toContain('90° apart');
    expect(part('Lattice')).toBeNull();
    expect(part('Images').querySelectorAll('tbody tr').length).toBe(2);
  });
});
