/**
 * The dataset page's state: first the state, then the stream (web design, 5.4 and 6).
 *
 * The page reads `/datasets/{id}/processing` at some seq, and the dataset's past
 * events beside it. The processing read is the state; the past events give the
 * steps already done, with their times, and the list of events. Each event after
 * the read's seq then changes the state, as section 6's table says. An event at
 * or before the seq already applied never changes it again, so the stream may
 * repeat what the past events read already gave.
 */
import type { Dataset, HubEvent, KnownStructure, Processing, ProcessingJob, ResultFigures } from '../api/client';
import { fixed } from '../format';

/** The kinds the dataset page follows. */
export const DATASET_KINDS = [
  'dataset.collecting',
  'dataset.progress',
  'dataset.complete',
  'dataset.aborted',
  'dataset.withdrawn',
  'job.queued',
  'job.waiting',
  'job.started',
  'job.step',
  'job.finished',
  'job.lost',
] as const;

export const FINAL_STATES = new Set(['succeeded', 'negative', 'failed', 'cancelled', 'lost']);

export interface DatasetState {
  dataset: Dataset;
  /** Oldest first, as the hub gives them. */
  jobs: ProcessingJob[];
  /** The dataset's events, oldest first, each once. */
  events: HubEvent[];
  /** The seq the state reflects: the read's, then each event applied. */
  seq: number;
  /** The structure already solved that the crystal seems to be, as last read. */
  known: KnownStructure | null;
}

export interface Step {
  step: string;
  at: string;
  /** Seconds since the step before it, or since the job started. */
  seconds: number | null;
  problem: string | null;
}

export function fromRead(read: Processing, seq: number, past: HubEvent[] = []): DatasetState {
  return { dataset: read.dataset, jobs: read.jobs, events: merge([], past), seq, known: read.known_structure ?? null };
}

/** The state after one more event. */
export function apply(state: DatasetState, event: HubEvent): DatasetState {
  const events = merge(state.events, [event]);
  if (event.seq <= state.seq) {
    return events === state.events ? state : { ...state, events };
  }
  const next = { ...state, events, seq: event.seq };
  if (event.dataset_id !== state.dataset.dataset_id) {
    return next;
  }
  if (event.kind.startsWith('dataset.')) {
    return { ...next, dataset: datasetAfter(state.dataset, event) };
  }
  if (!event.job_id) {
    return next;
  }
  const at = state.jobs.findIndex((j) => j.job_id === event.job_id);
  if (at < 0) {
    return event.kind === 'job.queued' ? { ...next, jobs: [...state.jobs, queued(event)] } : next;
  }
  const jobs = [...state.jobs];
  jobs[at] = jobAfter(jobs[at], event);
  return { ...next, jobs };
}

/**
 * A finished job's result figures and what it took, which its events do not say, fetched
 * once when it finishes, and what the hub now says of a known structure.
 */
export function withFigures(
  state: DatasetState,
  jobId: string,
  result: ResultFigures | null,
  inputs?: ProcessingJob['inputs'],
  known: KnownStructure | null = state.known,
): DatasetState {
  return {
    ...state,
    known,
    jobs: state.jobs.map((j) => (j.job_id === jobId ? { ...j, result, inputs: inputs ?? j.inputs } : j)),
  };
}

/**
 * What the page says of a known structure: a match, never a certainty where its model
 * did not fit well.
 */
export function knownText(k: KnownStructure): string {
  const named = k.protein && k.entry ? `${k.protein} (PDB ${k.entry})` : k.entry ? `PDB ${k.entry}` : null;
  const fit = k.r_free != null ? `, R-free ${fixed(k.r_free, 3)}` : '';
  if (!k.confirmed) return `Placed, not confirmed: ${named ?? 'your group’s earlier model'}${fit}`;
  return named ? `Already published: ${named}${fit}` : `Fits your group’s earlier model${fit}`;
}

/** The steps a job's current attempt has finished, from its `job.step` events. */
export function stepsOf(state: DatasetState, job: ProcessingJob): Step[] {
  const mine = state.events.filter((e) => e.job_id === job.job_id && body(e).attempt === job.attempt);
  const started = mine.find((e) => e.kind === 'job.started');
  let before = started ? Date.parse(started.at) : NaN;
  const steps: Step[] = [];
  for (const e of mine) {
    if (e.kind !== 'job.step') continue;
    const at = Date.parse(e.at);
    steps.push({
      step: String(body(e).step ?? ''),
      at: e.at,
      seconds: Number.isNaN(before) || Number.isNaN(at) ? null : Math.max(0, (at - before) / 1000),
      problem: (body(e).problem as string | null | undefined) ?? null,
    });
    before = at;
  }
  return steps;
}

/** The job whose result another took as an input, as DIMPLE takes a reduction's. */
export function waitsForLabel(state: DatasetState, job: ProcessingJob): string | null {
  if (!job.waits_for) return null;
  const other = state.jobs.find((j) => j.job_id === job.waits_for);
  return other ? other.pipeline : job.waits_for;
}

function body(event: HubEvent): Record<string, unknown> {
  return event as Record<string, unknown>;
}

