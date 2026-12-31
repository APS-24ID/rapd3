import { characteriseSummary, reduceSummary, strategy } from '../../testing/fixtures';
import { noticing, remarks, withoutRemarks } from './remarks';
import { cellLine, lowerFirst, percent, spaceGroup } from './words';

const texts = (version: string, summary: Record<string, unknown>) => remarks(version, summary).map((r) => r.text);

function group(number: number, symbol: string, alternatives: [number, string][], over: object = {}) {
  const symmetry = reduceSummary()['cell_symmetry'] as object;
  return reduceSummary({
    cell_symmetry: {
      ...symmetry,
      space_group: { number, symbol },
      alternatives: alternatives.map(([n, s]) => ({ space_group: { number: n, symbol: s }, score: null })),
      ...over,
    },
  });
}

function treated(...limits: number[]) {
  const { statistics, resolution } = reduceSummary() as { statistics: object; resolution: object };
  const anisotropic = limits.map((d) => ({ direction: [1, 0, 0], d }));
  return { ...group(1, 'P 1', []), anisotropic: { program: 'STARANISO', statistics, resolution: { ...resolution, anisotropic } } };
}

const blob = (peak_sigma: number, volume = 30) => ({
  position: [0, 0, 0], peak_sigma, volume, score: 1, nearest: [{ chain: 'B', number: '12', name: 'TYR', distance: 3 }],
});

describe('what is worth noticing in a reduction', () => {
  it('says an outer shell is under half complete, and not one that is over', () => {
    const statistics = reduceSummary()['statistics'] as { outer: object };
    const at = (percent_possible: number) =>
      texts('reduce/1', { ...group(1, 'P 1', []), statistics: { ...statistics, outer: { ...statistics.outer, percent_possible } } });
    expect(at(11.7)).toEqual(['The outer shell is only 12% complete.']);
    expect(at(50)).toEqual([]);
  });

  it('names the space groups the data cannot tell apart, and others as the program’s', () => {
    expect(texts('reduce/1', group(92, 'P 41 21 2', [[96, 'P 43 21 2']]))).toEqual([
      'P4₁2₁2 and P4₃2₁2 fit equally well. A model settles it.',
    ]);
    expect(texts('reduce/1', group(92, 'P 41 21 2', [[89, 'P 4 2 2']]))).toEqual(['The program also gives P422 as possible.']);
    expect(texts('reduce/1', group(18, 'P 21 21 2', [], { ambiguous_screw_axes: ['21 along c'] }))).toEqual([
      'The data do not settle these screw axes: 21 along c.',
    ]);
  });

  it('says whether an anisotropic cut matters', () => {
    expect(texts('reduce/1', treated(1.52, 1.52, 1.53))[0]).toBe(
      'Hardly anisotropic: 1.52, 1.52 and 1.53 Å by STARANISO’s limits, so the ordinary data serve as well.',
    );
    expect(texts('reduce/1', treated(1.5, 1.8, 2.1))[0]).toContain('Anisotropic: 1.50, 1.80 and 2.10 Å');
  });

  it('says nothing of a negative result, or of a summary it does not know', () => {
    expect(remarks('reduce/1', { ...group(92, 'P 41 21 2', [[96, 'P 43 21 2']]), negative: { reason: 'x', message: '' } })).toEqual([]);
    expect(remarks('reduce/2', reduceSummary())).toEqual([]);
  });
});

describe('what is worth noticing in a fit and a snapshot', () => {
  it('points to a site at least twice the next peak, by peak and not by order', () => {
    const at = (...peaks: number[]) => texts('fit-ligand/1', { blobs: peaks.map((p) => blob(p)) });
    expect(at(4.7, 14.8)).toEqual(['One site stands out: 14.8σ beside Tyr B12, 30 Å³. The next highest is 4.7σ.']);
    expect(at(8, 4)).toHaveLength(1);
    expect(at(7.9, 4)).toEqual([]);
    expect(at(9)).toEqual([]);
  });

  it('warns of a fresh free set', () => {
    expect(texts('fit-ligand/1', { free_set: { kind: 'fresh' } })[0]).toContain('R-free may read too low');
    expect(texts('fit-ligand/1', { free_set: { kind: 'reference' } })).toEqual([]);
  });

  it('says why there is no collection plan', () => {
    expect(texts('characterise/1', characteriseSummary())).toEqual(['No collection plan: DIALS is not installed on this worker.']);
    expect(texts('characterise/1', { ...characteriseSummary(), strategy: strategy() })).toEqual([]);
  });

  it('adds the pipeline’s own lines once, and takes their block out', () => {
    const own = { type: 'text', title: 'Worth noticing', text: '- Not twinned.\n\nNot twinned.\nThe free set is new.' };
    const other = { type: 'text', title: 'Worth noticing too', text: 'x' };
    expect(noticing('reduce/2', {}, [own, other])).toEqual(['Not twinned.', 'The free set is new.']);
    expect(withoutRemarks([own, other])).toEqual([other]);
  });
});

describe('crystallographers’ words', () => {
  it('writes them as people do', () => {
    expect(['P 41 21 2', 'I 2 3', 'H 3 2', 'P 1 21 1', 'P 63 2 2'].map(spaceGroup)).toEqual(['P4₁2₁2', 'I23', 'H32', 'P12₁1', 'P6₃22']);
    expect([99.8, 100, 11.7, null].map(percent)).toEqual(['99.8%', '100%', '12%', '–']);
    const v = (value: number) => ({ value });
    const cell = { a: v(57.75), b: v(57.75), c: v(149.97), alpha: v(90), beta: v(101.2), gamma: v(90) };
    expect(cellLine(cell)).toBe('57.8 · 57.8 · 150.0 Å, 90.0 · 101.2 · 90.0°');
    expect(cellLine({ ...cell, beta: v(90) })).toBe('57.8 · 57.8 · 150.0 Å');
    expect(lowerFirst('The exposure was not sent.')).toBe('the exposure was not sent.');
  });
});
