import {
  DATASET_ID,
  dataset,
  FIT_ID,
  PARTIAL_AFTER_INDEX,
  REDUCE_ID,
  eventAt,
  job,
  processing,
} from '../../testing/fixtures';
import { apply, fromRead, knownText, related, stepsOf, waitsForLabel, wedgesText, withFigures } from './dataset-state';

const T = (s: number) => `2026-12-20T10:59:${String(s).padStart(2, '0')}Z`;

describe('the dataset page’s state', () => {
  it('starts from the read, and its past events give the steps already done', () => {
    const running = job({ state: 'running', worker: 'studio-1', started_at: T(18), step: 'index' });
    const past = [
      eventAt(3, 'job.queued', T(17)),
      eventAt(4, 'job.started', T(18), { worker: 'studio-1' }),
      eventAt(5, 'job.step', T(21), { step: 'find spots', status: 'finished' }),
      eventAt(6, 'job.step', T(23), { step: 'index', status: 'finished' }),
    ];
    const state = fromRead(processing([running]), 6, past);
    expect(state.seq).toBe(6);
    expect(stepsOf(state, state.jobs[0])).toEqual([
      { step: 'find spots', at: T(21), seconds: 3, problem: null },
      { step: 'index', at: T(23), seconds: 2, problem: null },
    ]);
  });

  it('follows a job from queued to succeeded, as its events arrive', () => {
    let s = fromRead(processing([job()]), 3, [eventAt(3, 'job.queued', T(17))]);
    s = apply(s, eventAt(4, 'job.waiting', T(17), { why: 'busy', message: 'busy: holding for gpu-1' }));
    expect(s.jobs[0].waiting).toMatchObject({ message: 'busy: holding for gpu-1' });
    s = apply(s, eventAt(5, 'job.started', T(18), { worker: 'studio-1' }));
    expect(s.jobs[0]).toMatchObject({ state: 'running', worker: 'studio-1', started_at: T(18), waiting: null });
    s = apply(
      s,
      eventAt(6, 'job.step', T(23), { step: 'index', status: 'finished', summary_partial: PARTIAL_AFTER_INDEX }),
    );
    expect(s.jobs[0].step).toBe('index');
    expect(s.jobs[0].partial).toEqual(PARTIAL_AFTER_INDEX);
    // a step whose partial the hub refused keeps the last good partial
    s = apply(s, eventAt(7, 'job.step', T(41), { step: 'integrate', summary_partial: null, problem: 'x' }));
    expect(s.jobs[0].partial).toEqual(PARTIAL_AFTER_INDEX);
    expect(stepsOf(s, s.jobs[0]).map((x) => [x.step, x.seconds, x.problem])).toEqual([
      ['index', 5, null],
      ['integrate', 18, 'x'],
    ]);
    s = apply(s, eventAt(8, 'job.finished', T(50), { outcome: 'succeeded', result_id: 'r1' }));
    expect(s.jobs[0]).toMatchObject({ state: 'succeeded', ended_at: T(50), result_id: 'r1' });
    expect(s.seq).toBe(8);
    s = withFigures(s, REDUCE_ID, {
      result_id: 'r1',
      attempt: 1,
      question: 'reduce',
      outcome: 'succeeded',
      created: T(50),
      record_hash: 'h',
      space_group_number: 197,
      space_group: 'I 2 3',
      d_high: 1.26,
      percent_possible: 100,
      negative_reason: null,
      negative_message: null,
      lattice: null,
      r_free: null,
      supersedes: null,
      superseded_by: null,
    });
    expect(s.jobs[0].result?.space_group).toBe('I 2 3');
  });

  it('changes nothing for an event the read already holds, but lists it once', () => {
    const read = job({ state: 'running', started_at: T(18) });
    const s = fromRead(processing([read]), 10, [eventAt(9, 'job.step', T(20), { step: 'index' })]);
    const again = apply(s, eventAt(9, 'job.step', T(20), { step: 'index' }));
    expect(again).toBe(s);
    // one the past events read missed, but older than the state: listed, not applied
    const older = apply(s, eventAt(8, 'job.finished', T(19), { outcome: 'failed' }));
    expect(older.jobs[0].state).toBe('running');
    expect(older.events.map((e) => e.seq)).toEqual([8, 9]);
  });

  it('adds a job queued after the read, and says which job it waits for', () => {
    const added = apply(
      fromRead(processing([job({ state: 'running' })]), 5),
      { ...eventAt(6, 'job.queued', T(30), { pipeline: 'dimple-refine', waits_for: REDUCE_ID }), job_id: FIT_ID },
    );
    expect(added.jobs.map((j) => [j.job_id, j.pipeline, j.state])).toEqual([
      [REDUCE_ID, 'mxi-reduce', 'running'],
      [FIT_ID, 'dimple-refine', 'queued'],
    ]);
    expect(waitsForLabel(added, added.jobs[1])).toBe('mxi-reduce');
  });

  it('queues a lost job again as its next attempt, or ends it lost', () => {
    const running = job({ state: 'running', worker: 'gpu-2', started_at: T(18), step: 'index' });
    const again = apply(
      fromRead(processing([running]), 5),
      eventAt(6, 'job.lost', T(40), { lost_attempt: 1, attempt: 2, requeued: true, worker: 'gpu-2', reason: 'stopped' }),
    );
    expect(again.jobs[0]).toMatchObject({ state: 'queued', attempt: 2, worker: null, step: null, partial: null });
    const ended = apply(
      fromRead(processing([running]), 5),
      eventAt(6, 'job.lost', T(40), { lost_attempt: 1, requeued: false, reason: 'no heartbeat' }),
    );
    expect(ended.jobs[0]).toMatchObject({ state: 'lost', reason: 'no heartbeat', ended_at: T(40) });
  });

  it('counts only the current attempt’s steps', () => {
    const s = fromRead(processing([job({ state: 'running', attempt: 2 })]), 9, [
      eventAt(4, 'job.step', T(20), { step: 'index', attempt: 1 }),
      eventAt(7, 'job.started', T(30), { attempt: 2 }),
      eventAt(8, 'job.step', T(33), { step: 'index', attempt: 2 }),
    ]);
    expect(stepsOf(s, s.jobs[0]).map((x) => [x.step, x.seconds])).toEqual([['index', 3]]);
  });

  it('follows the dataset’s own state, and ignores another dataset’s events', () => {
    let s = fromRead(processing([], { state: 'collecting' }), 1);
    s = apply(s, { ...eventAt(2, 'dataset.complete', T(10)), job_id: null });
    expect(s.dataset.state).toBe('complete');
    const other = apply(s, { ...eventAt(3, 'dataset.aborted', T(11)), dataset_id: 'other', job_id: null });
    expect(other.dataset.state).toBe('complete');
    expect(other.dataset.dataset_id).toBe(DATASET_ID);
  });
});

