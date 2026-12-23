import { DestroyRef, InjectionToken, computed, inject, signal } from '@angular/core';

import { type Draft, HubError, type Now, type Plan, type Row, type Saved } from '../api/client';
import { HUB } from '../hub';
import { EMPTY, type Locked, said, whole } from './draft';

/** How long after the last key a draft is checked. */
export const CHECK_AFTER = new InjectionToken<number>('pause before a check', {
  providedIn: 'root',
  factory: () => 400,
});

/** A place in a draft for the page to go to. */
export interface Place {
  where: string;
  field: string | null;
}

/**
 * A draft being changed in a page: what it holds, what the hub says of it, and the way
 * back. It is in the page's memory alone, so leaving with changes asks first.
 */
export class Editor {
  private readonly hub = inject(HUB);
  private readonly wait = inject(CHECK_AFTER);
  private readonly holds = signal<Draft>(EMPTY);
  private readonly loaded = signal<Draft | null>(EMPTY);
  private readonly got = signal<{ draft: Draft; plan: Plan } | null>(null);
  private past: Draft[] = [];
  private readonly steps = signal(0);
  private last: string | null = null;
  private timer?: ReturnType<typeof setTimeout>;
  private asked = 0;
  private group = '';

  readonly draft = this.holds.asReadonly();
  /** What the hub said last, perhaps of the draft a moment ago. */
  readonly plan = computed(() => this.got()?.plan ?? null);
  /** Whether that is of the draft as it is now, so that it can be saved. */
  readonly checked = computed(() => this.got()?.draft === this.holds());
  readonly changed = computed(() => this.holds() !== this.loaded());
  readonly canUndo = computed(() => this.steps() > 0);
  readonly error = signal<string | null>(null);
  readonly saving = signal(false);
  /** The group as it is in rapd3. */
  readonly now = signal<Now | null>(null);
  readonly target = signal<Place | null>(null);
  /** Every project a sample may name: the group's, and those of the draft. */
  readonly projects = computed(() => {
    const all = [...(this.now()?.draft.projects ?? []), ...this.holds().projects];
    const names = all.map((r) => said(r.values['project_name']).trim()).filter(Boolean);
    return [...new Set(names)].sort((a, b) => a.localeCompare(b));
  });

  readonly locked: Locked = (row, field) =>
    !!row.id && !!this.now()?.kept[row.id]?.includes(field);

  constructor() {
    const ask = (e: BeforeUnloadEvent) => {
      if (this.changed()) e.preventDefault();
    };
    globalThis.addEventListener?.('beforeunload', ask);
    inject(DestroyRef).onDestroy(() => {
      this.asked++;
      clearTimeout(this.timer);
      globalThis.removeEventListener?.('beforeunload', ask);
    });
  }

  /** Starts from a draft; `unsaved` if it is already something to be saved. */
  load(groupId: string, now: Now, draft: Draft, unsaved = false): void {
    this.group = groupId;
    this.now.set(now);
    const full = { ...draft, pucks: draft.pucks.map((p) => whole(p, now.positions)) };
    this.holds.set(full);
    this.loaded.set(unsaved ? null : full);
    this.got.set(null);
    this.past = [];
    this.steps.set(0);
    this.last = null;
    this.error.set(null);
    void this.check();
  }

  /** Changes the draft. Changes with the same `step`, such as a cell's keys, undo as one. */
  edit(change: (draft: Draft) => Draft, step: string | null = null): void {
    if (this.saving()) return;
    const before = this.holds();
    const after = change(before);
    if (after === before) return;
    if (step === null || step !== this.last) {
      this.past.push(before);
      this.steps.set(this.past.length);
    }
    this.last = step;
    this.holds.set(after);
    this.soon();
  }

  /** The next change is a step of its own. */
  settle(): void {
    this.last = null;
  }

  undo(): void {
    const before = this.past.pop();
    if (!before || this.saving()) return;
    this.steps.set(this.past.length);
    this.last = null;
    this.holds.set(before);
    this.soon();
  }

  private soon(): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.check(), this.wait);
  }

  async check(): Promise<void> {
    clearTimeout(this.timer);
    const mine = ++this.asked;
    const draft = this.holds();
    try {
      const plan = await this.hub.checkDraft(this.group, draft);
      if (mine !== this.asked) return;
      this.got.set({ draft, plan });
      this.error.set(null);
    } catch (e) {
      if (mine !== this.asked) return;
      this.got.set(null);
      this.error.set(`Could not check this: ${message(e)}`);
    }
  }

  /** Saves what was checked. None if it was not saved: `error` says why. */
  async save(leaveOut: boolean, file?: { name: string; content: string }): Promise<Saved | null> {
    const got = this.got();
    if (!got || !this.checked() || this.saving()) return null;
    this.saving.set(true);
    try {
      const fingerprint = got.plan.fingerprint;
      return await this.hub.saveDraft(this.group, { draft: got.draft, fingerprint, leaveOut, file });
    } catch (e) {
      if (e instanceof HubError && e.status === 409) {
        await this.check();
        this.error.set(
          'Nothing was saved: rapd3 has changed since this was checked. It has been checked again, so look at what will change, then save.',
        );
      } else {
        this.error.set(`Nothing was saved: ${message(e)}`);
      }
      return null;
    } finally {
      this.saving.set(false);
    }
  }

  /** Who keeps a row's locked fields. */
  keeper(row: Row): string {
    return (row.id && this.now()?.keepers[row.id]) || 'another system';
  }
}

export function message(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
