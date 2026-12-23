import type { Draft, Now, Plan, SampleRow } from '../api/client';
import {
  EMPTY,
  blankPuck,
  copyCells,
  emptyRows,
  fill,
  fillDown,
  nameRows,
  numbered,
  parseCells,
  pasteCells,
  remaining,
  said,
  setCell,
  swapRows,
  tally,
  tallySaid,
  whole,
} from './draft';

const free = () => false;
const row = (position: number, sample_name: string, over: Partial<SampleRow> = {}): SampleRow => ({
  position,
  values: { sample_name },
  take: {},
  ...over,
});
const draftOf = (...samples: SampleRow[]): Draft => ({
  ...EMPTY,
  pucks: [blankPuck(16, { name: 'P1', samples })],
});
const names = (d: Draft) => d.pucks[0].samples.map((r) => said(r.values['sample_name']));
const at = (top: number, left: number, bottom = top, right = left) => ({ top, left, bottom, right });

describe('a puck in the grid', () => {
  it('has a row for every position, and keeps rows of no usable position', () => {
    const odd = { ...row(1, 'c'), position: null };
    const puck = whole({ samples: [row(3, 'b'), odd, row(1, 'a'), row(1, 'd')], keep: [] }, 4);
    expect(puck.samples.map((r) => r.position)).toEqual([1, 1, 2, 3, 4, null]);
  });

  it('is changed without changing the draft before', () => {
    const before = draftOf(row(1, 'a'));
    const after = setCell(before, 0, 0, 'sample_name', '');
    expect(after.pucks[0].samples[0].values['sample_name']).toBeNull();
    expect(names(before)[0]).toBe('a');
  });

  it('swaps samples with their identity', () => {
    const d = swapRows(draftOf(row(1, 'a', { id: 'x1' }), row(2, 'b', { id: 'x2' })), 0, 0, 1);
    expect(d.pucks[0].samples.slice(0, 2).map((r) => [r.position, r.id])).toEqual([[1, 'x2'], [2, 'x1']]);
  });

  it('empties a position so that the next sample there is another one', () => {
    const d = emptyRows(draftOf(row(1, 'a', { id: 'x1' })), 0, 0, 0);
    expect(d.pucks[0].samples[0]).toMatchObject({ position: 1, values: {} });
    expect(d.pucks[0].samples[0].id).toBeUndefined();
  });
});

describe('filling the grid', () => {
  it('numbers names from a pattern', () => {
    expect([numbered('lyso_{08}', 0), numbered('lyso_{08}', 2), numbered('a{1}b', 9)]).toEqual([
      'lyso_08',
      'lyso_10',
      'a10b',
    ]);
    expect(numbered('lyso', 0)).toBeNull();
    expect(names(nameRows(draftOf(), 0, 1, 3, 'x_{1}', free)).slice(0, 5)).toEqual(['', 'x_1', 'x_2', 'x_3', '']);
  });

  it('can leave the names that are there', () => {
    const d = nameRows(draftOf(row(2, 'b')), 0, 0, 15, 'x_{1}', free, true);
    expect(names(d).slice(0, 4)).toEqual(['x_1', 'b', 'x_2', 'x_3']);
  });

  it('fills samples and not empty positions, nor what another system keeps', () => {
    const d = draftOf(row(1, 'a', { id: 'fed' }), row(2, 'b'));
    const locked = (r: { id?: string | null }) => r.id === 'fed';
    const filled = fill(d, 0, 0, 15, 'ligand', 'NAG', locked);
    expect(filled.pucks[0].samples.slice(0, 3).map((r) => said(r.values['ligand']))).toEqual(['', 'NAG', '']);
  });

  it('fills a block down from its first row', () => {
    const first = row(1, 'a');
    first.values['project_name'] = 'lysozyme';
    const d = fillDown(draftOf(first), 0, at(0, 1, 2, 1), free);
    expect(d.pucks[0].samples.map((r) => said(r.values['project_name'])).slice(0, 4)).toEqual([
      'lysozyme', 'lysozyme', 'lysozyme', '',
    ]);
  });
});

describe('cells to and from Excel', () => {
  it('reads tabs, lines and quoted cells', () => {
    expect(parseCells('a\tb\r\nc\t"two\nlines, ""so"""\r\n')).toEqual([
      ['a', 'b'],
      ['c', 'two\nlines, "so"'],
    ]);
  });

  it('gives back what it was given', () => {
    const cells = [['a', 'p "1"'], ['b', '']];
    const d = pasteCells(draftOf(), 0, at(2, 0), cells, free);
    expect(names(d).slice(1, 5)).toEqual(['', 'a', 'b', '']);
    expect(parseCells(copyCells(d.pucks[0], at(2, 0, 3, 1)))).toEqual(cells);
  });

  it('puts one cell into all of a block, and drops what is beyond the grid', () => {
    expect(names(pasteCells(draftOf(), 0, at(0, 0, 2, 0), [['z']], free)).slice(0, 4)).toEqual(['z', 'z', 'z', '']);
    const many = pasteCells(draftOf(), 0, at(15, 0), [['a'], ['b']], free);
    expect(many.pucks[0].samples).toHaveLength(16);
  });
});

describe('a plan', () => {
  const plan = (over: Partial<Plan>): Plan => ({
    system: null,
    waiting: 0,
    fingerprint: '', items: [], pucks: [], problems: [], errors: 0, left_out: 0, names: {}, ...over,
  });
  const item = (over: object) => ({ where: null, kind: 'sample', id: null, name: 'a', action: 'same', changes: {}, ...over }) as Plan['items'][0];

  it('counts one moved apart from those changed', () => {
    const p = plan({ items: [item({ action: 'change', changes: { puck_pos: ['1', '2'] } }), item({ action: 'change', changes: { ligand: [null, 'NAG'] } }), item({})] });
    expect(tallySaid(tally(p, 'sample'))).toBe('1 changed · 1 moved · 1 the same');
    expect(tallySaid(tally(p, 'project'))).toBe('none');
  });

  it('leaves what was not saved, in the puck as it now is', () => {
    const d = draftOf(row(1, 'good'), row(2, 'not good', { id: 'old' }));
    const p = plan({
      items: [item({ where: 'pucks/0/0', action: 'create', name: 'good' })],
      pucks: [{ where: 'pucks/0', name: 'P1', filling: 'new', suggested: 'new', present: 1, with_data: 1 }],
      problems: [{ level: 'error', where: 'pucks/0/1', field: 'sample_name', message: 'no' }],
      errors: 1,
    });
    const now = {
      draft: { ...EMPTY, taken: 'T1', group_id: 'g1', pucks: [{ name: 'P1', samples: [row(1, 'good', { id: 'made' })], keep: [] }] },
      positions: 16,
    } as unknown as Now;
    const rest = remaining(d, p, now);
    expect(rest.taken).toBe('T1');
    expect(rest.pucks[0].samples.slice(0, 2).map((r) => [r.id, said(r.values['sample_name'])])).toEqual([
      ['made', 'good'],
      [null, 'not good'], // the sample it was is of the earlier filling
    ]);
    expect(remaining(draftOf(row(1, 'good')), { ...p, problems: [] }, now).pucks).toEqual([]);
  });
});