function merge(events: HubEvent[], more: HubEvent[]): HubEvent[] {
  const have = new Set(events.map((e) => e.seq));
  const fresh = more.filter((e) => !have.has(e.seq) && have.add(e.seq));
  if (fresh.length === 0) return events;
  return [...events, ...fresh].sort((a, b) => a.seq - b.seq);
}

const DATASET_STATE: Record<string, string> = {
  'dataset.collecting': 'collecting',
  'dataset.complete': 'complete',
  'dataset.aborted': 'aborted',
  'dataset.withdrawn': 'withdrawn',
};

function datasetAfter(dataset: Dataset, event: HubEvent): Dataset {
  const state = DATASET_STATE[event.kind];
  return state === undefined ? dataset : { ...dataset, state };
}

function queued(event: HubEvent): ProcessingJob {
  const b = body(event);
  return {
    job_id: event.job_id as string,
    dataset_id: event.dataset_id,
    question: String(b['question'] ?? ''),
    pipeline: String(b['pipeline'] ?? ''),
    settings: {},
    requester: {},
    priority: Number(b['priority'] ?? 0),
    standard: Boolean(b['standard']),
    state: 'queued',
    attempt: Number(b['attempt'] ?? 1),
    worker: null,
    waits_for: (b['waits_for'] as string | null | undefined) ?? null,
    time_limit_s: 0,
    cancel_requested: null,
    queued_at: event.at,
    started_at: null,
    ended_at: null,
    step: null,
    reason: null,
    partial: null,
    waiting: null,
    result_id: null,
    supersedes: (b['supersedes'] as string | undefined) ?? null,
    inputs: null,
    result: null,
    used_by: [],
  };
}

function jobAfter(job: ProcessingJob, event: HubEvent): ProcessingJob {
  const b = body(event);
  switch (event.kind) {
    case 'job.waiting':
      return {
        ...job,
        waiting: { why: b['why'], message: b['message'], workers: b['workers'] },
      };
    case 'job.started':
      return {
        ...job,
        state: 'running',
        attempt: Number(b['attempt'] ?? job.attempt),
        worker: (b['worker'] as string | undefined) ?? job.worker,
        started_at: event.at,
        waiting: null,
      };
    case 'job.step': {
      const partial = b['summary_partial'] as Record<string, unknown> | null | undefined;
      return { ...job, step: String(b['step'] ?? job.step), partial: partial ?? job.partial };
    }
    case 'job.finished': {
      const outcome = String(b['outcome'] ?? 'failed');
      return {
        ...job,
        state: outcome,
        ended_at: event.at,
        result_id: (b['result_id'] as string | undefined) ?? job.result_id,
        reason: (b['reason'] as string | null | undefined) ?? job.reason,
        step: (b['step'] as string | null | undefined) ?? job.step,
        cancel_requested: null,
        waiting: null,
      };
    }
    case 'job.lost':
      if (b['requeued']) {
        return {
          ...job,
          state: 'queued',
          attempt: Number(b['lost_attempt'] ?? job.attempt) + 1,
          worker: null,
          started_at: null,
          step: null,
          partial: null,
        };
      }
      return {
        ...job,
        state: 'lost',
        ended_at: event.at,
        reason: (b['reason'] as string | undefined) ?? job.reason,
      };
    default:
      return job;
  }
}


type Wedge = NonNullable<Dataset['wedges']>[number];

/** A dataset's wedges in words: "2 images: 290° and 380°, 1° each". */
export function wedgesText(wedges: Wedge[]): string {
  const deg = (v: number) => `${Number(v.toFixed(2))}°`;
  const width = wedges[0]?.width;
  if (wedges.every((w) => w.images === 1 && w.width === width)) {
    const starts = wedges.map((w) => deg(w.start));
    const listed = starts.length > 1 ? `${starts.slice(0, -1).join(', ')} and ${starts.at(-1)}` : starts[0];
    return `${wedges.length} image${wedges.length > 1 ? 's' : ''}: ${listed}, ${deg(width)} each`;
  }
  return wedges
    .map((w) => `${w.images} image${w.images > 1 ? 's' : ''} of ${deg(w.width)} from ${deg(w.start)}`)
    .join('; ');
}

/**
 * What a dataset's page links to through its sample (ADR 0018): a run, the snapshots
 * of its sample taken before it, newest first; a snapshot, the runs after it. Worked
 * out when read, from the sample the sender named; nothing for a dataset without one.
 */
export function related(dataset: Dataset): {
  query: { sample_id: string; kind: string; limit: number };
  title: string;
  none: string;
  pick: (found: Dataset[]) => Dataset[];
} | null {
  if (!dataset.sample_id) return null;
  const query = { sample_id: dataset.sample_id, limit: 50 };
  if (dataset.kind === 'snapshot') {
    return {
      query: { ...query, kind: 'run' },
      title: 'Runs of this sample after it',
      none: 'No run of this sample yet.',
      pick: (found) => found.filter((d) => d.created > dataset.created).reverse(),
    };
  }
  return {
    query: { ...query, kind: 'snapshot' },
    title: 'Snapshots of this sample',
    none: 'No snapshot of this sample before this run.',
    pick: (found) => found.filter((d) => d.created < dataset.created),
  };
}
