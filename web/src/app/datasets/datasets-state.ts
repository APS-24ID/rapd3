/**
 * The list of recent datasets, standing in for beamline status in M1 (web design,
 * section 12): one page of `GET /api/v1/datasets`, newest first, kept up to date
 * by the stream's `dataset.*` events.
 */
import type { Dataset, HubEvent } from '../api/client';

export const LIST_KINDS = [
  'dataset.collecting',
  'dataset.complete',
  'dataset.aborted',
  'dataset.withdrawn',
] as const;

export const PAGE_SIZE = 50;

const STATE: Record<string, string> = {
  'dataset.collecting': 'collecting',
  'dataset.complete': 'complete',
  'dataset.aborted': 'aborted',
  'dataset.withdrawn': 'withdrawn',
};

export interface ListChange {
  datasets: Dataset[];
  /** The event is about a dataset not on this page: a newer one, on the first page. */
  unknown: boolean;
}

export function applyToList(datasets: Dataset[], event: HubEvent): ListChange {
  const state = STATE[event.kind];
  if (!state || !event.dataset_id) {
    return { datasets, unknown: false };
  }
  const at = datasets.findIndex((d) => d.dataset_id === event.dataset_id);
  if (at < 0) {
    return { datasets, unknown: true };
  }
  if (datasets[at].state === state) {
    return { datasets, unknown: false };
  }
  const next = [...datasets];
  next[at] = { ...next[at], state };
  return { datasets: next, unknown: false };
}

/** The master file, or the first location given. */
export function masterKey(d: Dataset): string {
  return (d.locations.find((l) => l.original) ?? d.locations[0])?.key ?? '';
}