describe('a dataset’s wedges and its sample’s other datasets', () => {
  it('says the wedges in a few words', () => {
    expect(wedgesText([{ start: 290, width: 1, images: 1 }, { start: 380, width: 1, images: 1 }])).toBe(
      '2 images: 290° and 380°, 1° each',
    );
    expect(wedgesText([{ start: 90, width: 0.2, images: 1800 }])).toBe('1800 images of 0.2° from 90°');
  });

  it('asks for a run’s earlier snapshots and a snapshot’s later runs, and nothing without a sample', () => {
    const run = dataset({ sample_id: 's', created: '2026-12-21T12:00:00Z' });
    const ask = related(run)!;
    expect(ask.query).toEqual({ sample_id: 's', kind: 'snapshot', limit: 50 });
    const before = dataset({ dataset_id: 'b', created: '2026-12-21T11:00:00Z' });
    const after = dataset({ dataset_id: 'a', created: '2026-12-21T13:00:00Z' });
    expect(ask.pick([after, before]).map((d) => d.dataset_id)).toEqual(['b']);
    const snap = dataset({ kind: 'snapshot', sample_id: 's', created: '2026-12-21T12:00:00Z' });
    expect(related(snap)!.pick([after, before]).map((d) => d.dataset_id)).toEqual(['a']);
    expect(related(dataset())).toBeNull();
  });

  it('says a structure is published only where its model fits', () => {
    const k = { confirmed: true, source: 'pdb', entry: '1LR2', protein: 'Thaumatin I', r_free: 0.193, result_id: 'r' };
    expect(knownText(k)).toBe('Already published: Thaumatin I (PDB 1LR2), R-free 0.193');
    expect(knownText({ ...k, confirmed: false })).toBe('Placed, not confirmed: Thaumatin I (PDB 1LR2), R-free 0.193');
    const own = { ...k, source: 'own', entry: null, protein: null };
    expect(knownText(own)).toBe('Fits your group’s earlier model, R-free 0.193');
    expect(knownText({ ...own, confirmed: false, r_free: null })).toBe('Placed, not confirmed: your group’s earlier model');
  });
});
