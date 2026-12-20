/**
 * A page's one stream of the hub's events (web design, section 6).
 *
 * It opens after the seq the page's state was read at, so nothing falls between
 * the read and the stream. When the connection drops, the browser reconnects by
 * itself and sends `Last-Event-ID`, which the hub resumes from. If the browser
 * gives up (the hub was away or refused), the stream opens again from the last
 * event it passed on. An event at or before that seq is never passed on twice.
 */
import type { HubEvent } from '../api/client';

export type Live =
  | { kind: 'connecting' }
  | { kind: 'live' }
  | { kind: 'reconnecting'; since: number }
  | { kind: 'offline'; since: number };

/** After this long without a connection, the mark says "offline since". */
export const OFFLINE_AFTER_MS = 30_000;
const RETRY_MS = [1_000, 2_000, 5_000, 10_000, 30_000];

export interface StreamOptions {
  after: number;
  datasetId?: string;
  jobId?: string;
  /** The kinds to receive. EventSource passes on only the kinds it listens for. */
  kinds: readonly string[];
  onEvent(event: HubEvent): void;
  onLive?(live: Live): void;
  baseUrl?: string;
  eventSource?: (url: string) => EventSource;
  now?: () => number;
  setTimer?: (run: () => void, ms: number) => unknown;
  clearTimer?: (timer: unknown) => void;
}

export const STREAM_PATH = '/api/v1/events/stream';

export class EventStream {
  private source?: EventSource;
  private timer?: unknown;
  private failing?: number;
  private retries = 0;
  private closed = false;
  private seq: number;
  private readonly now: () => number;

  constructor(private readonly options: StreamOptions) {
    this.seq = options.after;
    this.now = options.now ?? Date.now;
  }

  /** The seq of the last event passed on, or the seq it opened after. */
  get lastSeq(): number {
    return this.seq;
  }

  /** The address it opens, from the last event passed on. */
  url(): string {
    const q = new URLSearchParams({ after: String(this.seq) });
    if (this.options.datasetId) q.set('dataset_id', this.options.datasetId);
    if (this.options.jobId) q.set('job_id', this.options.jobId);
    for (const kind of this.options.kinds) q.append('kind', kind);
    return `${this.options.baseUrl ?? ''}${STREAM_PATH}?${q}`;
  }

  open(): void {
    this.closed = false;
    this.connect();
  }

  close(): void {
    this.closed = true;
    this.source?.close();
    this.source = undefined;
    if (this.timer !== undefined) {
      (this.options.clearTimer ?? clearTimeout)(this.timer as ReturnType<typeof setTimeout>);
      this.timer = undefined;
    }
  }

  private connect(): void {
    this.timer = undefined;
    const make = this.options.eventSource ?? ((url: string) => new EventSource(url));
    const source = make(this.url());
    this.source = source;
    this.say(this.failing === undefined ? { kind: 'connecting' } : this.down());
    source.onopen = () => {
      if (this.source !== source) return;
      this.failing = undefined;
      this.retries = 0;
      this.say({ kind: 'live' });
    };
    source.onerror = () => {
      if (this.source !== source || this.closed) return;
      this.failing ??= this.now();
      if (source.readyState === 2 /* CLOSED: the browser will not try again */) {
        source.close();
        this.source = undefined;
        const wait = RETRY_MS[Math.min(this.retries++, RETRY_MS.length - 1)];
        this.timer = (this.options.setTimer ?? setTimeout)(() => this.connect(), wait);
      }
      this.say(this.down());
    };
    const handle = (message: MessageEvent) => this.receive(source, message);
    for (const kind of this.options.kinds) {
      source.addEventListener(kind, handle as EventListener);
    }
  }

  private receive(source: EventSource, message: MessageEvent): void {
    if (this.source !== source || this.closed) return;
    let event: HubEvent;
    try {
      event = JSON.parse(message.data) as HubEvent;
    } catch {
      return;
    }
    if (typeof event.seq !== 'number' || event.seq <= this.seq) return;
    this.seq = event.seq;
    this.options.onEvent(event);
  }

  private down(): Live {
    const since = this.failing ?? this.now();
    return this.now() - since >= OFFLINE_AFTER_MS
      ? { kind: 'offline', since }
      : { kind: 'reconnecting', since };
  }

  private say(live: Live): void {
    this.options.onLive?.(live);
  }
}
