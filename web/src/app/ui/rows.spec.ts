import { RESULT_ID, dataset, job, resultContext } from '../../testing/fixtures';
import type { ResultFigures } from '../api/client';
import { chain, findings, imagesOf } from './rows';

const figures = (over: Partial<ResultFigures> = {}) => ({ ...resultContext().result, ...over });

describe('a dataset’s row', () => {
  it('has a link for each pipeline: its latest job, and how many others', () => {
    const got = chain([
      job({ job_id: '1', state: 'failed', reason: 'broke' }),
      job({ job_id: '2', state: 'succeeded', result: figures() }),
      job({ job_id: '3', state: 'cancelled' }), // says nothing of the data
      job({ job_id: '4', pipeline: 'dimple-refine', state: 'running', step: 'place' }),
    ]).map((c) => c.link);
    expect(got).toEqual([
      { pipeline: 'mxi-reduce', state: 'succeeded', label: 'mxi-reduce succeeded', resultId: RESULT_ID, others: 2 },
      { pipeline: 'dimple-refine', state: 'running', label: 'dimple-refine running, after place', resultId: null, others: 0 },
    ]);
  });

  it('shows the job that runs, not a later one still queued', () => {
    const got = chain([job({ job_id: '1', state: 'running' }), job({ job_id: '2', state: 'queued' })])[0].link;
    expect([got.state, got.others]).toEqual(['running', 1]);
  });

  it('shows a job cancelled when there is no other', () => {
    expect(chain([job({ state: 'cancelled' })])[0].link.state).toBe('cancelled');
  });

  it('says what was found, or why nothing was', () => {
    const said = (over: Parameters<typeof job>[0]) => findings([job(over)]);
    expect(said({ state: 'succeeded', result: figures() })).toEqual(['I 2 3 · 1.26 Å · 99.9% complete']);
    const bare = { space_group: null, d_high: null, percent_possible: null };
    expect(said({ state: 'succeeded', result: figures({ ...bare, r_free: 0.2136 }) })).toEqual(['R-free 0.214']);
    expect(said({ state: 'succeeded', result: figures({ ...bare, lattice: 'tP' }) })).toEqual(['lattice tP']);
    expect(said({ state: 'negative', result: figures({ outcome: 'negative', negative_message: 'no signal' }) })).toEqual(['no signal']);
    expect(said({ state: 'succeeded', result: figures({ superseded_by: 'x' }) })).toEqual(['its result was wrong']);
    expect(said({ state: 'failed', reason: 'no space left' })).toEqual(['no space left']);
    expect(said({ state: 'running', partial: { cell_symmetry: { space_group: { symbol: 'C 2' } } } })).toEqual(['C 2 so far']);
    expect(said({ state: 'queued' })).toEqual([]);
  });

  it('says it once where a rule ran other integrations for comparison', () => {
    const rule = { kind: 'rule', id: 'compare-integrations@1.0' };
    const beside = job({ job_id: '2', pipeline: 'xia2', standard: false, requester: rule, state: 'succeeded', result: figures({ d_high: 1.3 }) });
    const standard = job({ state: 'succeeded', result: figures() });
    expect(findings([standard, beside])).toEqual(['I 2 3 · 1.26 Å · 99.9% complete']);
    expect(findings([job({ state: 'failed', reason: 'no space left' }), beside]).length).toBe(2);
    expect(findings([standard, { ...beside, requester: { kind: 'person', id: 'x' } }]).length).toBe(2);
  });

  it('counts images from the wedges collected, or the range', () => {
    const wedge = { start: 0, width: 1, images: 90 };
    expect(imagesOf(dataset({ wedges: [wedge, wedge] }))).toBe(180);
    expect(imagesOf(dataset({ first: 11, last: 20 }))).toBe(10);
    expect(imagesOf(dataset({ first: null, last: null }))).toBeNull();
  });
});
