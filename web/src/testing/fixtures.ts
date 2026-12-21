/** Made-up records in the hub's shapes, for the pages' tests. */
import type { Dataset, HubEvent, Processing, ProcessingJob } from '../app/api/client';

export const DATASET_ID = '6b1f79d65d2ca3a965ae8167';
export const REDUCE_ID = '6b1f79d65d2ca3a965ae8168';
export const FIT_ID = '6b1f79d65d2ca3a965ae8169';

export function dataset(over: Partial<Dataset> = {}): Dataset {
  return {
    dataset_id: DATASET_ID,
    created: '2026-12-20T10:58:00+00:00',
    source: 'example-sender',
    source_dataset_id: 'run-14',
    kind: 'run',
    state: 'complete',
    first: 1,
    last: 3600,
    locations: [{ storage: 'beamline-data', key: 'group/ins_c4_master.h5', original: true, added: null }],
    ...over,
  };
}

export function job(over: Partial<ProcessingJob> = {}): ProcessingJob {
  return {
    job_id: REDUCE_ID,
    dataset_id: DATASET_ID,
    question: 'reduce',
    pipeline: 'mxi-reduce',
    settings: {},
    requester: { kind: 'rule', id: 'reduce-when-complete@1.0' },
    priority: 0,
    standard: true,
    state: 'queued',
    attempt: 1,
    worker: null,
    waits_for: null,
    time_limit_s: 3600,
    cancel_requested: null,
    queued_at: '2026-12-20T10:59:17+00:00',
    started_at: null,
    ended_at: null,
    step: null,
    reason: null,
    partial: null,
    waiting: null,
    result_id: null,
    inputs: null,
    result: null,
    used_by: [],
    ...over,
  };
}

export function processing(jobs: ProcessingJob[] = [job()], over: Partial<Dataset> = {}): Processing {
  return { dataset: dataset(over), jobs };
}

let at = Date.parse('2026-12-20T10:59:17Z');

/** An event at the next whole second after the last one made. */
export function event(seq: number, kind: string, body: Record<string, unknown> = {}): HubEvent {
  at += 1000;
  return {
    seq,
    at: new Date(at).toISOString(),
    kind,
    dataset_id: DATASET_ID,
    job_id: kind.startsWith('job.') ? REDUCE_ID : null,
    attempt: 1,
    pipeline: 'mxi-reduce',
    question: 'reduce',
    standard: true,
    ...body,
  };
}

export function eventAt(seq: number, kind: string, iso: string, body: Record<string, unknown> = {}): HubEvent {
  return { ...event(seq, kind, body), at: iso };
}

export const PARTIAL_AFTER_INDEX = {
  cell_symmetry: {
    space_group: { number: 197, symbol: 'I 2 3' },
    cell: {
      a: { value: 78.06 },
      b: { value: 78.06 },
      c: { value: 78.06 },
      alpha: { value: 90 },
      beta: { value: 90 },
      gamma: { value: 90 },
    },
  },
  processing: { fraction_indexed: 0.96 },
};
