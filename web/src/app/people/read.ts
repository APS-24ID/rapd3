import type { Group, HubClient, Processing, Project, Read, Sample } from '../api/client';

/** How many sessions or projects a list shows at a time. */
export const RECORDS_PAGE = 50;
/** The most samples a page reads: beyond it, the page says there are more. */
export const SAMPLES_MOST = 500;
/** How many datasets a session's or project's page shows at a time. */
export const DATASETS_PAGE = 50;

/** Names by id, for links: a record that cannot be read is left out, and shows as its id. */
export type Names = ReadonlyMap<string, string>;

/**
 * Several reads as one. The seq is the oldest of theirs, so the stream from it
 * misses nothing that any of them did not see.
 */
export async function together<T extends readonly unknown[]>(
  ...reads: { [K in keyof T]: Promise<Read<T[K]>> }
): Promise<Read<T>> {
  const got = (await Promise.all(reads)) as Read<unknown>[];
  return {
    data: got.map((r) => r.data) as unknown as T,
    seq: Math.min(...got.map((r) => r.seq)),
  };
}

/** The names of these records, each asked for once. */
async function names<T>(
  ids: (string | null | undefined)[],
  read: (id: string) => Promise<Read<T>>,
  name: (record: T) => string,
): Promise<Names> {
  const wanted = [...new Set(ids.filter((id): id is string => !!id))];
  const got = await Promise.allSettled(wanted.map((id) => read(id)));
  return new Map(
    got.flatMap((r, i) => (r.status === 'fulfilled' ? [[wanted[i], name(r.value.data)] as const] : [])),
  );
}

export const groupNames = (hub: HubClient, records: { group_id: string }[]): Promise<Names> =>
  names(records.map((r) => r.group_id), (id) => hub.group(id), (g: Group) => g.group_name);

export const projectNames = (hub: HubClient, samples: Sample[]): Promise<Names> =>
  names(samples.map((s) => s.project_id), (id) => hub.project(id), (p: Project) => p.project_name);

/** What a session's or project's page shows of its samples and datasets. */
export interface Work {
  samples: Sample[];
  moreSamples: boolean;
  datasets: Processing[];
  /** the `before` that gives the next page of datasets */
  next: string | null;
}
