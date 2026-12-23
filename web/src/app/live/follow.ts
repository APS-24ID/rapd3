import {
  DestroyRef,
  InjectionToken,
  PendingTasks,
  type Signal,
  inject,
  signal,
} from '@angular/core';

import type { Read } from '../api/client';
import { LiveMark, OPEN_STREAM } from '../hub';
import type { EventStream } from './stream';

/** How long events gather before a page reads again, and how often it does without any. */
export const PACE = new InjectionToken<{ gatherMs: number; idleMs: number }>('pace of reading', {
  providedIn: 'root',
  factory: () => ({ gatherMs: 1_000, idleMs: 60_000 }),
});

/** What the hub says of any dataset or job, and of signals it could not take. */
export const EVERYTHING = [
  'dataset.anticipated',
  'dataset.collecting',
  'dataset.complete',
  'dataset.aborted',
  'dataset.withdrawn',
  'job.queued',
  'job.waiting',
  'job.started',
  'job.step',
  'job.finished',
  'job.lost',
  'signal.refused',
] as const;

/** What the hub says of records of people and samples. */
export const RECORDS = [
  'record.created',
  'record.changed',
  'record.retired',
  'record.restored',
  'change.asked',
  'change.accepted',
  'change.refused',
  'change.withdrawn',
  'change.dismissed',
] as const;

export interface Followed<T> {
  data: Signal<T | null>;
  error: Signal<string | null>;
  /** Reads now, for another question than before. */
  restart(): void;
}

/**
 * A read of many datasets or jobs, kept up to date: the state, then the stream from
 * its seq (web design, section 6), and the state again when events have come. A page
 * of one dataset applies each event itself (`dataset-state.ts`); here the hub's
 * ordering and choices, such as what needs attention, are left to the hub. Read again
 * now and then as well, since "the last 24 hours" moves with no event.
 */
export function follow<T>(
  read: () => Promise<Read<T>>,
  kinds: readonly string[] = EVERYTHING,
): Followed<T> {
  const openStream = inject(OPEN_STREAM);
  const mark = inject(LiveMark);
  const tasks = inject(PendingTasks);
  const pace = inject(PACE);
  const data = signal<T | null>(null);
  const error = signal<string | null>(null);
  let stream: EventStream | undefined;
  let gathering: ReturnType<typeof setTimeout> | undefined;
  let asked = 0;

  function stop(): void {
    asked++; // an answer still on its way is no longer wanted
    clearTimeout(gathering);
    gathering = undefined;
    stream?.close();
    stream = undefined;
    mark.live.set(null);
  }

  async function ask(): Promise<Read<T> | null> {
    const mine = ++asked;
    try {
      const got = await read();
      if (mine !== asked) return null;
      data.set(got.data);
      error.set(null);
      return got;
    } catch (e) {
      if (mine === asked) error.set(e instanceof Error ? e.message : String(e));
      return null;
    }
  }

  function soon(): void {
    gathering ??= setTimeout(() => {
      gathering = undefined;
      void ask();
    }, pace.gatherMs);
  }

  async function restart(): Promise<void> {
    stop();
    const got = await ask();
    if (!got) return;
    stream = openStream({
      after: got.seq,
      kinds,
      onLive: (live) => mark.live.set(live),
      onEvent: soon,
    });
  }

  const idle = setInterval(() => {
    if (globalThis.document?.visibilityState === 'hidden') return;
    void (stream ? ask() : restart());
  }, pace.idleMs);
  inject(DestroyRef).onDestroy(() => {
    clearInterval(idle);
    stop();
  });

  return {
    data: data.asReadonly(),
    error: error.asReadonly(),
    restart: () => void tasks.run(restart),
  };
}
