import type { DatasetPage, HubClient, HubEvent, Me, Processing, Read } from '../app/api/client';
import type { EventStream, Live, StreamOptions } from '../app/live/stream';

/** A hub that answers from what the test gives it. */
export class FakeHub implements HubClient {
  pages = new Map<string, Read<DatasetPage>>();
  reads: Read<Processing>[] = [];
  past: HubEvent[] = [];
  asked: string[] = [];
  failWith?: Error;

  async datasets(query: { before?: string } = {}) {
    this.asked.push(`datasets before=${query.before ?? ''}`);
    if (this.failWith) throw this.failWith;
    const page = this.pages.get(query.before ?? '');
    if (!page) throw new Error(`no page before ${query.before}`);
    return page;
  }

  async processing(id: string) {
    this.asked.push(`processing ${id}`);
    if (this.failWith) throw this.failWith;
    const read = this.reads.length > 1 ? this.reads.shift() : this.reads[0];
    if (!read) throw new Error('no read');
    return read;
  }

  async datasetEvents(id: string) {
    this.asked.push(`events ${id}`);
    return this.past;
  }

  /** What `/me` says: by default, a hub without sign-in. */
  meIs: Me | Error = { sign_in: false, person: null };

  async me() {
    this.asked.push('me');
    if (this.meIs instanceof Error) throw this.meIs;
    return this.meIs;
  }

  async signOut() {
    this.asked.push('sign out');
    this.meIs = { sign_in: true, person: null };
  }
}

/** Streams the page opened, to send events on as the hub would. */
export class FakeStreams {
  opened: (StreamOptions & { closed: boolean })[] = [];

  readonly open = (options: StreamOptions): EventStream => {
    const record = { ...options, closed: false };
    this.opened.push(record);
    return { close: () => (record.closed = true), lastSeq: options.after } as unknown as EventStream;
  };

  get last() {
    const s = this.opened.at(-1);
    if (!s) throw new Error('no stream opened');
    return s;
  }

  send(event: HubEvent) {
    this.last.onEvent(event);
  }

  live(live: Live) {
    this.last.onLive?.(live);
  }
}
