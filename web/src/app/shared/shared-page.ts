import { Location } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, effect, inject, input, PendingTasks, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute } from '@angular/router';

import { HubError, type SharedResult, sharedFile } from '../api/client';
import { bytes, fullDate, shortHash } from '../format';
import { HUB } from '../hub';
import type { Block } from '../result/blocks';
import type { ResultFiles } from '../result/files';
import { ResultBody, resultTitle } from '../result/result-body';
import { StateChip } from '../ui/state-chip';

const ROLES: Record<string, string> = {
  merged: 'merged reflections',
  unmerged: 'unmerged reflections',
  model: 'refined model',
  map_coefficients: 'map coefficients',
};

/**
 * A result opened by a share link (ADR 0023), for someone with no account. The link's
 * token follows the `#`, so the browser sends it nowhere by itself: this page takes it
 * out of the address bar and gives it to the hub once, for a cookie no script can read.
 * It has no link to any other page.
 */
@Component({
  selector: 'r-shared-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [ResultBody, StateChip],
  template: `
    <main>
      @if (result(); as r) {
        @if (r.superseded) {
          <p class="note problem" role="alert">This result was wrong, and has been corrected since. Ask whoever sent you the link for the new one.</p>
        }
        <div class="hd">
          <h1>{{ title() }}</h1>
          <r-state [state]="r.outcome" />
        </div>
        <p class="sub" style="margin: 2px 0 0">
          {{ r.pipeline }} {{ r.pipeline_version }}
          @if (programs()) { with {{ programs() }} }
          @if (r.finished) { · finished {{ when(r.finished) }} }
        </p>
        <r-result-body [question]="r.question" [version]="r.summary_version" [summary]="r.summary" [blocks]="blocks()" [files]="source()" />
        @if (r.files.length) {
          <section class="card" aria-label="Files">
            <h2>Processed data</h2>
            <ul class="plain">
              @for (f of r.files; track f.name) {
                <li>
                  <span class="file"><b>{{ role(f.role) }}</b>&ngsp;<span class="mono">{{ f.name }}</span>
                    <span class="sub">{{ size(f.size) }} · sha256 <span class="mono" [title]="f.sha256">{{ short(f.sha256) }}</span></span></span>
                  <a class="btn" [href]="href(f.name)" [attr.aria-label]="'Download ' + f.name" download>Download</a>
                </li>
              }
            </ul>
          </section>
        }
        <p class="sub end">Shared from rapd3, by a link that works until {{ when(r.expires) }}.</p>
      } @else if (error(); as e) {
        <div class="none" role="alert">
          <h1>{{ e.title }}</h1>
          <p class="sub">{{ e.text }}</p>
        </div>
      } @else {
        <p class="sub">Opening…</p>
      }
    </main>
  `,
  styles: `
    li { display: flex; flex-wrap: wrap; gap: 6px 12px; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--soft); padding: 8px 0 !important; }
    li:last-child { border-bottom: 0; }
    .file { min-width: 0; overflow-wrap: anywhere; } .file > .sub { display: block; font-size: 13px; }
    .end { margin-top: 16px; font-size: 13px; }
    .none { max-width: 460px; margin: 64px auto; text-align: center; }
  `,
})
export class SharedPage {
  readonly id = input.required<string>();

  private readonly hub = inject(HUB);
  private readonly location = inject(Location);
  private readonly tasks = inject(PendingTasks);
  private readonly fragment = toSignal(inject(ActivatedRoute).fragment);
  private opening = 0;

  protected readonly result = signal<SharedResult | null>(null);
  protected readonly error = signal<{ title: string; text: string } | null>(null);
  protected readonly when = fullDate;
  protected readonly size = bytes;
  protected readonly short = shortHash;
  protected readonly blocks = computed(() => (this.result()?.blocks ?? []) as unknown as Block[]);
  /** Only the files the link gives. */
  protected readonly source = computed<ResultFiles | null>(() => {
    const r = this.result();
    if (!r) return null;
    const id = this.id();
    return { files: r.files, href: (name) => sharedFile(id, name), text: (name) => this.hub.sharedText(id, name) };
  });
  protected readonly title = computed(() => {
    const r = this.result();
    return r ? resultTitle(r.question, r.summary_version, r.summary) : '';
  });
  protected readonly programs = computed(() =>
    (this.result()?.programs ?? []).map((p) => `${p.name} ${p.version ?? ''}`.trim()).join(', '),
  );

  constructor() {
    effect(() => {
      const [id, token] = [this.id(), this.fragment()];
      untracked(() => void this.tasks.run(() => this.open(id, token)));
    });
  }

  protected role(role: string): string {
    return ROLES[role] ?? role;
  }

  protected href(name: string): string {
    return sharedFile(this.id(), name);
  }

  private async open(id: string, token: string | null | undefined): Promise<void> {
    const mine = ++this.opening;
    this.result.set(null);
    this.error.set(null);
    if (token) this.location.replaceState(`/shared/${id}`);
    try {
      if (token) await this.hub.openShared(id, token);
      const result = await this.hub.shared(id);
      if (mine === this.opening) this.result.set(result);
    } catch (e) {
      if (mine === this.opening) this.error.set(said(e, !!token));
    }
  }
}

function said(e: unknown, token: boolean): { title: string; text: string } {
  const status = e instanceof HubError ? e.status : 0;
  if (status === 429) return { title: 'Too many tries', text: 'Wait a minute, then open the link again.' };
  if (status !== 404) return { title: 'This could not be read', text: 'rapd3 did not answer as it should. Try again in a moment.' };
  return token
    ? { title: 'This link does not work', text: 'It may have expired or been ended, or part of it may be missing. Ask whoever sent it for a new one.' }
    : { title: 'Open the link again', text: 'This page needs the whole link you were sent. If that does not open it, the link may have expired or been ended.' };
}
