import { InjectionToken, Injectable, Injector, PendingTasks, inject, signal } from '@angular/core';

import { type HubClient, type Person, hubClient } from './api/client';
import type { Live } from './live/stream';
import { EventStream, type StreamOptions } from './live/stream';

/** The hub's API; tests give their own. */
export const HUB = new InjectionToken<HubClient>('the hub', {
  providedIn: 'root',
  factory: () => {
    const injector = inject(Injector);
    return hubClient(undefined, undefined, () => injector.get(Session).lost());
  },
});

/** How a page opens its stream; tests give their own. */
export const OPEN_STREAM = new InjectionToken<(options: StreamOptions) => EventStream>(
  'open a stream',
  {
    providedIn: 'root',
    factory: () => (options: StreamOptions) => {
      const stream = new EventStream(options);
      stream.open();
      return stream;
    },
  },
);

/** The header's mark: the open page's stream, or none. */
@Injectable({ providedIn: 'root' })
export class LiveMark {
  readonly live = signal<Live | null>(null);
}

export type SessionState =
  | { kind: 'unknown' }
  /** The hub has no sign-in: everyone who reaches it is on its own machine. */
  | { kind: 'open' }
  | { kind: 'signed-in'; person: Person }
  | { kind: 'signed-out' }
  | { kind: 'unreachable'; message: string };

/** Who is signed in, as the hub says (`GET /api/v1/me`). */
@Injectable({ providedIn: 'root' })
export class Session {
  private readonly hub = inject(HUB);
  private readonly tasks = inject(PendingTasks);
  readonly state = signal<SessionState>({ kind: 'unknown' });
  private checking: Promise<void> | null = null;

  check(): Promise<void> {
    if (!this.checking) {
      const done = this.tasks.add(); // so a test's whenStable waits for the answer
      this.checking = this.ask().finally(() => {
        this.checking = null;
        done();
      });
    }
    return this.checking;
  }

  private ask(): Promise<void> {
    return this.hub
      .me()
      .then(
        (me) =>
          this.state.set(
            !me.sign_in
              ? { kind: 'open' }
              : me.person
                ? { kind: 'signed-in', person: me.person }
                : { kind: 'signed-out' },
          ),
        (error: unknown) =>
          this.state.set({
            kind: 'unreachable',
            message: error instanceof Error ? error.message : String(error),
          }),
      );
  }

  /** The hub answered 401, or the stream dropped: ask again whether the session lasts. */
  lost(): void {
    const kind = this.state().kind;
    if (kind === 'signed-in' || kind === 'unknown') {
      void this.check();
    }
  }

  async signOut(): Promise<void> {
    await this.hub.signOut();
    this.state.set({ kind: 'signed-out' });
  }
}
