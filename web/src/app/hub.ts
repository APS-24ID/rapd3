import { InjectionToken, Injectable, signal } from '@angular/core';

import { type HubClient, hubClient } from './api/client';
import type { Live } from './live/stream';
import { EventStream, type StreamOptions } from './live/stream';

/** The hub's API; tests give their own. */
export const HUB = new InjectionToken<HubClient>('the hub', {
  providedIn: 'root',
  factory: () => hubClient(),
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
