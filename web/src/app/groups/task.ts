import { signal } from '@angular/core';

import { type Asked, HubError } from '../api/client';

/** An error in the hub's own words, without its number. */
export function plainly(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e);
  return e instanceof HubError ? text.replace(/^\d+: /, '') : text;
}

/** One thing at a time that someone asks of the hub, and what came of it. */
export class Task {
  /** `listed`: the page lists what waits (`asked.ts`), so nothing more is said of it. */
  constructor(private readonly listed = false) {}

  readonly busy = signal(false);
  readonly error = signal<string | null>(null);
  /** What was done, for the page to say. */
  readonly said = signal<string | null>(null);

  /** Whether it was done or asked for. `done` is what to say of it. */
  async run(done: string, what: () => Promise<Asked[]>): Promise<boolean> {
    if (this.busy()) return false;
    this.busy.set(true);
    this.error.set(null);
    this.said.set(null);
    try {
      const [first] = await what();
      this.said.set(
        !first
          ? done
          : this.listed
            ? null
            : `Asked of ${first.system}. It shows here once ${first.system} has done it.`,
      );
      return true;
    } catch (e) {
      this.error.set(plainly(e));
      return false;
    } finally {
      this.busy.set(false);
    }
  }
}
