import type { HubEvent } from '../api/client';
import { EventStream, type Live, OFFLINE_AFTER_MS, type StreamOptions } from './stream';

/** Stands in for the browser's EventSource. */
class FakeSource {
  readyState = 0;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  private listeners = new Map<string, ((m: MessageEvent) => void)[]>();
  constructor(readonly url: string) {}
  addEventListener(kind: string, f: (m: MessageEvent) => void) {
    this.listeners.set(kind, [...(this.listeners.get(kind) ?? []), f]);
  }
  close() {
    this.closed = true;
    this.readyState = 2;
  }
  // what the hub and the browser do
  opened() {
    this.readyState = 1;
    this.onopen?.();
  }
  send(event: Partial<HubEvent> & { seq: number; kind: string }) {
    const data = JSON.stringify({ at: '2026-12-20T10:00:00Z', dataset_id: 'd1', job_id: null, ...event });
    for (const f of this.listeners.get(event.kind) ?? []) f(new MessageEvent(event.kind, { data }));
  }
  dropped(browserGivesUp: boolean) {
    this.readyState = browserGivesUp ? 2 : 0;
    this.onerror?.();
  }
}

function setup(extra: Partial<StreamOptions> = {}) {
  const sources: FakeSource[] = [];
  const got: number[] = [];
  const lives: Live[] = [];
  const timers: { run: () => void; ms: number }[] = [];
  let now = 1_000_000;
  const stream = new EventStream({
    after: 10,
    datasetId: 'd1',
    kinds: ['job.step', 'job.finished'],
    onEvent: (e) => got.push(e.seq),
    onLive: (l) => lives.push(l),
    baseUrl: 'http://hub.test',
    eventSource: (url) => {
      const s = new FakeSource(url);
      sources.push(s);
      return s as unknown as EventSource;
    },
    now: () => now,
    setTimer: (run, ms) => timers.push({ run, ms }),
    clearTimer: () => undefined,
    ...extra,
  });
  return { stream, sources, got, lives, timers, later: (ms: number) => (now += ms) };
}

describe('a page’s event stream', () => {
  it('opens after the seq its state was read at, for its dataset and kinds', () => {
    const { stream, sources } = setup();
    stream.open();
    const url = new URL(sources[0].url);
    expect(url.pathname).toBe('/api/v1/events/stream');
    expect(url.searchParams.get('after')).toBe('10');
    expect(url.searchParams.get('dataset_id')).toBe('d1');
    expect(url.searchParams.getAll('kind')).toEqual(['job.step', 'job.finished']);
  });

  it('passes each event on once, in order, and nothing at or before its seq', () => {
    const { stream, sources, got } = setup();
    stream.open();
    const s = sources[0];
    s.opened();
    s.send({ seq: 9, kind: 'job.step' }); // before the read: already in the state
    s.send({ seq: 10, kind: 'job.step' });
    s.send({ seq: 11, kind: 'job.step' });
    s.send({ seq: 11, kind: 'job.step' }); // again, as after a reconnect
    s.send({ seq: 13, kind: 'job.finished' });
    expect(got).toEqual([11, 13]);
    expect(stream.lastSeq).toBe(13);
  });

  it('says live, then reconnecting while the browser reconnects by itself', () => {
    const { stream, sources, lives, timers } = setup();
    stream.open();
    sources[0].opened();
    sources[0].dropped(false);
    expect(lives.map((l) => l.kind)).toEqual(['connecting', 'live', 'reconnecting']);
    expect(sources.length).toBe(1); // the browser's own retry, with Last-Event-ID
    expect(timers.length).toBe(0);
    sources[0].opened();
    expect(lives.at(-1)).toEqual({ kind: 'live' });
  });

  it('opens again from the last event passed on when the browser gives up', () => {
    const { stream, sources, got, timers } = setup();
    stream.open();
    sources[0].opened();
    sources[0].send({ seq: 12, kind: 'job.step' });
    sources[0].dropped(true);
    expect(timers.length).toBe(1);
    timers[0].run();
    expect(sources.length).toBe(2);
    expect(new URL(sources[1].url).searchParams.get('after')).toBe('12');
    sources[1].opened();
    sources[1].send({ seq: 12, kind: 'job.step' });
    sources[1].send({ seq: 14, kind: 'job.step' });
    expect(got).toEqual([12, 14]);
    // a closed source's late events are not passed on
    sources[0].send({ seq: 15, kind: 'job.step' });
    expect(got).toEqual([12, 14]);
  });

  it('says offline, and since when, after a while without the hub; and waits longer each time', () => {
    const { stream, sources, lives, timers, later } = setup();
    stream.open();
    sources[0].opened();
    const since = 1_000_000;
    sources[0].dropped(true);
    expect(lives.at(-1)).toEqual({ kind: 'reconnecting', since });
    later(OFFLINE_AFTER_MS);
    timers[0].run();
    sources[1].dropped(true);
    expect(lives.at(-1)).toEqual({ kind: 'offline', since });
    expect(timers.map((t) => t.ms)).toEqual([1000, 2000]);
  });

  it('stops when closed', () => {
    const { stream, sources, got, timers } = setup();
    stream.open();
    sources[0].opened();
    stream.close();
    expect(sources[0].closed).toBe(true);
    sources[0].send({ seq: 20, kind: 'job.step' });
    sources[0].dropped(true);
    expect(got).toEqual([]);
    expect(timers.length).toBe(0);
  });
});
